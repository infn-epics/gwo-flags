"""GWO-0015 multiplexers over a direct TCP connection to a Moxa serial server."""
from __future__ import annotations

import socket
import time

from . import protocol

CHOICES = {'SLM': ('Off', 'Electrons', 'Positrons'),
           'Monitor': ('Off', 'Linac', 'Acc. Inj', 'Acc. Ext'),
           'Trigger': ('Off', 'Injection', 'Extraction')}
STATES = ('Unknown', 'Off', 'Selected', 'Switching', 'Mismatch', 'Unmapped')


def routing_table(raw, simulate):
    """Only wiring data are configurable; serial command construction is fixed."""
    if not isinstance(raw, dict):
        raise ValueError('routing must be a map of SLM, Monitor and Trigger')
    unknown = set(raw) - set(CHOICES)
    if unknown:
        raise ValueError(f'Unknown routing selectors: {sorted(unknown)}')
    result = {}
    for i, (name, choices) in enumerate(CHOICES.items(), 1):
        section = raw.get(name)
        if section is None:
            if not simulate:
                raise ValueError(f'Missing routing.{name}: supply its slave address and physical channels')
            section = {'address': i, 'channels': list(range(1, len(choices)))}
        if not isinstance(section, dict) or set(section) != {'address', 'channels'}:
            raise ValueError(f'routing.{name} requires exactly address and channels')
        address = protocol.address_value(section['address'])
        channels = section['channels']
        if not isinstance(channels, list) or len(channels) != len(choices) - 1:
            raise ValueError(f'routing.{name}.channels needs {len(choices)-1} channels in label order {choices[1:]}')
        if any(type(c) is not int or not 1 <= c <= 6 for c in channels) or len(set(channels)) != len(channels):
            raise ValueError(f'routing.{name}.channels must be distinct integers from 1 to 6')
        result[name] = {'address': address, 'channels': [0] + list(channels)}
    addresses = [s['address'] for s in result.values()]
    if len(set(addresses)) != len(addresses):
        raise ValueError('Each independent selector needs a distinct GWO slave address on this serial bus')
    return result


class SocketTransport:
    def __init__(self, host, port, timeout, character_delay=0.01):
        self.host, self.port, self.timeout = host, int(port), float(timeout)
        self.character_delay = float(character_delay)
        self.sock = None
        self.buffer = b''

    def connect(self):
        self.sock = socket.create_connection((self.host, self.port), self.timeout)
        self.sock.settimeout(self.timeout)
        self.buffer = b''

    def close(self):
        try:
            if self.sock is not None:
                self.sock.close()
        finally:
            self.sock, self.buffer = None, b''

    def exchange(self, command, *, skip_echo=False):
        """One bounded request/reply; never resend a command after a failure.

        Read commands can have a local echo followed by the real reply. A local
        echo alone times out; it never becomes a valid channel reading.
        """
        if self.sock is None:
            raise ConnectionError('Moxa socket is not connected')
        if self.buffer:
            raise ValueError(f'Unsolicited serial bytes before request: {self.buffer!r}')
        deadline = time.monotonic() + self.timeout
        def remaining():
            left = deadline - time.monotonic()
            if left <= 0:
                raise TimeoutError('GWO serial response timeout (a command echo is not a readback)')
            return left
        try:
            if self.character_delay:
                for i, byte in enumerate(command):
                    self.sock.settimeout(remaining())
                    self.sock.sendall(bytes([byte]))
                    if i + 1 < len(command):
                        time.sleep(self.character_delay)
            else:
                self.sock.settimeout(remaining())
                self.sock.sendall(command)
            echoes = 0
            while True:
                while b'\r' not in self.buffer:
                    self.sock.settimeout(remaining())
                    chunk = self.sock.recv(256)
                    if not chunk:
                        raise ConnectionError('Moxa closed the TCP connection')
                    self.buffer += chunk
                    if len(self.buffer) > 256:
                        raise ValueError('Oversized GWO serial reply')
                frame, rest = self.buffer.split(b'\r', 1)
                self.buffer = rest
                frame += b'\r'
                if skip_echo and frame == command:
                    echoes += 1
                    if echoes > 2:
                        raise ValueError('Repeated serial command echoes without GWO status')
                    continue
                if self.buffer:
                    raise ValueError(f'Unexpected trailing serial bytes: {self.buffer!r}')
                return frame
        except Exception:
            self.close()  # delayed replies must not contaminate the next transaction
            raise


class SimulatedTransport:
    """A deterministic GWO bus using the same codec and command path as hardware."""
    def __init__(self, routing):
        self.channels = {s['address']: 0 for s in routing.values()}
        self.connected = False
        self.commands = []

    def connect(self):
        self.connected = True

    def close(self):
        self.connected = False

    def exchange(self, command, *, skip_echo=False):
        if not self.connected:
            raise ConnectionError('Simulator is not connected')
        self.commands.append(command)
        address = int(command[1:3], 16)
        if address not in self.channels:
            raise TimeoutError(f'No simulated slave at {address:02X}')
        if command == protocol.query(address):
            code = protocol.CHANNEL_STATUS[self.channels[address]]
            return f'R{address:02X}{code:02X}\r'.encode()
        channel = int(command[3:5])
        protocol.acknowledgement(command, address, channel)
        self.channels[address] = channel
        return command


class GWODriver:
    def __init__(self, device, transport=None):
        self.device = device
        self.simulated = bool(device.simulate)
        self.routing = routing_table(device.routing, self.simulated)
        self.transport = transport if transport is not None else (
            SimulatedTransport(self.routing) if self.simulated else
            SocketTransport(device.server, device.port, device.timeout, device.character_delay))
        if not self.simulated and not device.server and transport is None:
            raise ValueError('Set the Moxa server address for live operation')
        self.settings = {n: 0 for n in CHOICES}
        self.channels = {n: -1 for n in CHOICES}
        self.initialized = set()
        self.failures = set()
        self.status = 'Simulation' if self.simulated else 'Awaiting readback'
        self.updates = 0
        self.last_poll = 0.0
        self.last_good = 0.0
        self.fresh = False
        self.pending = None
        self.deadline = 0.0

    @property
    def writable(self):
        return self.simulated or bool(self.device.enable_writes)

    def connect(self):
        self.transport.connect()
        self.fresh = False
        self.status = 'Simulation' if self.simulated else 'Awaiting readback'

    def close(self):
        self.transport.close()
        if self.pending:
            self.failures.add(self.pending[0])
        self.pending = None
        self.fresh = False

    def read(self, names):
        try:
            channels = {}
            for name, section in self.routing.items():
                address = section['address']
                frame = self.transport.exchange(protocol.query(address), skip_echo=True)
                channels[name] = protocol.readback(frame, address)
        except Exception:
            self.fresh = False
            self.status = 'Readback unavailable'
            self.transport.close()
            raise
        self.channels = channels
        self.updates += 1
        self.last_poll, self.last_good = time.time(), time.monotonic()
        self.fresh = True
        for name, section in self.routing.items():
            if name not in self.initialized:
                if channels[name] in section['channels']:
                    self.settings[name] = section['channels'].index(channels[name])
                self.initialized.add(name)  # adopt once; never send startup writes
        if self.pending:
            name, channel = self.pending
            if channels[name] == channel:
                self.status, self.pending = f'{name}: confirmed', None
                self.failures.discard(name)
            elif time.monotonic() >= self.deadline:
                self.status, self.pending = f'{name}: readback timeout', None
                self.failures.add(name)
        values = {**self.settings, 'Simulated': int(self.simulated), 'WritesEnabled': int(self.writable),
                  'CanWrite': int(self.writable and self.fresh and not self.pending),
                  'DataValid': 1, 'Busy': int(self.pending is not None), 'Updates': self.updates,
                  'LastPoll': self.last_poll, 'CommandStatus': self.status}
        for name, section in self.routing.items():
            channel = channels[name]
            index = section['channels'].index(channel) if channel in section['channels'] else -1
            mismatch = index != self.settings[name]
            state = (3 if self.pending and self.pending[0] == name else
                     5 if index < 0 else 4 if mismatch or name in self.failures else
                     1 if channel == 0 else 2)
            values.update({name+'Readback': index+1, name+'Channel': channel,
                           name+'Address': section['address'], name+'Mismatch': int(mismatch),
                           name+'State': state})
        return {n: values[n] for n in names if n in values}

    def write(self, name, value):
        if name not in CHOICES:
            raise PermissionError(f'{name} is read only')
        if isinstance(value, str) and value in CHOICES[name]:
            index = CHOICES[name].index(value)
        else:
            index = int(value)
            if index != float(value):
                raise ValueError('Selection must be an integer enum index')
        if not 0 <= index < len(CHOICES[name]):
            raise ValueError(f'{name}: invalid selection {value}')
        if not self.writable:
            raise PermissionError('Live writes are disabled in IOC configuration')
        if not self.fresh or time.monotonic()-self.last_good > max(3*self.device.poll_period, self.device.timeout):
            raise ConnectionError('A fresh device readback is required before switching')
        if self.pending:
            raise RuntimeError('A previous switch is awaiting readback')
        section = self.routing[name]
        channel = section['channels'][index]
        try:
            frame = self.transport.exchange(protocol.select(section['address'], channel))
            protocol.acknowledgement(frame, section['address'], channel)
        except Exception:
            self.fresh = False
            self.transport.close()
            self.failures.add(name)
            self.status = f'{name}: switch unconfirmed'
            raise
        self.settings[name] = index
        self.pending = name, channel
        self.deadline = time.monotonic() + self.device.command_timeout
        self.status = f'{name}: awaiting readback'
        self.failures.discard(name)

    def command(self, name):
        raise PermissionError(f'{name}: use selection PVs')


def make_driver(device):
    return GWODriver(device)

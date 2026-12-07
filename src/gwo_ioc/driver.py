"""Direct Moxa/VISA driver. Hardware command grammar lives in a verified JSON profile.

No DCS event bus, Memcached, or command strings are exposed to the OPI.
All operations run serially in iocmng's device driver thread.
"""
from __future__ import annotations

import json
from pathlib import Path
import re
import socket
import time

CHOICES = {'SLM': ('Electrons', 'Positrons'),
           'Monitor': ('Linac', 'Acc. Inj', 'Acc. Ext'),
           'Trigger': ('Injection', 'Extraction')}


def load_profile(path):
    p = json.loads(Path(path).read_text())
    if p.get('verified') is not True:
        raise ValueError('Live profile is not verified: supply the hardware protocol and wiring map')
    if not isinstance(p.get('termination'), str) or not p['termination']:
        raise ValueError('Profile requires a nonempty serial termination')
    for name, labels in CHOICES.items():
        section = p['selectors'][name]
        if set(section['channels']) != set(labels):
            raise ValueError(f'{name}: channel map must contain {labels}')
        channels = list(section['channels'].values())
        if any(type(c) is not int or c < 0 for c in channels) or len(set(channels)) != len(labels):
            raise ValueError(f'{name}: channels must be distinct nonnegative integers')
        if not section.get('query') or '{channel}' not in section.get('set', ''):
            raise ValueError(f'{name}: query and set with {{channel}} are required')
        if section['set'].count('{channel}') != 1:
            raise ValueError('set requires exactly one {channel}')
        # Reject unknown format fields before opening hardware.
        section['set'].format(channel=channels[0])
        if 'channel' not in re.compile(section['response']).groupindex:
            raise ValueError(f'{name}: response regex needs a named channel group')
    return p


class SocketTransport:
    def __init__(self, host, port, timeout, termination):
        self.host, self.port, self.timeout = host, port, timeout
        self.termination = termination.encode('ascii')
        self.sock = None
        self.buffer = b''

    def connect(self):
        self.sock = socket.create_connection((self.host, self.port), self.timeout)
        self.sock.settimeout(self.timeout)

    def close(self):
        if self.sock:
            self.sock.close()
        self.sock, self.buffer = None, b''

    def write(self, text):
        if self.sock is None:
            raise ConnectionError('Moxa not connected')
        self.sock.sendall(text.encode('ascii') + self.termination)

    def readline(self):
        deadline = time.monotonic() + self.timeout
        while self.termination not in self.buffer:
            self.sock.settimeout(max(0.001, deadline - time.monotonic()))
            if time.monotonic() >= deadline:
                raise TimeoutError('Serial response timeout')
            part = self.sock.recv(1024)
            if not part:
                raise ConnectionError('Moxa closed connection')
            self.buffer += part
            if len(self.buffer) > 4096:
                raise ValueError('Serial reply exceeds 4096 bytes')
        result, self.buffer = self.buffer.split(self.termination, 1)
        return result.decode('ascii')


class VisaTransport:
    """TCPIP SOCKET VISA resource; Moxa owns baud rate/parity/stop-bit settings."""
    def __init__(self, resource, timeout, termination, backend='@py'):
        self.resource, self.timeout = resource, timeout
        self.termination, self.backend = termination, backend
        self.rm = self.instrument = None

    def connect(self):
        import pyvisa
        try:
            self.rm = pyvisa.ResourceManager(self.backend)
            self.instrument = self.rm.open_resource(self.resource)
            self.instrument.timeout = int(self.timeout * 1000)
            self.instrument.read_termination = self.termination
            self.instrument.write_termination = self.termination
        except Exception:
            self.close()
            raise

    def close(self):
        try:
            if self.instrument:
                self.instrument.close()
        finally:
            if self.rm:
                self.rm.close()
            self.instrument = self.rm = None

    def write(self, text):
        self.instrument.write(text)

    def readline(self):
        return self.instrument.read()


class GWODriver:
    def __init__(self, device, transport=None):
        self.device = device
        self.simulated = bool(device.simulate)
        self.settings = {n: 0 for n in CHOICES}
        self.channels = {n: -1 for n in CHOICES}
        self.status = 'Simulation' if self.simulated else 'Not connected'
        self.updates = 0
        self.last_poll = 0.0
        self.profile = None if self.simulated else load_profile(device.profile)
        self.transport = transport
        if not self.simulated and transport is None:
            if device.transport == 'visa':
                resource = device.visa_resource or f'TCPIP::{device.server}::{device.port}::SOCKET'
                self.transport = VisaTransport(resource, device.timeout, self.profile['termination'], device.visa_backend)
            else:
                self.transport = SocketTransport(device.server, device.port, device.timeout, self.profile['termination'])
        self.pending = None
        self.deadline = 0.0

    def connect(self):
        if self.transport:
            self.transport.connect()
        self.status = 'Simulation' if self.simulated else 'Connected; awaiting readback'

    def close(self):
        if self.transport:
            self.transport.close()
        self.pending = None

    def _section(self, name):
        return self.profile['selectors'][name]

    def _query(self, name):
        section = self._section(name)
        self.transport.write(section['query'])
        reply = self.transport.readline()
        match = re.fullmatch(section['response'], reply)
        if not match:
            raise ValueError(f'{name}: unexpected serial reply {reply!r}')
        return int(match['channel'])

    def read(self, names):
        try:
            channels = {n: self.settings[n] + 1 if self.simulated else self._query(n) for n in CHOICES}
        except Exception:
            self.status = 'Readback failed'
            raise
        self.channels = channels
        self.updates += 1
        self.last_poll = time.time()
        if self.pending:
            name, channel = self.pending
            if channels[name] == channel:
                self.status, self.pending = 'Confirmed', None
            elif time.monotonic() >= self.deadline:
                self.status, self.pending = 'Readback timeout', None
        out = {**self.settings, 'Simulated': int(self.simulated),
               'WritesEnabled': int(self.simulated or self.device.enable_writes),
               'Updates': self.updates, 'LastPoll': self.last_poll, 'CommandStatus': self.status}
        for n in CHOICES:
            values = list(range(1, len(CHOICES[n]) + 1)) if self.simulated else [self._section(n)['channels'][label] for label in CHOICES[n]]
            out[n+'Channel'] = channels[n]
            out[n+'Readback'] = values.index(channels[n]) + 1 if channels[n] in values else 0
            out[n+'Mismatch'] = int(out[n+'Readback'] != self.settings[n] + 1)
        return {n: out[n] for n in names if n in out}

    def write(self, name, value):
        if name not in CHOICES:
            raise PermissionError(f'{name}: read only')
        if isinstance(value, str) and value in CHOICES[name]:
            index = CHOICES[name].index(value)
        else:
            index = int(value)
            if index != float(value):
                raise ValueError('Selection must be an integer enum index')
        if not 0 <= index < len(CHOICES[name]):
            raise ValueError(f'{name}: invalid selection {value}')
        if self.pending:
            raise RuntimeError('A previous switch is awaiting readback')
        if self.simulated:
            self.settings[name] = index
            self.status = 'Simulation: confirmed'
            return
        if not self.device.enable_writes:
            raise PermissionError('Live writes are disabled in IOC configuration')
        section = self._section(name)
        channel = section['channels'][CHOICES[name][index]]
        try:
            self.transport.write(section['set'].format(channel=channel))
            if section.get('ack') is not None:
                reply = self.transport.readline()
                if re.fullmatch(section['ack'], reply) is None:
                    raise ValueError(f'Unexpected switch acknowledgement {reply!r}')
        except Exception:
            self.status = 'Switch failed; state unknown'
            # Drop this stream to prevent delayed ACKs contaminating subsequent queries.
            self.transport.close()
            raise
        self.settings[name] = index
        self.pending = name, channel
        self.deadline = time.monotonic() + self.device.command_timeout
        self.status = 'Awaiting readback'

    def command(self, name):
        raise PermissionError(f'{name}: no string commands; use selection PVs')


def make_driver(device):
    return GWODriver(device)

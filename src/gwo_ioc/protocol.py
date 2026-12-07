"""GWO-0015 wire protocol recovered from the original LabVIEW driver VIs.

Read: R + 2 uppercase hex address characters + CR.
Reply: R + matching address + C0/C1/C2/C4/C8/D0/E0 + CR.
Write: W + 2 uppercase hex address characters + 2 channel digits + CR.
Write reply: matching address/channel echo; channel may omit its leading zero. Only a subsequent read confirms relay state.
"""
import re

STATUS_CHANNEL = {0xC0: 0, 0xC1: 1, 0xC2: 2, 0xC4: 3, 0xC8: 4, 0xD0: 5, 0xE0: 6}
CHANNEL_STATUS = {v: k for k, v in STATUS_CHANNEL.items()}


def address_value(value):
    if type(value) is not int or not 1 <= value <= 255:
        raise ValueError('GWO slave address must be an integer from 1 to 255')
    return value


def query(address):
    return f'R{address_value(address):02X}'.encode('ascii') + b'\r'


def select(address, channel):
    if type(channel) is not int or not 0 <= channel <= 6:
        raise ValueError('GWO channel must be an integer from 0 to 6')
    return f'W{address_value(address):02X}{channel:02d}'.encode('ascii') + b'\r'


def readback(frame, address):
    if not re.fullmatch(rb'R[0-9A-Fa-f]{4}\r', frame):
        raise ValueError(f'Invalid GWO read reply {frame!r}; expected R<address><status>\\r')
    if int(frame[1:3], 16) != address_value(address):
        raise ValueError(f'GWO reply address does not match {address:02X}: {frame!r}')
    code = int(frame[3:5], 16)
    if code not in STATUS_CHANNEL:
        raise ValueError(f'Invalid GWO channel code {code:02X}')
    return STATUS_CHANNEL[code]


def acknowledgement(frame, address, channel):
    expected = select(address, channel)  # validates address and requested channel
    if (not re.fullmatch(rb'W[0-9A-Fa-f]{2}[0-9]{1,2}\r', frame)
            or int(frame[1:3], 16) != address
            or int(frame[3:-1]) != channel):
        raise ValueError(f'Invalid GWO write echo {frame!r}; expected address/channel of {expected!r}')

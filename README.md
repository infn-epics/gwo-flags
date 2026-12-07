# GWO-0015 IOC and operator panel

EPICS CA/PVA IOC on epik8s-pyioc, iocmng and pythonSoftIOC, with direct TCP
communication through a Moxa serial server. No VISA, Memcached, DCS mailbox,
command strings in PVs, or operator-side scripts are needed.

## Run the simulator

```sh
python3 -m venv .venv
.venv/bin/pip install -e '.[test]'
.venv/bin/pyioc check --devtype gwo
.venv/bin/pyioc-run example.yaml
```

Open `opi/gwo.bob` with `P=TEST:DIAG,R=GWO`. The simulator uses the same wire
codec, command acknowledgements and readback confirmation path as hardware.
All simulated multiplexers start Off. Changing a selection switches immediately.
Off opens all inputs on that multiplexer.

## Hardware protocol

Recovered from `3_hell/drivers/GWO-0015/GWOselectChannel.vi`,
`GWOgetChannel.vi`, `getGWOAnswer.vi`, and `GWOdecodeChannelMod.vi`.
The original LabVIEW VIs were inspected, including the write and read reply
validation diagrams. Numeric address conversion is hexadecimal; write echo
validation parses the channel field as decimal (channels 0–6 have the same
representation in hexadecimal).

| Operation | ASCII frame, including CR | Example for slave 0x11 |
| --- | --- | --- |
| Read channel | `R` + two hexadecimal address characters + CR | `R11\r` |
| Read reply | `R` + matching address + two-character status code + CR | `R11C4\r` = channel 3 |
| Select channel | `W` + address + two channel digits + CR | `W1103\r` |
| Write acknowledgement | Exact echo of the write frame | `W1103\r` |
| Open all inputs | Select channel 0 | `W1100\r` |

The seven status codes `C0 C1 C2 C4 C8 D0 E0` decode to channels 0–6.
Example write bytes for address 0x11/channel 3: `57 31 31 30 33 0D`.
No spaces, newline, checksum or added TCP framing are sent.

The Moxa owns baud rate/parity/stop-bit settings. The legacy writer pauses
between characters: `character_delay` defaults to 0.01 seconds. Every request
has a bounded timeout. Fragmented TCP replies and a local read-command echo
followed by a real reply are handled. An echo alone never counts as a readback.
Malformed, mismatched-address, invalid-status and trailing-byte replies close the
stream; commands are never resent automatically.

## Site wiring and commissioning

`192.168.190.51:4001` accepted TCP connections. Read-only candidate queries
`R01\r` and `R11\r` returned exact command echoes only, including after waiting
for a second frame. Those responses do not prove that a GWO slave answered.
No hardware W switching command has been tested. The installed slave addresses,
physical channels, Moxa serial settings and valid status replies still require
onsite confirmation. The LINAC IOC entry remains disabled, with writes off.

Live configuration requires only endpoint and wiring data, not a protocol file:

```yaml
simulate: false
server: 192.168.190.51
port: 4001
enable_writes: false
routing:
  # EXAMPLE ONLY: replace all three addresses and channel assignments.
  SLM: {address: 0x11, channels: [1, 2]}       # Electrons, Positrons
  Monitor: {address: 0x12, channels: [1, 2, 3]} # Linac, Acc. Inj, Acc. Ext
  Trigger: {address: 0x13, channels: [1, 2]}   # Injection, Extraction
```

Each selector needs its own slave address, 1–255, and a distinct channel number
1–6 per label. Off always maps to 0. Missing live routing fails before opening
the socket. The example addresses above are not recovered LINAC addresses.
See `routing.example.yaml`; `example-live.yaml` deliberately has empty routing.
Start read-only, verify all actual selections, then enable writes in configuration.

## Operator interface and PVs

PV prefix: `$(P):$(R):` (LINAC uses `LINAC:DIAG:GWO:`).

- `SLM`, `Monitor`, `Trigger`: enum selections, **Off first**, followed by the
  named signal choices. Controls are enabled only with a fresh readback,
  write access and no pending switch.
- `<selector>Readback`: independent enum, Unknown first, then the selection labels.
  Unknown/unmapped hardware channels never appear as an expected selection.
- `<selector>State`: Unknown, Off, Selected, Switching, Mismatch or Unmapped.
- `<selector>Address`, `<selector>Channel`: actual bus address and input channel;
  channel -1 means no valid data. Addresses are displayed in decimal.
- `<selector>Mismatch`: requested selection differs from the hardware readback.
- `Connected`, `DataValid`, `Simulated`, `WritesEnabled`, `CanWrite`, `Busy`:
  transport, data quality, mode and control availability.
- `CommandStatus`, `LastError`, `LastErrorLong`: switch result and communication errors.
- `DataAge`: seconds since the last successful poll, continues increasing during
  disconnection; -1 before first data. `LastPoll` is Unix time; `Updates` counts polls.

On first acquisition the requested selections adopt actual hardware state without
sending writes. A W echo is only an acknowledgement: the IOC reports Switching
until a subsequent R status confirms the channel, or reports a readback timeout.
After disconnection readbacks become Unknown and controls are disabled. Reconnection
never replays a switch. Steady readbacks do not establish device acquisition freshness.

## Deployment and validation

The package registers devtype `gwo`. Use `start: pyioc-run`, CA and PVA,
and a `devices:` list for the epik8s launcher. Image:
`ghcr.io/infn-epics/gwo-flags:0.2.0`. Version tags trigger tests, Docker build
and GHCR publication in `.github/workflows/ci.yml`.

```sh
.venv/bin/pytest -q
python3 opi/make_bob.py
```

Tests cover exact wire bytes/all status codes, bad frames, configuration,
read-only behavior, Off, startup adoption without writes, acknowledgement versus
real confirmation, stale data, timeouts, unmapped channels, no replay, TCP
fragmentation/local echo, OPI PV references, and a real localhost CA IOC.
Version 0.2 changes selection enum indices by inserting Off at index 0 and
replaces the old generic JSON profile with the `routing` map.

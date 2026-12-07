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
| Write acknowledgement | Matching address/channel; leading channel zero may be omitted | `W1103\r` |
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

`DEVIL661.DBSta` supplies the live mapping. Its DI32 addresses are decimal:

| Selector | Element | Address decimal / hex | Physical channel assignments |
| --- | --- | --- | --- |
| SLM | GWO19003 | 24 / 18 | 1 Electrons (SLMA4001), 2 Positrons (SLMA3001) |
| Monitor | GWO42001 | 10 / 0A | 1 Linac, 2 Acc. Inj, 3 Acc. Ext, 4 SLM |
| Trigger | GWO42002 | 14 / 0E | 1 Injection (VINT*001), 2 Extraction (VEXT*001) |

The LabVIEW panel's control labels and ordering confirm those selections.
The static database specifies **2400 baud, 7 data bits, no parity, 1 stop bit**.
The DB record header is GWO42002 but its embedded name is GW842002; the wire
address is unambiguously decimal 14. The dynamic DB is an initial-value file,
not a live hardware status source.

Read-only queries on 7 December 2026 returned `R18C0\r`, `R0AC0\r`,
and `R0EC0\r`. All three slaves therefore answered with all inputs open.
For each slave, a fresh Off readback was followed by an idempotent W...00 command,
its matching address/channel acknowledgement and another channel-0 readback. The tested frames
were `W1800\r`, `W0A00\r`, `W0E00\r`. No nonzero hardware channel was selected.

`example-live.yaml` and `routing.example.yaml` now contain this actual database
mapping rather than placeholder addresses. The live example stays read-only.
The LINAC deployment entry enables operator control but requires manual ArgoCD
sync (`autosync: false`); no cluster sync was performed by this change.

```yaml
routing:
  SLM: {address: 24, channels: [1, 2]}
  Monitor: {address: 10, channels: [1, 2, 3, 4]}
  Trigger: {address: 14, channels: [1, 2]}
```

Off is implicit channel 0. Selecting SLM on the Monitor connects the output of
the SLM multiplexer to the analyzer; the separate SLM selector chooses its source.
Serial port settings belong to the Moxa. The IOC does not change them.
For this bus, set `character_delay: 0.05`: at 10 ms the Monitor sometimes
returned shortened or error acknowledgements; at 50 ms all three Off checks
returned the complete expected acknowledgement and channel-0 status.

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
sending writes. A matching W echo is only an acknowledgement: the IOC reports Switching
until a subsequent R status confirms the channel, or reports a readback timeout.
After disconnection readbacks become Unknown and controls are disabled. Reconnection
never replays a switch. Steady readbacks do not establish device acquisition freshness.

## Deployment and validation

The package registers devtype `gwo`. Use `start: pyioc-run`, CA and PVA,
and a `devices:` list for the epik8s launcher. Image:
`ghcr.io/infn-epics/gwo-flags:0.2.2`. Version tags trigger tests, Docker build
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

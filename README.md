# GWO-0015 IOC and operator panel

EPICS CA/PVA IOC on epik8s-pyioc, iocmng and pythonSoftIOC, with direct TCP
communication through a Moxa serial server. No VISA, Memcached, DCS mailbox,
command strings in PVs, or operator-side scripts are needed.

## Legacy VME flag control

The LabVIEW application also controls pneumatic flag insertion/retraction,
limit switches and two lamps through VME digital I/O. See
[Legacy VME flag motion and illumination](docs/legacy-vme.md) for the DCS
command path, exact pTLi port/bit assignments, full FL1 database map, historical
controller ownership and the missing driver details needed to reproduce motion.
The current IOC's camera selector routes video only.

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
`ghcr.io/infn-epics/gwo-flags:0.5.2`. Version tags trigger tests, Docker build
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


## pTLi: flag-camera video routes

The pTLi selector routes video to SPIRICON and does not insert/retract a flag,
operate lamps or access VME registers. Names and connections come from
DEVIL661.DBSta; the multi-stage topology is also shown in CD-15 Table 1.

| Camera | Leaf mux / channel | Area mux / channel | Analyzer mux / channel |
| --- | --- | --- | --- |
| FL2TT002 | GWO18002: address 4 / 2 | GWO19002: address 5 / 4 | GWO42001: address 10 / 3 |
| FL2TT001 | GWO18002: address 4 / 1 | GWO19002: address 5 / 4 | GWO42001: address 10 / 3 |
| FL2TR001 | GWO15002: address 15 / 3 | GWO19002: address 5 / 3 | GWO42001: address 10 / 3 |
| FL2TR002 | GWO15002: address 15 / 4 | GWO19002: address 5 / 3 | GWO42001: address 10 / 3 |
| FL2A2001 | GWO15002: address 15 / 6 | GWO19002: address 5 / 3 | GWO42001: address 10 / 3 |

Enable these paths on a live device with:

```yaml
ptli_muxes: {tt: 4, tr: 15, area: 5, inj_tt: 13, inj_tr: 9, inj_area: 20}
```

Each flag has two cameras on separate mux trees (CD-15 Table 1). The table above
is the V22 camera, seen on the EXT ACC monitor and SPIRICON. The `inj_*` muxes
switch the V12 camera too, seen on the INJ ACC monitor. Without them that monitor
keeps its last camera whatever is selected. They are optional, all three or none.

| Camera | INJ leaf mux / channel | INJ area mux / channel |
| --- | --- | --- |
| FL2TT002 | GWO18001: address 13 / 4 | GWO19001: address 20 / 1 |
| FL2TT001 | GWO18001: address 13 / 5 | GWO19001: address 20 / 1 |
| FL2TR001 | GWO15001: address 9 / 3 | GWO19001: address 20 / 2 |
| FL2TR002 | GWO15001: address 9 / 4 | GWO19001: address 20 / 2 |
| FL2A2001 | GWO15001: address 9 / 6 | GWO19001: address 20 / 2 |

The final mux uses the existing Monitor address and its configured Acc. Ext
channel. Empty `ptli_muxes` disables this feature on live devices, preserving
the original three-selector operation. The simulator includes it by default.
Read-only hardware verification on 8 December 2026 confirmed valid responses
from all six muxes through Moxa 192.168.190.51:4001 with 50 ms character pacing.
The upstream muxes (4, 15, 5) reported Off; the final mux (10) reported channel 2.
Later that day all five selections were switched on both trees and confirmed by
readback. The pictures on the monitors were not checked by the test.

`Camera` is an enum: Off, FL2TT002, FL2TT001, FL2TR001, FL2TR002, FL2A2001.
`CameraReadback` adds Unknown first. `CameraState`, `CameraRoute`,
`CameraAvailable` and `CameraCanWrite` report actual routing and availability.
It is kept for existing clients and selects the `Ext` source of these flags;
the OPI uses `Video`.

## All flag cameras, by zone

`Video` (string) routes any camera of the DEVIL661 tree to SPIRICON, with the
same rules as `Camera`. `VideoReadback` is the source whose whole route the
muxes show (`Off` or `Unknown`), `VideoState` uses the `CameraState` states.
`VideoZone` only chooses which cameras the panel lists. A selection, or the
route found at startup, sets it to that camera's zone. It never switches a mux
and can be written on a read-only IOC.

| Zone | Cameras | Path to the final mux (address / channel) | Final input |
| --- | --- | --- | --- |
| Linac | FL1TS001, FL1L1001, V11L1002, FL1L2001, FL1L2002, BPFTM001 | GWO01001 12 / 1..6 | Linac |
| BTF | FL1TB001, FL1TB002 | GWO18001 13 / 2, 3 -> GWO19001 20 / 1 | Acc. Inj |
| TT | FL1TT001..003 | GWO18002 4 / 3..5 -> 5 / 4 | Acc. Ext |
| TT | FL2TT001, FL2TT002 Inj / Ext | the two trees of the pTLi tables | Acc. Inj / Acc. Ext |
| TL / TR | FL2TL001, FL2TL002, FL2TR001, FL2TR002 Inj / Ext | EXT 15 / 1..4 -> 5 / 3, INJ 9 / 1..4 -> 20 / 2 | Acc. Inj / Acc. Ext |
| Accumulator | FL2A1001, FL2A2001 Inj / Ext | EXT 15 / 5, 6 -> 5 / 3, INJ 9 / 5, 6 -> 20 / 2 | Acc. Inj / Acc. Ext |
| TP / PL | FL1TP001, FL1TP002 | GWO18003 19 / 1, 2 -> 5 / 5 | Acc. Ext |
| TP / PL | FL1PL101 | 4 / 6 -> 5 / 4 | Acc. Ext |
| TP / PL | V11PL001 | GWO19002 5 / 6 | Acc. Ext |
| TE / EL | FL1TE001..003, FL1EL101 | GWO18003 19 / 3..6 -> 5 / 5 | Acc. Ext |

The eight FL2 flags have a camera on each tree: V22 on the extraction tree
(GWO19002, EXT ACC monitor) and V12 on the injection tree (GWO19001, INJ ACC
monitor). `<flag> Ext` sends V22 to SPIRICON through final input Acc. Ext,
`<flag> Inj` sends V12 through Acc. Inj. Both switch the two trees, so each
monitor shows its own camera, and differ only in the final mux channel. The
Inj sources need the `inj_*` muxes.

Names are the DEVIL661 flags of each camera. V11L1002 and V11PL001 have no flag
in that database and keep their camera name; BPFTM001 is camera V11TM001. The
zones group flags by their name code. The Linac cameras need `linac: 12`, the
TP and TE cameras `te: 19`, the BTF cameras the `inj_*` muxes:

```yaml
ptli_muxes: {tt: 4, tr: 15, area: 5, te: 19, inj_tt: 13, inj_tr: 9, inj_area: 20, linac: 12}
```

The panel also lists the flags of the selected zone, read from the RTEMS IOC
on dante063 (`$(P):<flag>:`, VMIO12 driver): position, OUT and IN, the two
lights with their readbacks, the last move and buttons that route the flag's
camera (Inj and Ext for the FL2 flags). Move and light buttons stay disabled
unless the flag's carrier (`$(P):<card>:`) is online and writable; the
carrier of each flag is in `opi/make_bob.py`. FL1ELPSM has no camera.

A camera whose muxes are not configured is refused. Each configured mux is read
every poll.

A camera selection writes leaf, area and final muxes in order, then the INJ muxes, skipping stages
already correct, and confirms only when fresh R readbacks match all of them.
The Monitor setting is kept consistent with the final input of the camera. Partial failures are
reported without retry or rollback. Startup/reconnection never writes a route.
Manual changes to Monitor can invalidate a previously selected pTLi path; the
camera readback then becomes Unknown/Not routed rather than claiming success.
Off disconnects only the final analyzer mux, retaining upstream/local monitor
selections. Selecting cameras routes their video but does not acquire/digitize
images or operate the pneumatic flags.

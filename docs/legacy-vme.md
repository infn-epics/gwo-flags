# Legacy VME flag motion and illumination

Investigation date: 8 December 2026. This describes the legacy system recovered
from the supplied sources. The current GWO IOC implements video mux routing;
it does not implement these VME operations.

> **Update, 8 December 2026.** The implementation VIs described below as missing
> are on dafnenfs, under `/u2/dcs/source_linux`. Section 9 has what they do and
> replaces the open points of sections 2, 3, 5 and 6.

## 1. Three paths in the same LabVIEW application

`Flags.vi` presents motion, lamps and camera selection together. The underlying
hardware and command paths are separate:

```mermaid
flowchart TD
    UI["LabVIEW Flags.vi"] --> CMD["sendCommandCombo.vi"]
    CMD --> ETH["Ethernet DCS command to DEVIL"]
    CMD --> MAIL["Legacy level-1 / level-2 VME mailbox"]
    ETH --> DEV["DEVIL661 dispatch"]
    MAIL --> OLD["Legacy DCS command forwarding"]
    DEV --> FL["FL1Cmd.vi / FL1ctrl.vi"]
    FL --> IO["VME digital I/O: flag valves and lamps"]
    IO --> LIM["IN / OUT limit switches"]
    LIM -. "controller readback" .-> DATA["Dynamic FL1 record / Memcached"]
    DATA --> UI
    DEV --> GWO["GWO serial driver"]
    GWO --> MUX["Serial video muxes"]
    IOC["Current EPICS GWO IOC"] --> MOXA["TCP socket to Moxa"]
    MOXA --> MUX
```

The legacy mailbox is a **command transport between DCS levels**. The VME
registers in the flag database are **physical digital I/O**. They serve different
purposes; a VME mailbox reference inside an operator VI does not mean that VI
writes the pneumatic outputs itself.

For video, serial commands select the camera path to SPIRICON. For motion,
the VME I/O controls the pneumatic actuator and reads its two end switches.
The two lamps illuminate the screen for observation without beam. CD-15,
pp. 2–4, describes the mechanics, switches, illumination and video network;
it does not specify the VME register layout or output pulse sequence.

## 2. Operator commands and controller dispatch

The supplied `0_classes/FL1/console/Flags.vi` contains these service and
parameter strings, passed through `sendCommandCombo.vi`:

| Operator action | DCS service | Parameters |
| --- | --- | --- |
| Insert selected flag | `MOVE` | `IN` |
| Retract selected flag | `MOVE` | `OUT` |
| Lamp 1 | `LAMP` | `1 ON` or `1 OFF` |
| Lamp 2 | `LAMP` | `2 ON` or `2 OFF` |

The selected element name is supplied separately. These are legacy DCS service
arguments, not serial commands accepted by the Moxa. The full command transport
also includes console identity and routing information; the table is not a
standalone TCP packet specification.

`sendCommandCombo.vi` exposes `VME/ETH (F=VME)` and chooses:

- VME mode: `sendCommand1To2HP.vi` → `sendMailR1.vi`, the level-1/level-2
  high-priority command path.
- Ethernet mode: `sendCommand1To3_eth.vi` → `TCP_DCS_query.vi`, using the
  element connection/address information.

The `Flags.vi` diagram includes a “Single Flag” branch and a “Move OUT only if
IN” condition, followed by moving the selected flag IN. This is operator-side
coordination visible in the source; it is not evidence of a hardware interlock.
One comment in that branch says “move all the flags that are OUT”, which
contradicts the nearby condition. Treat comments as explanatory clues rather
than an exact executable sequence.

`devils/DEVIL/devilStarter.vi` starts the generic DEVIL application. The supplied
DEVIL661-specific entry points identify the class implementations it needs:

| DEVIL661 entry point | Referenced implementation |
| --- | --- |
| `LoadRTDB661.vi` | `GFL1Loader_mc.vi` and `GGWOLoader_mc.vi` |
| `initHW661.vi` | `initHWFL1.vi` and `initGWOHW.vi` |
| `command661.vi` | `FL1Cmd.vi` and `GWOCmd.vi` |
| `control661.vi` | `FL1ctrl.vi` |

The generic `LoadRTDB.vi` description states that it reads the database and
loads element globals and the RTDB in VME memory. `control.vi` describes
periodic per-element status control. These describe the legacy architecture;
they do not establish which memory mappings a running installation currently uses.

The four FL1 implementation VIs above are absent from this checkout **and from
its bundled `20210421-source_solaris.tar.gz` archive**. Their references survive
in the DEVIL661 entry points. Consequently the final physical write routine,
output timing, startup direction configuration and limit-switch processing
cannot be reconstructed exactly from the available code.

## 3. Meaning of the static database fields

Example from `DEVIL661.DBSta`:

```text
#FL2TT001
@HCI(S)[(I32),(DBL),DU32]
FL1,FL2TT001,2000
@IO(A)[(DBL),A16M,DU32,DU32]
IEndRngI,E3FF1E00,4,2
IEndRngO,E3FF1E00,4,3
OFlagaIn,E3FF1E00,6,0
OFlagOut,E3FF1E00,6,1
OLmp1 On,E3FF1E00,6,2
OLmp2 On,E3FF1E00,6,3
```

The FL1 static control type contains an array of `IOSta` clusters. Its
`IO1DSta.ctl` fields establish the column order:

| Column | Control field | Meaning |
| --- | --- | --- |
| 1 | `chName` | Symbolic I/O signal identifier |
| 2 | `baseAdd` | Base address encoded using the database's `A16M` format |
| 3 | `portNum` | Port selector, decimal `DU32` |
| 4 | `chNum` | Channel/bit selector, decimal `DU32` |

The first column is represented as a DBL in the LabVIEW type. The readable
signal names are database identifiers; they are not floating-point measurements.
`DU32` describes the stored port/channel numbers. It does **not** prove that the
hardware is accessed with 32-bit VME cycles.

The `E3FF...` base values are retained exactly as supplied. Do not copy them
into a modern Linux process as native pointers, or assume that `base + port`
is a usable register address. The `A16M` address conversion, host mapping,
port stride, byte lanes, endianness and access width must be established from
the loader/driver and board documentation. Even the apparent low 16-bit VME
offset is not a replacement for that mapping information.

`FL1HCIsta.ctl` names the third HCI field `maxCmdExeTime`; the database sets it
to `2000`. This is a command-execution limit field, **not an output pulse width**.
The unit and enforcement must be confirmed in the missing implementation.

## 4. Exact pTLi I/O assignments from the database

In the following table, `port.bit` denotes the database selectors, not a byte
offset calculation. Base addresses are hexadecimal. Ports and bit indices
are decimal.

| Flag | Base (`A16M`) | IN limit | OUT limit | Insert output | Retract output | Lamp 1 | Lamp 2 |
| --- | --- | --- | --- | --- | --- | --- | --- |
| FL2TT001 | `0xE3FF1E00` | 4.2 | 4.3 | 6.0 | 6.1 | 6.2 | 6.3 |
| FL2TT002 | `0xE3FF1E00` | 4.4 | 4.5 | 7.0 | 7.1 | 7.2 | 7.3 |
| FL2TR001 | `0xE3FF2E00` | 0.4 | 0.5 | 3.0 | 3.1 | 3.2 | 3.3 |
| FL2TR002 | `0xE3FF2E00` | 4.0 | 4.1 | 5.0 | 5.1 | 5.2 | 5.3 |

Signal names are `IEndRngI`, `IEndRngO`, `OFlagaIn` (spelling in the DB),
`OFlagOut`, `OLmp1 On`, `OLmp2 On`.

For example, FL2TT001 uses two inputs in port 4 and four outputs in port 6.
The selected video for this same flag uses serial mux addresses 4 → 5 → 10.
The occurrence of “4” in both descriptions is coincidental: a VME port number
and a serial slave address belong to different address spaces.

After the board/driver confirms bit numbering, a channel index `n` corresponds
to a logical mask `1 << n` (bits 0–5: `01`, `02`, `04`, `08`, `10`, `20` in hex).
This defines masks only; it does not establish electrical polarity or safe
write values. Preserve unrelated channels when modifying shared registers.

## 5. Readbacks and state interpretation

`fetchFL1Sta_mc.vi` and `fetchFL1Dyn_mc.vi` read Memcached static and dynamic
data (their source contains `_STA` and `_DYN` key suffixes). The static data
contains the I/O mapping. The dynamic type contains `IODyn` entries with
`chName` and Boolean `value`, plus HCI status including `FlagIN`, `OFF/ON`,
`cmdExecution`, `busy`, `onLine`, `cmdExeStartTime` and `errorMask`.

`DEVIL661.DBDyn` gives the pTLi records initial values of IN limit = 0,
OUT limit = 1 and all four outputs = 0. This supports the *intended* starting
state “out with outputs inactive”. It is a startup file, **not a live hardware
measurement**, and does not by itself prove active-high electrical inputs.

Once input polarity and normalization have been established, the useful
logical interpretation is:

| Normalized IN limit | Normalized OUT limit | Physical interpretation |
| --- | --- | --- |
| 1 | 0 | Fully inserted |
| 0 | 1 | Fully retracted |
| 0 | 0 | Neither end reached; moving or stopped between limits |
| 1 | 1 | Contradictory limits; investigate wiring, polarity or input faults |

This table is a proposed interpretation for an EPICS motion implementation,
not a claim that the missing `FL1ctrl.vi` implements exactly these states.
Command acceptance or an output latch cannot prove that the flag arrived;
physical completion requires the corresponding valid end-switch readback.

## 6. Controller ownership and what still needs recovery

A local DCS maintenance-log entry dated **12 January 2017**, “sostituzione
DEVIL361 con DEVIL661” (ID `20170112.1`), records migration of Flags & GWO
from the Apple/Lextel DEVIL361 to VMIC **dante063**, running DEVIL661.
It also records the new combo `Flags.vi`, Ethernet IP-table registration,
and a change to `FL1HCIDyn` field ordering. Thus legacy flattened dynamic
records cannot safely be decoded with an arbitrary older typedef.

This is historical provenance, not verification that dante063 is still the
current owner. No VME crate was probed or written during this investigation.
The Moxa TCP endpoint exposes serial mux communication; no VME register
access protocol has been established on that endpoint.

To reproduce physical control, recover the following concrete information:

1. `FL1Cmd.vi`, `FL1ctrl.vi`, `initHWFL1.vi`, `GFL1Loader_mc.vi` and their
   digital-I/O subVIs from the actual DEVIL661 installation.
2. Board model, crate/slot, register manual, jumper/address settings and the
   current CPU/bridge that owns the `E3FF1E00` and `E3FF2E00` mappings.
3. `A16M` conversion, register width/stride, byte order, direction-register
   initialization, input/output polarity and masked-write behavior.
4. Exact MOVE sequencing: whether valve outputs are pulsed or latched,
   pulse duration, opposite-output clearing, completion timeout, fault behavior,
   command serialization and any beam/plant interlocks.
5. The currently supported access route: local VME driver, deployed VME proxy,
   or a maintained DCS service on the controller. An Ethernet command path to
   a DEVIL does not by itself supply a general VME register API.

The checkout README explicitly lists unresolved Solaris VME libraries and a
VME proxy “to be developed”. Conversely, `VSSA_I8_lnx.vi` / `VSSA_I32_lnx.vi`
reference `liblv2vmechaos.lvlib` read/write helpers. These show migration work,
but neither establishes a working flag-I/O backend or its deployed endpoint.
A motion IOC needs that backend and the missing sequencing information before
its outputs can faithfully replace the legacy controller.

## 7. Complete FL1 mapping in the supplied static database

Each row lists the shared input port, IN/OUT bit numbers, and output port.
The four output bits are insert/retract/lamp1/lamp2. These are all records in
this database snapshot; its header documents later FL1/FLS and FL2/FLD naming
changes, so confirm current canonical element names before integration.

| Element | Base (`A16M`) | Input port | IN / OUT bits | Output port | Insert / retract / lamp1 / lamp2 bits |
| --- | --- | --- | --- | --- | --- |
| BPFTM001 | `0xE3FF1E00` | 0 | 0 / 1 | 1 | 0 / 1 / 2 / 3 |
| FL1TS001 | `0xE3FF1E00` | 0 | 2 / 3 | 2 | 0 / 1 / 2 / 3 |
| FL1TB001 | `0xE3FF1E00` | 0 | 4 / 5 | 3 | 0 / 1 / 2 / 3 |
| FL1TB002 | `0xE3FF1E00` | 4 | 0 / 1 | 5 | 0 / 1 / 2 / 3 |
| FL2TT001 | `0xE3FF1E00` | 4 | 2 / 3 | 6 | 0 / 1 / 2 / 3 |
| FL2TT002 | `0xE3FF1E00` | 4 | 4 / 5 | 7 | 0 / 1 / 2 / 3 |
| FL2TL001 | `0xE3FF2E00` | 0 | 0 / 1 | 1 | 0 / 1 / 2 / 3 |
| FL2TL002 | `0xE3FF2E00` | 0 | 2 / 3 | 2 | 0 / 1 / 2 / 3 |
| FL2TR001 | `0xE3FF2E00` | 0 | 4 / 5 | 3 | 0 / 1 / 2 / 3 |
| FL2TR002 | `0xE3FF2E00` | 4 | 0 / 1 | 5 | 0 / 1 / 2 / 3 |
| FL2A1001 | `0xE3FF2E00` | 4 | 2 / 3 | 6 | 0 / 1 / 2 / 3 |
| FL2A2001 | `0xE3FF2E00` | 4 | 4 / 5 | 7 | 0 / 1 / 2 / 3 |
| FL1L1001 | `0xE3FF5E00` | 0 | 0 / 1 | 1 | 0 / 1 / 2 / 3 |
| FL1L2001 | `0xE3FF5E00` | 0 | 2 / 3 | 2 | 0 / 1 / 2 / 3 |
| FL1L2002 | `0xE3FF5E00` | 0 | 4 / 5 | 3 | 0 / 1 / 2 / 3 |
| FL1TT001 | `0xE3FF7E00` | 0 | 0 / 1 | 1 | 0 / 1 / 2 / 3 |
| FL1TT002 | `0xE3FF7E00` | 0 | 2 / 3 | 2 | 0 / 1 / 2 / 3 |
| FL1TT003 | `0xE3FF7E00` | 0 | 4 / 5 | 3 | 0 / 1 / 2 / 3 |
| FL1TP001 | `0xE3FF7E00` | 4 | 0 / 1 | 5 | 0 / 1 / 2 / 3 |
| FL1TP002 | `0xE3FF7E00` | 4 | 2 / 3 | 6 | 0 / 1 / 2 / 3 |
| FL1PL101 | `0xE3FF7E00` | 4 | 4 / 5 | 7 | 0 / 1 / 2 / 3 |
| FL1TE001 | `0xE3FFEE00` | 0 | 0 / 1 | 1 | 0 / 1 / 2 / 3 |
| FL1TE002 | `0xE3FFEE00` | 0 | 2 / 3 | 2 | 0 / 1 / 2 / 3 |
| FL1TE003 | `0xE3FFEE00` | 0 | 4 / 5 | 3 | 0 / 1 / 2 / 3 |
| FL1EL101 | `0xE3FFEE00` | 4 | 0 / 1 | 5 | 0 / 1 / 2 / 3 |
| FL1ELPSM | `0xE3FFEE00` | 4 | 2 / 3 | 6 | 0 / 1 / 2 / 3 |

## 8. Source inventory and verification limits

Local source root: `/Users/michelottilabs/tmp/DCS-LINUX`.
The following paths are relative to that root:

- `0_classes/FL1/console/Flags.vi`: operator services and orchestration.
- `0_classes/FL1/console/fetchFL1{Sta,Dyn}_mc.vi`: cached data reads.
- `0_classes/FL1/controlTypes/FL1{Sta,Dyn,HCIsta,HCIDyn}.ctl` and
  `common/controlTypes/IO/{IO1DSta,IODyn}.ctl`: data-field definitions.
- `1_paradise/util/sendCommandCombo.vi`, `sendCommand1To2HP.vi`,
  `sendCommand1To3_eth.vi`: choice of command transport.
- `devils/DEVIL661/{command661,control661,initHW661,LoadRTDB661}.vi`:
  references to the required class implementations.
- `devils/DEVIL/LoadRTDB.vi`, `control.vi`,
  `3_hell/DEVILConfig/mappingDevilVMEMem.vi`, `lib/vme/VSSA_*_lnx.vi`:
  general architecture and VME migration evidence.

Additional local sources:

- Project inputs `DEVIL661.DBSta` and `DEVIL661.DBDyn` (not committed with
  this documentation); mappings are reproduced above for repository readers.
- `docs/CD-15.pdf`, *Upgrade of the DAΦNE Diagnostic Fluorescent Flags
  System*, 4 March 2007, pp. 2–4 and video wiring table on p. 8.
- `/Users/michelottilabs/progetti/confluence-docs/export/LNF DA Control Group/LNF DA Control Group/Trouble ticketing/DCS_log.md`,
  entry `20170112.1` for the historical VMIC ownership.

The VI resources were parsed from disk without executing or saving them.
Some older VIs yielded dependency lists and descriptions but not a decoded
block diagram; those references establish dependencies, not detailed control
flow. The database table was checked against every FL1 I/O record. There has
been no physical VME read, write, valve actuation or lamp test.

SHA-256 of the database inputs used for this report:

- `DEVIL661.DBSta`: `9da79fbda194479e2dc6ba018d29243aca1106bbf3e6593895e93cf1b82fc128`
- `DEVIL661.DBDyn`: `3d21f034cb2b70ceb70ee6e6387c820958265d20b8d7053da760756494d3b97f`

## 9. Recovered controller implementation

Sources, on dafnenfs (192.168.192.248): `/u2/dcs/source_linux/0_classes/FL1/`
(`cmd`, `ctrl`, `initHW`, `database`) and `/u2/dcs/source_linux/3_hell/drivers/OR/`.
The compiled x86 code of the VIs was disassembled; nothing was run on hardware.

- **Board**: OR VMIO12 carrier, four Z8536 CIO chips, with VMIO16 (input) and
  VMIO17 (output) modules. A16, byte access. CIO *n* is at offset `0x40 * n`:
  port A `0x21`, port B `0x11`, port C `0x01`, control `0x31`.
- **Address**: the A16 base is the low 16 bits of the database address, so
  `0xE3FF1E00` is `0x1E00` (inferred from the 64 kB short space mapping).
- **Port and channel**: database port *p* is port A (even) or B (odd) of CIO
  *p*/2, the channel is the bit. An `initHWFL1` comment gives six flags per carrier.
- **MOVE**: set the bit of one solenoid, wait 500 ms, clear it. It is a pulse,
  not a level. Done when the switch of the target is on and the other is off.
- **LAMP**: one bit, left set (from the calls in the VI, not disassembled in detail).
- **Setup**: CIO reset, polarity and direction of each port, then enable
  (register 1 = `0x94`).

Not verified: port polarity (`0xFF`, inverting, inferred from the only constant in
`initHWFL1`), the address modifier of the legacy window, the unit and the
enforcement of `maxCmdExeTime` (2000, taken as ms), any interlock outside these VIs.

The EPICS replacement, a `VMIO12` driver in an RTEMS IOC that runs on dante063 in
place of Linux and DEVIL661, is in preparation: not published, not tried on hardware.

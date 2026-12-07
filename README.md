# GWO EPICS IOC and Phoebus panel

Python IOC using the same epik8s-pyioc / iocmng / pythonSoftIOC runtime as
`semhodoscope`. Serves Channel Access and PV Access. The OPI writes enum PVs;
there is no LabVIEW event-stream protocol or DCS command bus between OPI and IOC.

## Current hardware validation

The TCP socket at **192.168.190.51:4001** accepted a connection on 7 December 2026.
It supplied no unsolicited data. No hardware commands were sent.

**The simulator works; live switching is not commissioned.** The supplied GWO
LabVIEW files are console and type-definition VIs: the main console reads
Memcached and calls `sendCommandCombo.vi`. Its physical serial/VISA driver is
not included, including in the bundled Solaris source archive's GWO directory.
VISA defines transport operations, not the multiplexer command syntax.
The multiplexer model/manual or the original VISA read/write VI is needed to
complete `profile.template.json`: read query, set command, reply grammar,
termination, device addressing, acknowledgements, and physical channel mapping.
The template deliberately fails validation. Its channel numbers are examples,
not a recovered wiring map. This implementation assumes an ASCII, terminated,
request/reply protocol; binary frames, checksums, unsolicited messages or
write-only devices will require adapting the driver when the protocol is known.

## Local simulation

```sh
cd gwo-flags
python3 -m venv .venv
.venv/bin/pip install -e '.[test]'
.venv/bin/pyioc check --devtype gwo
.venv/bin/pyioc-run example.yaml --check
.venv/bin/pyioc-run example.yaml
```

Open `opi/gwo.bob` in Phoebus, with macros `P=TEST:DIAG,R=GWO`.
The three selections switch immediately. The simulator exercises the same driver
interface and readback PVs as the live backend; it does not open a network resource.

```sh
caput TEST:DIAG:GWO:SLM Positrons
caput TEST:DIAG:GWO:Monitor 'Acc. Ext'
caput TEST:DIAG:GWO:Trigger Extraction
caget TEST:DIAG:GWO:SLMReadback
```

## PV interface

All names below have prefix `$(P):$(R):`. Selections start at zero but are **never
written to hardware during startup or reconnection**. Readbacks report actual
hardware state independently of the requested selections.

| PV | Access | Meaning |
| --- | --- | --- |
| SLM | rw enum | Electrons / Positrons |
| Monitor | rw enum | Linac / Acc. Inj / Acc. Ext |
| Trigger | rw enum | Injection / Extraction |
| SLMReadback, MonitorReadback, TriggerReadback | ro enum | Unknown, followed by the corresponding selection labels |
| SLMChannel, MonitorChannel, TriggerChannel | ro integer | Raw hardware input channel; -1 before first acquisition |
| SLMMismatch, MonitorMismatch, TriggerMismatch | ro bool | Requested selection differs from the hardware readback; MINOR alarm |
| Connected | ro bool | Driver connection; disconnected has MAJOR alarm |
| Simulated | ro bool | Running the simulator |
| WritesEnabled | ro bool | Simulator, or live writes enabled in configuration |
| CommandStatus | ro string | Pending, confirmed, timeout or switch failure |
| LastError, LastErrorLong | ro string / CHAR waveform | Framework communication/write error |
| Updates | ro integer | Successful polls, not proof of hardware acquisition freshness |
| LastPoll | ro float | Unix time of the last successful readback |

Unknown channel values remain visible as raw channels and map to `Unknown`.
A disconnected record can retain its previous readback: always check Connected
and EPICS alarm quality. Identical readbacks cannot establish serial device
acquisition freshness.

## Moxa and VISA

`example-live.yaml` selects the supplied Moxa address, `transport: visa`, with
`simulate: false` and `enable_writes: false`. The default VISA resource is:

```
TCPIP::192.168.190.51::4001::SOCKET
```

The default `visa_backend: '@py'` uses PyVISA-py without NI-VISA. Set
`visa_backend: ''` to use an installed system VISA implementation; or select
`transport: socket` for an equivalent plain TCP transport. Baud rate, parity,
stop bits and serial electrical mode belong to the Moxa serial-port configuration.
They are not configured through a TCPIP SOCKET VISA resource.

Copy `profile.template.json` to the configured path, replace all placeholders
and sample channel numbers using verified hardware documentation, and set
`verified: true` only once those values have been checked. Start in read-only
mode and verify all three readbacks before setting `enable_writes: true`.

Profile sections contain a `query`, a `response` full-match regex with named
`(?P<channel>...)` group, a `set` format string with one `{channel}`, and an
optional `ack` full-match regex. Query and set strings exclude `termination`;
the transport appends it. An addressed multidrop device can include its
selector-specific address in each query and set string. If a set command echoes
or acknowledges, configure `ack` to consume that reply before polling.

After a switch the IOC waits for independently queried readback confirmation.
Additional writes are rejected while a switch is pending. A timeout produces a
visible command status and mismatch. Failed commands are never replayed on
reconnect. The IOC serializes all access to this Moxa connection.

## epik8s deployment

Build and publish the image before deploying; no image was published as part of
this work:

```sh
docker build -t ghcr.io/infn-epics/gwo-flags:0.1.0 .
pyioc defaults --spec src/gwo_ioc/pyioc.yaml
```

Use the generated defaults under `iocDefaults.gwo`, and the contents of
`example-live.yaml` under the beamline's IOC entry. Use `devtype: gwo` and
`start: pyioc-run`; the package supports CA and PVA. Keep even a single device
inside a `devices:` list for the epik8s screen launcher. The profile path must
exist inside the container, for example on the beamline's mounted config share.

## Validation

```sh
.venv/bin/pytest -q
python3 opi/make_bob.py
```

Tests cover enum selections, read-only refusal, verified-profile gating,
confirmation, mismatch/timeout, malformed replies, VISA resource configuration,
fragmented TCP replies, and an IOC process serving real CA PVs on localhost.
The Phoebus file is generated XML; PV references are checked against the IOC
configuration. Hardware protocol behavior and the rendered Phoebus display have
not been tested against the physical device.

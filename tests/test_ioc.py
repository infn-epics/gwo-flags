"""The IOC over real Channel Access, on the simulator: start it, read and write its PVs."""

import os
from pathlib import Path
import socket
import subprocess
import sys
import time
import threading
import yaml
from gwo_ioc import protocol

import pytest

def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def _wait(predicate, timeout=10.0):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        try:
            if predicate():
                return True
        except Exception:
            pass
        time.sleep(0.05)
    return predicate()


def _server_env(port: int, **extra) -> dict:
    """A private Channel Access / PV Access server on localhost: tests never see the beamline."""
    return dict(os.environ, EPICS_CA_SERVER_PORT=str(port), EPICS_CAS_INTF_ADDR_LIST="127.0.0.1",
                EPICS_CA_AUTO_ADDR_LIST="NO", EPICS_PVAS_INTF_ADDR_LIST="127.0.0.1",
                EPICS_PVAS_SERVER_PORT=str(_free_port()), EPICS_PVAS_BROADCAST_PORT=str(_free_port()),
                EPICS_PVA_AUTO_ADDR_LIST="NO", **extra)


PORT = _free_port()
# pyepics reads these when it first connects
os.environ.update(EPICS_CA_ADDR_LIST="127.0.0.1", EPICS_CA_AUTO_ADDR_LIST="NO",
                  EPICS_CA_SERVER_PORT=str(PORT))
epics = pytest.importorskip("epics")

EXAMPLE = Path(__file__).resolve().parent.parent / "example.yaml"
P = 'TEST:DIAG:GWO:'


def get(pv, **kwargs):
    return epics.caget(P + pv, timeout=2, **kwargs)


def put(pv, value):
    assert epics.caput(P + pv, value, wait=True, timeout=5) == 1, pv


@pytest.fixture(scope="module", autouse=True)
def ioc(tmp_path_factory):
    listener = socket.socket(); listener.bind(("127.0.0.1", 0)); listener.listen(); listener.settimeout(0.1)
    bus_port = listener.getsockname()[1]
    stop = threading.Event()
    bus = {"channels": {1: 0, 2: 0, 3: 0}, "writes": [], "bad": False}
    def serve():
        while not stop.is_set():
            try: conn, _ = listener.accept()
            except socket.timeout: continue
            except OSError: return
            with conn:
                conn.settimeout(0.1); data = b""
                while not stop.is_set():
                    try: chunk = conn.recv(64)
                    except socket.timeout: continue
                    except OSError: break
                    if not chunk: break
                    data += chunk
                    while b"\r" in data:
                        frame, data = data.split(b"\r", 1); frame += b"\r"
                        address = int(frame[1:3], 16)
                        if frame.startswith(b"R"):
                            code = 0xC3 if bus["bad"] else protocol.CHANNEL_STATUS[bus["channels"][address]]
                            reply = f"R{address:02X}{code:02X}\r".encode()
                        else:
                            bus["writes"].append(frame)
                            bus["channels"][address] = int(frame[3:5]); reply = frame
                        try: conn.sendall(reply)
                        except OSError: break
    thread = threading.Thread(target=serve); thread.start()
    config = yaml.safe_load(EXAMPLE.read_text())
    config["devices"].append(dict(name="LIVE", simulate=False, server="127.0.0.1", port=bus_port,
        enable_writes=True, character_delay=0, timeout=0.2, poll_period=0.1,
        routing={n: dict(address=i, channels=list(range(1, count+1)))
                 for i,(n,count) in enumerate((("SLM",2),("Monitor",4),("Trigger",2)),1)}))
    local = tmp_path_factory.mktemp("ioc") / "config.yaml"; local.write_text(yaml.safe_dump(config))
    proc = subprocess.Popen([sys.executable, "-m", "epik8s_pyioc.runner", str(local), "--spec", str(EXAMPLE.parent / "src/gwo_ioc/pyioc.yaml")], env=_server_env(PORT, PYTHONPATH=str(EXAMPLE.parent / "src")))
    try:
        assert _wait(lambda: get("Connected") == 1, 30), "IOC did not start"
        assert _wait(lambda: live_get("DataValid") == 1, 15)
        yield bus
    finally:
        proc.terminate()
        proc.wait(timeout=15)
        stop.set(); listener.close(); thread.join(timeout=3)


def test_selection_and_readback():
    for name in ['SLM', 'Monitor', 'Trigger']:
        assert get(name) == 0
        assert _wait(lambda: get(name + 'Readback') == 1)
        put(name, 1)
        assert _wait(lambda: get(name + 'Readback') == 2)
        assert get(name + 'Mismatch') == 0
    assert get('Simulated') == 1
    assert get('LastError') == ''
    assert get('Connected') == 1
    assert get('SLM.DESC') is not None


def live_get(name):
    return epics.caget('TEST:DIAG:LIVE:'+name, timeout=2)


def test_live_tcp_switch_and_startup(ioc):
    assert ioc['writes'] == []
    assert live_get('SLMReadback') == 1  # Off
    assert epics.caput('TEST:DIAG:LIVE:SLM', 2, wait=True, timeout=3) == 1
    assert _wait(lambda: live_get('SLMReadback') == 3)
    assert ioc['writes'] == [b'W0102\r']
    assert live_get('SLMState') == 2  # selected after a real R reply


def test_disconnect_invalidates_and_reconnect_republishes_same_readback(ioc):
    ioc['bad'] = True
    try:
        assert _wait(lambda: live_get('Connected') == 0)
        assert live_get('SLMReadback') == 0
        assert live_get('CanWrite') == 0
        assert live_get('DataValid') == 0
        assert live_get('SLMState') == 0
        previous_age = live_get('DataAge')
        assert _wait(lambda: live_get('DataAge') > previous_age + 0.1)
    finally:
        ioc['bad'] = False
    assert _wait(lambda: live_get('DataValid') == 1, 15)
    assert _wait(lambda: live_get('SLMReadback') == 3)  # same value as before the outage
    assert _wait(lambda: live_get('CanWrite') == 1)
    assert ioc['writes'] == [b'W0102\r']  # no replay on reconnect


def test_ptli_camera_over_ca():
    assert _wait(lambda: get('CameraAvailable') == 1)
    put('Camera',0)
    assert _wait(lambda: get('CameraReadback') == 1)
    for index in range(1,6):
        put('Camera', index)
        assert _wait(lambda: get('CameraReadback') == index+1)
        assert get('MonitorReadback') == 4  # Acc. Ext
        assert get('CameraState') == 2
    put('Monitor',1)  # manual change to Linac invalidates the complete pTLi route
    assert _wait(lambda: get('CameraReadback') == 0)
    put('Camera',0)
    assert _wait(lambda: get('CameraReadback') == 1)
    assert get('MonitorReadback') == 1  # analyzer Off


def test_every_zone_over_ca():
    from gwo_ioc import video
    for zone, names in video.ZONES:
        for name in (names[0], names[-1]):
            put('Video', name)
            assert _wait(lambda: get('VideoReadback') == name), name
            assert get('VideoState') == 2
            assert get('VideoZone') == video.ZONE_NAMES.index(zone)
            assert get('MonitorReadback') == 1 + ('Off', 'Linac', 'Acc. Inj', 'Acc. Ext').index(video.final_input(name))
    put('VideoZone', 0)  # display only: the route stays
    assert _wait(lambda: get('VideoZone') == 0)
    assert get('VideoReadback') == 'FL1EL101'
    assert epics.caput(P + 'Video', 'FL9XX001', wait=True, timeout=5) == 1
    assert _wait(lambda: get('LastError') != '')
    put('Video', 'Off')
    assert _wait(lambda: get('VideoReadback') == 'Off')

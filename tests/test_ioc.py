"""The IOC over real Channel Access, on the simulator: start it, read and write its PVs."""

import os
from pathlib import Path
import socket
import subprocess
import sys
import time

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
def ioc():
    proc = subprocess.Popen([sys.executable, "-m", "epik8s_pyioc.runner", str(EXAMPLE), "--spec", str(EXAMPLE.parent / "src/gwo_ioc/pyioc.yaml")], env=_server_env(PORT, PYTHONPATH=str(EXAMPLE.parent / "src")))
    try:
        assert _wait(lambda: get("Connected") == 1, 30), "IOC did not start"
        yield
    finally:
        proc.terminate()
        proc.wait(timeout=15)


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

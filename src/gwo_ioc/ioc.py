"""GWO IOC on epik8s-pyioc / iocmng, serving CA and PVA."""

from __future__ import annotations

import logging
import os
from pathlib import Path
import signal
import threading
import time

import numpy as np
import yaml
from iocmng.base.task import TaskBase
from iocmng.core.plugin_spec import PluginSpec

from .driver import make_driver

log = logging.getLogger(__name__)

CONFIG = Path(__file__).with_name("config.yaml")
MAX_STRING = 39   # DBR_STRING holds 40 bytes including the terminator
MAX_ERROR = 240


def padded_chars(text: str, length: int = MAX_ERROR) -> np.ndarray:
    """A char waveform always published full length, NUL padded (Phoebus cannot decode shorter arrays)."""
    data = text.encode(errors="replace")[:length]
    return np.frombuffer(data.ljust(length, b"\0"), dtype=np.uint8)


class DeviceIOC(TaskBase):
    """One device, <iocprefix>:<device name>:<PV>.

    iocmng reads the driver PVs every poll_period, then every ``interval`` evaluates the
    transforms and rules of config.yaml and calls :meth:`execute`.
    """

    def __init__(self, *args, device, **kwargs):
        self.device = device   # the resolved pyioc Device: its parameters as attributes
        super().__init__(*args, **kwargs)

    def initialize(self) -> None:
        pass

    def execute(self) -> None:
        """Publish readback age even when a failed driver has stopped updating values."""
        timestamp = float(self.link_values.get("LastPoll", 0) or 0)
        self.pvs["DataAge"].set(max(0.0, time.time()-timestamp) if timestamp else -1.0)

    def cleanup(self) -> None:
        pass

    def create_driver(self):
        return make_driver(self.device)

    # --- the standard PVs of every epik8s-pyioc device ---------------------------------

    def build_pvs(self) -> None:
        from softioc import builder

        # A camera command must run even when its requested value is unchanged:
        # manual mux controls may have changed the physical path in the meantime.
        camera = self.plugin_spec.inputs.pop("Camera")
        source = self.plugin_spec.inputs.pop("Video")
        try:
            super().build_pvs()   # leaves the builder on this device's prefix
        finally:
            self.plugin_spec.inputs["Camera"] = camera
            self.plugin_spec.inputs["Video"] = source
        self.pvs["Camera"] = builder.mbbOut("Camera", *camera.choices, initial_value=0,
            on_update=self._make_driver_put("Camera", camera), always_update=True)
        self.pvs["Video"] = builder.stringOut("Video", initial_value="Off",
            on_update=self._make_driver_put("Video", source), always_update=True)
        self.pvs["DataAge"] = builder.aIn("DataAge", initial_value=-1.0, EGU="s", PREC=1,
                                         HIGH=max(3*self.device.poll_period, 3*self.device.timeout), HSV="MINOR")
        self.pvs["Connected"] = builder.boolIn("Connected", initial_value=0, ZNAM="Disconnected",
                                               ONAM="Connected", ZSV="MAJOR")
        self.pvs["LastError"] = builder.stringIn("LastError", initial_value="")
        self.pvs["LastErrorLong"] = builder.WaveformIn("LastErrorLong", initial_value=padded_chars(""),
                                                       length=MAX_ERROR, FTVL="CHAR")

    def on_driver_connection(self, connected: bool) -> None:
        self.pvs["Connected"].set(int(connected))
        if not connected:
            for name in ("CanWrite", "Busy", "DataValid", "CameraCanWrite", "CameraReadback", "CameraState"):
                self.pvs[name].set(0)
                self.link_values[name] = 0
            for name, text in (("CameraRoute", "Readback unavailable"), ("VideoReadback", "Unknown")):
                self.pvs[name].set(text)
                self.link_values[name] = text
            self.pvs["VideoState"].set(0)
            self.link_values["VideoState"] = 0
            for selector in ("SLM", "Monitor", "Trigger"):
                for suffix, value in (("Readback", 0), ("State", 0), ("Channel", -1), ("Mismatch", 0)):
                    self.pvs[selector+suffix].set(value)
                    self.link_values[selector+suffix] = value

    def on_driver_error(self, message: str) -> None:
        self.pvs["CanWrite"].set(0)
        self.link_values["CanWrite"] = 0
        self.pvs["CameraCanWrite"].set(0)
        self.link_values["CameraCanWrite"] = 0
        self.pvs["LastError"].set(message[:MAX_STRING])
        self.pvs["LastErrorLong"].set(padded_chars(message))

    def on_driver_recovered(self) -> None:
        self.pvs["LastError"].set("")
        self.pvs["LastErrorLong"].set(padded_chars(""))


def run(instance) -> int:
    """pyioc-run entrypoint: one DeviceIOC per device, all served by this process."""
    from iocmng.core import pv_client
    from softioc import asyncio_dispatcher, builder, softioc

    logging.basicConfig(level=getattr(logging, instance.log_level),
                        format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    interfaces = [i.strip() for i in instance.interfaces.split(",") if i.strip() and i.strip() != "0.0.0.0"]
    if interfaces:
        os.environ.setdefault("EPICS_CAS_INTF_ADDR_LIST", " ".join(interfaces))
        os.environ.setdefault("EPICS_PVAS_INTF_ADDR_LIST", " ".join(interfaces))
    pv_client.init(pva=str(instance.params.get("link_protocol", "ca")) == "pva")
    config = yaml.safe_load(CONFIG.read_text()) or {}
    tasks = []
    for device in instance.devices:
        name = device.name or instance.iocname
        # the values.yaml parameters are seen by iocmng (simulate, poll_period) and by expressions
        parameters = {**dict(instance.params), **dict(device.params)}
        spec = PluginSpec.from_config(config=config, parameters_override=parameters, default_prefix=name.upper())
        task = DeviceIOC(name=name, plugin_spec=spec, device=device)
        task.pv_prefix = device.prefix.rstrip(":")
        task.build_pvs()
        tasks.append(task)
        log.info("device %s: prefix %s%s", device.name or "-", device.prefix,
                 " (simulated)" if device.simulate else "")
    builder.LoadDatabase()
    softioc.iocInit(asyncio_dispatcher.AsyncioDispatcher())

    stop = threading.Event()
    for sig in (signal.SIGINT, signal.SIGTERM):
        signal.signal(sig, lambda *_: stop.set())
    for task in tasks:
        task.initialize()
        task.start()
    stop.wait()
    for task in tasks:
        task.stop()
    pv_client.close()
    return 0

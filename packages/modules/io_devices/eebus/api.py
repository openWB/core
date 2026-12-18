#!/usr/bin/env python3
from copy import deepcopy
from pathlib import Path
import logging
import platform
import subprocess
from threading import Lock
from typing import Optional, Any
from paho.mqtt.client import Client, ConnectFlags
from paho.mqtt.properties import Properties
from paho.mqtt.reasoncodes import ReasonCode

from control import data
from dataclass_utils import asdict
from helpermodules.broker import BrokerClient
from helpermodules.pub import Pub
from helpermodules.utils.run_command import run_command
from helpermodules.utils.topic_parser import decode_payload
from modules.common.abstract_device import DeviceDescriptor
from modules.common.component_state import IoState
from modules.common.configurable_io import ConfigurableIo
from modules.io_devices.eebus.config import AnalogInputMapping, CertInfo, DigitalInputMapping, Eebus

log = logging.getLogger(__name__)
control_command_log = logging.getLogger("steuve_control_command")

cert_path = f"{Path(__file__).resolve().parents[4]}/data/config/eebus/certs"

# Fehlercodes des eebus clients
# 1: "FEHLER: Zu wenig Argumente! Erwartet: <port> <remoteski> <certfile> <keyfile> <logpath>"
# 2: "FEHLER: Zertifikat oder Key ungültig"
# 4: "FEHLER: Port ungültig"
# 5: "FEHLER: MQTT nicht erreichbar"
# 6: "FEHLER: Keine Verbindung zur Steuerbox (Controlbox) aufgebaut!"
# 7: "FEHLER: Remote SKI leer!"
# 8: "FEHLER: Der entfernte Dienst hat das Vertrauen verweigert."


def get_executable_path() -> Optional[str]:
    machine = platform.machine()
    bits, linkage = platform.architecture()
    eebus_executable = f"{Path(__file__).resolve().parents[0]}/eebus_hems_client-{machine}_{linkage}"

    log.debug("System Info:")
    log.debug(f"Architecture: ({(bits, linkage)})")
    log.debug(f"Machine: {machine}")
    log.debug(f"Node: {platform.node()}")
    log.debug(f"Platform: {platform.platform()}")
    log.debug(f"System: {platform.system()}")
    log.debug(f"Release: {platform.release()}")
    log.debug(f"using binary: '{eebus_executable}'")

    if not Path(eebus_executable).is_file():
        log.error(f"file '{eebus_executable}' does not exist!")
        return None
    return eebus_executable


def create_io(config: Eebus):
    received_topics = {}
    broker = None
    process = None
    stopped = False
    process_lock = Lock()

    def run_eebus():
        nonlocal process
        log.debug(f"Starte EEbus-Client für Steuerbox mit ID {config.id} und "
                  f"SKI {config.configuration.remote_ski}")
        process = None
        executable = get_executable_path()
        if executable is None:
            raise FileNotFoundError("EEBus-Client für diese Plattform nicht gefunden.")
        process = subprocess.Popen(
            [executable,
             str(config.configuration.port),
             config.configuration.remote_ski,
             f"{cert_path}/hems-cert-{config.id}.pem",
             f"{cert_path}/hems-key-{config.id}.pem",
             str(config.id),
             f"{Path(__file__).resolve().parents[4]}/ramdisk/eebus_hems_client.log"],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL
        )

    def shutdown():
        nonlocal stopped, process
        with process_lock:
            stopped = True
            if process is not None:
                if process.poll() is None:
                    process.terminate()
                try:
                    process.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait()
            process = None
        if broker is not None:
            broker.disconnect()

    def read() -> IoState:
        with process_lock:
            if stopped:
                raise RuntimeError("EEBus-Client wurde beendet.")
            returncode = process.poll() if process is not None else None
            if process is None or returncode is not None:
                run_eebus()
                if returncode:
                    if returncode == 2:
                        msg = ("Zertifikat oder Key ungültig. Wenn das Zertifikat abgelaufen ist, bitte in "
                               "den Einstellungen ein neues Zertifikat generieren und den SKI beim VNB "
                               "aktualisieren.")
                    else:
                        msg = f"EEBus-Client beendet mit Fehlercode: {returncode}"
                    control_command_log.error(msg)
                    raise ValueError(msg)
            broker.start_finite_loop(timeout=2)
        log.debug(f"Empfange MQTT Daten für EEBus {config.id}: {received_topics}")
        io_state = IoState()
        io_state.analog_input = getattr(io_state, "analog_input", None) or {}
        io_state.analog_output = getattr(io_state, "analog_output", None) or {}
        io_state.digital_input = getattr(io_state, "digital_input", None) or {}
        io_state.digital_output = getattr(io_state, "digital_output", None) or {}

        def process_payload(payload, value_key, msg_counter_key, active_key, end_time_key):
            # 0 kennzeichnet einen Steuerbefehl ohne vorgegebenes Ende.
            end_time = payload["endTime"]
            io_state.analog_input.update({
                value_key: payload["limit"],
                msg_counter_key: payload["msgCounter"],
                end_time_key: end_time
            })
            io_state.digital_input.update({active_key: payload["isLimitActive"]})

        fault_state = received_topics.get(f"openWB/eebus/{config.id}/get/fault_state")
        if fault_state is None:
            raise RuntimeError("EEBus-Client meldet keinen Fehlerstatus.")
        if fault_state != 0:
            fault_str = (received_topics.get(f"openWB/eebus/{config.id}/get/fault_str") or
                         f"EEBus-Client meldet Fehlerstatus {fault_state}.")
            raise Exception(fault_str)

        if received_topics.get(f"openWB/eebus/{config.id}/get/lpc"):
            process_payload(
                received_topics[f"openWB/eebus/{config.id}/get/lpc"],
                AnalogInputMapping.LPC_VALUE.name,
                AnalogInputMapping.LPC_MSG_COUNTER.name,
                DigitalInputMapping.LPC_ACTIVE.name,
                AnalogInputMapping.LPC_END_TIME.name
            )
        if received_topics.get(f"openWB/eebus/{config.id}/get/lpp"):
            process_payload(
                received_topics[f"openWB/eebus/{config.id}/get/lpp"],
                AnalogInputMapping.LPP_VALUE.name,
                AnalogInputMapping.LPP_MSG_COUNTER.name,
                DigitalInputMapping.LPP_ACTIVE.name,
                AnalogInputMapping.LPP_END_TIME.name
            )

        return io_state

    def initializer():
        nonlocal broker
        nonlocal received_topics
        Path(f"{Path(__file__).resolve().parents[4]}/ramdisk/eebus_hems_client.log").touch(exist_ok=True)

        def on_connect(client: Client,
                       userdata: Any,
                       flags: ConnectFlags,
                       reason_code: ReasonCode,
                       properties: Optional[Properties]) -> None:
            client.subscribe(f"openWB/eebus/{config.id}/#")

        def on_message(client, userdata, message):
            received_topics[message.topic] = decode_payload(message.payload)

        received_topics = {}
        broker = BrokerClient(f"subscribeMqttEebus{config.id}",
                              on_connect, on_message)
        # Initialize the broker even if starting the binary fails, so read() can retry later.
        with process_lock:
            run_eebus()

    return ConfigurableIo(config=config, component_reader=read, component_writer=lambda *_: None,
                          initializer=initializer, shutdown_handler=shutdown)


device_descriptor = DeviceDescriptor(configuration_factory=Eebus)


def create_pub_cert_ski(id: int):
    Path(cert_path).mkdir(parents=True, exist_ok=True)
    run_command([
        "openssl", "req", "-x509",
        "-newkey", "ec", "-pkeyopt", "ec_paramgen_curve:prime256v1",
        "-sha256", "-keyout", f"{cert_path}/hems-key-{id}.pem",
        "-out", f"{cert_path}/hems-cert-{id}.pem",
        "-days", "365", "-nodes",
        "-subj", "/CN=HEMS/C=DE/O=openWB GmbH"
    ])

    output = run_command([
        "openssl", "x509", "-in", f"{cert_path}/hems-cert-{id}.pem", "-noout", "-text"
    ])
    cert_info = CertInfo()
    lines = output.splitlines()
    for i, line in enumerate(lines):
        if "Subject Key Identifier" in line:
            cert_info.client_ski = lines[i+1].strip().replace(":", "")
        elif "Not Before:" in line:
            cert_info.not_before = line.split("Not Before: ")[1].strip()
        elif "Not After :" in line:
            cert_info.not_after = line.split("Not After : ")[1].strip()
        elif line.strip().startswith("Issuer:"):
            cert_info.issuer = line.strip()[len("Issuer: "):].strip()
        elif line.strip().startswith("Subject:"):
            cert_info.subject = line.strip()[len("Subject: "):].strip()
    if "" == cert_info.client_ski:
        raise ValueError("SKI nicht gefunden")
    config: Eebus = deepcopy(data.data.system_data[f"io{id}"].config)
    config.configuration.cert_info = cert_info
    with open(f"{cert_path}/ski-{id}", "w") as ski_file:
        ski_file.write(cert_info.client_ski)
    Pub().pub(f"openWB/set/system/io/{config.id}/config", asdict(config))

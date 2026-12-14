#!/usr/bin/env python3
import logging
from typing import Optional, Union, Iterable
import hmac
import hashlib
import time
import uuid
from modules.common import req
from modules.common.abstract_device import DeviceDescriptor
from modules.common.component_context import SingleComponentUpdateContext
from modules.common.configurable_device import (ConfigurableDevice, ComponentFactoryByType,
                                                MultiComponentUpdater)
from modules.devices.ecoflow.stream.bat import EcoflowStreamBat
from modules.devices.ecoflow.stream.config import (EcoflowStream,
                                                   EcoflowStreamBatSetup,
                                                   EcoflowStreamCounterSetup,
                                                   EcoflowStreamInverterSetup)
from modules.devices.ecoflow.stream.counter import EcoflowStreamCounter
from modules.devices.ecoflow.stream.inverter import EcoflowStreamInverter

log = logging.getLogger(__name__)
EcoflowStreamComponent = Union[EcoflowStreamBat, EcoflowStreamCounter, EcoflowStreamInverter]
BASE_URL = "https://api-e.ecoflow.com"
MAIN_SERIAL_RETRY_INTERVAL = 600


def generate_sign(access_key: str, secret_key: str, timestamp: str, nonce: str, params: Optional[dict] = None) -> str:
    # laut Doku gehen Query-Parameter alphabetisch sortiert vor accessKey/nonce/timestamp in die Signatur ein
    parts = [f"{key}={value}" for key, value in sorted((params or {}).items())]
    parts.append(f"accessKey={access_key}&nonce={nonce}&timestamp={timestamp}")
    return hmac.new(
        secret_key.encode("utf-8"),
        "&".join(parts).encode("utf-8"),
        hashlib.sha256
    ).hexdigest()


def get_main_serial(access_key: str, secret_key: str, serial: str) -> str:
    timestamp = str(int(time.time() * 1000))
    nonce = str(uuid.uuid4())
    headers = {
        "accessKey": access_key,
        "timestamp": timestamp,
        "nonce": nonce,
        "sign": generate_sign(access_key, secret_key, timestamp, nonce, {"sn": serial}),
        "Content-Type": "application/json"
    }
    response = req.get_http_session().get(f"{BASE_URL}/iot-open/sign/device/system/main/sn?sn={serial}",
                                          headers=headers, timeout=10).json()
    main_serial = (response.get("data") or {}).get("sn")
    if str(response.get("code")) != "0" or not main_serial:
        raise Exception(f"Hauptgerät nicht ermittelbar: code {response.get('code')}, message {response.get('message')}")
    return main_serial


def check_response(response: dict, serial: str, main_serial: Optional[str]) -> None:
    if str(response.get("code")) != "0":
        raise Exception(f"EcoFlow-API meldet einen Fehler: code {response.get('code')}, "
                        f"message {response.get('message')}")
    if not response.get("data"):
        hint = "Bitte die Seriennummer des Hauptgeräts des STREAM-Systems verwenden."
        if main_serial and main_serial != serial:
            hint = f"Die Seriennummer des Hauptgeräts ist {main_serial}."
        raise Exception(f"EcoFlow liefert keine Daten für die Seriennummer {serial}. {hint}")


def create_device(device_config: EcoflowStream):
    def create_bat(component_config: EcoflowStreamBatSetup) -> EcoflowStreamBat:
        return EcoflowStreamBat(component_config=component_config, device_id=device_config.id)

    def create_counter(component_config: EcoflowStreamCounterSetup) -> EcoflowStreamCounter:
        return EcoflowStreamCounter(component_config=component_config, device_id=device_config.id)

    def create_inverter(component_config: EcoflowStreamInverterSetup) -> EcoflowStreamInverter:
        return EcoflowStreamInverter(component_config=component_config, device_id=device_config.id)

    main_serial_state = {"main_serial": None, "next_attempt": 0.0}

    def check_main_serial(access_key: str, secret_key: str, serial: str) -> None:
        if main_serial_state["main_serial"] or time.monotonic() < main_serial_state["next_attempt"]:
            return
        try:
            main_serial = get_main_serial(access_key, secret_key, serial)
        except Exception:
            log.debug("Hauptgerät konnte nicht ermittelt werden", exc_info=True)
            main_serial_state["next_attempt"] = time.monotonic() + MAIN_SERIAL_RETRY_INTERVAL
            return
        main_serial_state["main_serial"] = main_serial
        if main_serial != serial:
            log.warning(f"Die konfigurierte Seriennummer {serial} ist nicht die des Hauptgeräts ({main_serial}). "
                        "Bitte die Seriennummer des Hauptgeräts verwenden.")

    def update_components(components: Iterable[EcoflowStreamComponent]):
        access_key = device_config.configuration.access_key
        secret_key = device_config.configuration.secret_key
        serial = device_config.configuration.serial

        timestamp = str(int(time.time() * 1000))
        nonce = str(uuid.uuid4())
        sign = generate_sign(access_key, secret_key, timestamp, nonce, {"sn": serial})

        headers = {
            "accessKey": access_key,
            "timestamp": timestamp,
            "nonce": nonce,
            "sign": sign,
            "Content-Type": "application/json"
        }
        url = f"{BASE_URL}/iot-open/sign/device/quota/all?sn={serial}"

        response = req.get_http_session().get(
            url,
            headers=headers,
            timeout=10
        ).json()
        if str(response.get("code")) == "0" and not response.get("data"):
            check_main_serial(access_key, secret_key, serial)
        check_response(response, serial, main_serial_state["main_serial"])
        for component in components:
            with SingleComponentUpdateContext(component.fault_state):
                component.update(response)

    return ConfigurableDevice(
        device_config,
        component_factory=ComponentFactoryByType(bat=create_bat, counter=create_counter, inverter=create_inverter),
        component_updater=MultiComponentUpdater(update_components)
    )


device_descriptor = DeviceDescriptor(configuration_factory=EcoflowStream)

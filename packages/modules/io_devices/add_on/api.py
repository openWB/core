#!/usr/bin/env python3
import logging
from typing import Dict, Optional, Any
from paho.mqtt.client import Client, ConnectFlags
from paho.mqtt.properties import Properties
from paho.mqtt.reasoncodes import ReasonCode

from helpermodules.pub import Pub, pub_single
from helpermodules.broker import BrokerClient
from helpermodules.utils.topic_parser import decode_payload
from modules.common.abstract_device import DeviceDescriptor
from modules.common.component_state import IoState
from modules.common.configurable_io import ConfigurableIo
from modules.io_devices.add_on.config import AddOn

log = logging.getLogger(__name__)


def create_io(config: AddOn):
    def read() -> IoState:
        if config.configuration.host is None:
            raise ValueError("No host configured")
        return IoStateManager().get(config.configuration.host)

    def write(analog_output: Optional[Dict[str, float]], digital_output: Optional[Dict[str, bool]]) -> None:
        if config.configuration.host is None:
            raise ValueError("No host configured")
        if not digital_output:
            return
        # Im Topic steht der komplette Sollzustand. Die geänderten Ausgänge werden in den gelesenen Zustand eingefügt.
        digital_output = {**(io.io_state.digital_output or {}), **digital_output}
        if config.configuration.host != "localhost":
            pub_single("openWB/set/internal_io/states/set/digital_output", digital_output,
                       hostname=config.configuration.host)
        Pub().pub("openWB/set/internal_io/states/set/digital_output", digital_output)

    io = ConfigurableIo(config=config, component_reader=read, component_writer=write)
    return io


device_descriptor = DeviceDescriptor(configuration_factory=AddOn)


class IoStateManager:
    def __init__(self) -> None:
        self.io_state = IoState()

    def get(self, host: str) -> IoState:
        BrokerClient("processBrokerBranch", self.on_connect, self.on_message, host,
                     1886 if host == "localhost" else 1883).start_finite_loop()
        return self.io_state

    def on_connect(self,
                   client: Client,
                   userdata: Any,
                   flags: ConnectFlags,
                   reason_code: ReasonCode,
                   properties: Optional[Properties]) -> None:
        """ connect to broker and subscribe to set topics
        """
        client.subscribe('openWB/internal_io/states/#', 2)

    def on_message(self, client, userdata, msg):
        setattr(self.io_state, msg.topic.split("/")[-1], decode_payload(msg.payload))

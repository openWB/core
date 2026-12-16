from unittest.mock import Mock

import pytest

from control.io_device import IoOutputRequests
from modules.common.configurable_consumer import ConfigurableConsumer
from modules.consumers.generic.io_output.config import IoOutput


@pytest.mark.parametrize("function", ["switch_on", "switch_off"])
def test_switch_passes_io_output_requests_to_modules_setting_io_outputs(function):
    module_function = Mock()
    consumer = ConfigurableConsumer(consumer_config=IoOutput(id=1), sets_io_outputs=True,
                                    **{function: module_function})
    requests = IoOutputRequests()

    getattr(consumer, function)(requests)

    module_function.assert_called_once_with(requests)


@pytest.mark.parametrize("function", ["switch_on", "switch_off"])
def test_switch_does_not_pass_io_output_requests_to_other_modules(function):
    module_function = Mock()
    consumer = ConfigurableConsumer(consumer_config=IoOutput(id=1), **{function: module_function})

    getattr(consumer, function)(IoOutputRequests())
    getattr(consumer, function)()

    assert module_function.call_args_list == [(), ()]

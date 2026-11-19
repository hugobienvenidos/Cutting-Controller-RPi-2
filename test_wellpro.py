"""Check FC02 and FC15 routing and CIP behavior with a simulated serial client."""
import threading
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

from config_loader import load_config
from modbus_manager import ModbusManager
from state import StateStore
from wellpro_manager import WellproManager


class WellproTests(unittest.TestCase):
    def setUp(self):
        cfg = load_config("config.yaml")
        self.state = StateStore([])
        stop = threading.Event()
        with patch("modbus_manager.ModbusSerialClient"):
            self.bus = ModbusManager(cfg["machine"], {}, self.state, stop)
        self.client = self.bus.client
        self.client.connected = True
        self.inputs = [False] * 8
        self.client.read_discrete_inputs.return_value = SimpleNamespace(
            bits=self.inputs, isError=lambda: False)
        self.client.write_coils.return_value = SimpleNamespace(
            address=0, count=8, isError=lambda: False)
        self.io = WellproManager(cfg["gpio"], self.state, stop, self.bus.request_wellpro)
        self.bus.wellpro = self.io
        self.clock = Mock()
        clock_patch = patch("wellpro_manager.time", self.clock)
        clock_patch.start()
        self.addCleanup(clock_patch.stop)

    def service(self, at):
        self.clock.monotonic.return_value = at
        self.bus._service_wellpro()
        return self.state.snapshot()["rpi"]

    def test_cip_and_debounced_buttons_on_slave_one(self):
        self.service(0)
        self.client.write_coils.assert_called_once_with(device_id=1, address=0, values=[False] * 8)
        self.client.read_discrete_inputs.assert_called_once_with(device_id=1, address=0, count=8)
        self.service(0.125)
        self.client.write_coils.assert_called_with(
            device_id=1, address=0, values=[True] * 4 + [False] * 4)
        self.inputs[2] = True
        self.service(0.25)
        self.assertEqual(self.service(0.375)["people_gpio"], {"left": 0, "right": 1})
        self.assertEqual(self.service(0.5)["people_gpio"]["right"], 1)
        self.io.enqueue_cip("water_intake", {"enable": False})
        rpi = self.service(0.625)
        self.assertFalse(rpi["cip"]["water_intake"]["output"])
        self.client.write_coils.assert_called_with(
            device_id=1, address=0, values=[True] * 3 + [False] * 5)
        self.service(2.125)
        self.client.write_coils.assert_called_with(device_id=1, address=0, values=[False] * 8)
        self.client.write_coils.reset_mock()
        self.bus.stop_event.set()
        self.bus.run()
        self.client.write_coils.assert_called_once_with(device_id=1, address=0, values=[False] * 8)
        self.client.close.assert_called_once()

    def test_timeout_invalidates_state_and_recovery_starts_off(self):
        self.service(0)
        self.service(0.125)
        self.client.read_discrete_inputs.side_effect = TimeoutError("timeout")
        rpi = self.service(0.25)
        self.assertIn("timeout", rpi["gpio_error"])
        self.assertEqual(rpi["cip"], {})
        self.assertEqual(rpi["people_gpio"], {"left": None, "right": None})
        self.client.write_coils.assert_called_with(device_id=1, address=0, values=[False] * 8)
        self.client.read_discrete_inputs.side_effect = None
        self.client.write_coils.reset_mock()
        self.inputs[2] = True
        rpi = self.service(1.5)
        self.assertEqual(rpi["gpio_error"], "")
        self.assertFalse(rpi["cip"]["water_intake"]["output"])
        self.client.write_coils.assert_called_once_with(device_id=1, address=0, values=[False] * 8)
        self.assertEqual(self.service(1.625)["people_gpio"]["right"], 0)

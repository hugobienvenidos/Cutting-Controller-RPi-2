from __future__ import annotations

import time
from types import SimpleNamespace

from gpio_manager import GPIOManager


class WellproManager(GPIOManager):
    """Run CIP and sample DI on the same thread as the other RTU traffic."""

    def __init__(self, config, state, stop_event, request):
        super().__init__(config, state, stop_event)
        self.slave = config["slave"]
        self.request = request
        self.inputs = {
            name: SimpleNamespace(value=False)
            for name, item in self.input_cfg.items() if item.get("enabled", True)
        }
        self.online = False
        self.error = ""
        self.next_sample = 0.0

    def _write(self, channel, active):
        # Stage all due changes together, then write one FC15 frame.
        channel["output"] = active

    def _write_outputs(self):
        bits = [False] * 8
        for channel in self.channels.values():
            bits[channel["pin"]] = channel["output"] == channel["active_high"]
        response = self.request("write_coils", self.slave, address=0, values=bits)
        if response.address != 0 or response.count != len(bits):
            raise IOError("confirmation FC15 incorrecte")

    def all_off(self):
        for channel in self.channels.values():
            channel.update(output=False, phase="disabled", deadline=0.0)
        self._write_outputs()

    def _read_inputs(self):
        response = self.request("read_discrete_inputs", self.slave, address=0, count=8)
        if len(response.bits) < 8:
            raise IOError("réponse FC02 incomplète")
        for name, entry in self.inputs.items():
            item = self.input_cfg[name]
            entry.value = bool(response.bits[item["pin"]]) != item.get("active_low", False)

    def service(self):
        now = time.monotonic()
        if now < self.next_sample:
            return
        try:
            if not self.online:
                self.all_off()
                self._read_inputs()
                self.online = True
                self.error = ""
                print(f"[WELLPRO] WP8028ADAM ONLINE (Modbus {self.slave})", flush=True)
            else:
                before = [channel["output"] for channel in self.channels.values()]
                self._apply_commands(now)
                self._run_cycles(now)
                if before != [channel["output"] for channel in self.channels.values()]:
                    self._write_outputs()
                    delay = time.monotonic() - now
                    for channel, previous in zip(self.channels.values(), before):
                        if channel["output"] != previous and channel["deadline"]:
                            channel["deadline"] += delay
                self._read_inputs()
            self._publish_state(time.monotonic())
            self.next_sample = now + 0.05
        except Exception as error:
            was_online = self.online
            self.online = False
            self._button_samples.clear()
            self._button_stable.clear()
            message = f"WP8028ADAM (Modbus {self.slave}): {error}"
            if was_online:
                try:
                    self.all_off()
                except Exception as off_error:
                    message += f" / arrêt des sorties non confirmé: {off_error}"
            if message != self.error:
                print(f"[WELLPRO] {message}", flush=True)
            self.error = message
            self.state.set_gpio_error(message, clear_io=True)
            self.next_sample = time.monotonic() + 1

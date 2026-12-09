"""Concrete device implementations.

To add a new device type:
  1. Subclass Device.
  2. List the sensors it reads from in controlled_by (passed to super().__init__).
  3. Implement compute_state() — derive self.state from those sensors' values.
  4. Optionally override apply_state(), format_state(), ui_type().

IMPORTANT: read sensor.value, not sensor.read_value() — the former respects
manual overrides set by the UI debug controls. See Sensor docstring.
"""

from .device import Device


class PeopleCounter(Device):
    """Counts people in a room by watching paired gate sensors.

    State is the current head count (int ≥ 0). For each gate, a transition
    from (outer=False) to (outer=True, inner=False) is read as one entry;
    the reverse is one exit. Bidirectional sequences cancel out.
    """

    def __init__(self, name, gate_sensors):
        super().__init__(name, controlled_by=gate_sensors)
        self.state = 0

        for sensor in self.controlled_by:
            if sensor.type != "gate":
                raise TypeError("PeopleCounter can only be controlled by gate sensors")

        # Per-gate memory of the previous tick's outer-detector state.
        # Used to detect the (False → True) edge that means "someone crossed".
        self._was_at_g1 = {gate: False for gate in self.controlled_by}

    def compute_state(self):
        delta = 0
        for gate in self.controlled_by:
            at_g1, at_g2 = gate.value
            was_at_g1 = self._was_at_g1[gate]
            if not was_at_g1 and at_g1 and not at_g2:
                delta += 1
            elif was_at_g1 and not at_g1 and not at_g2:
                delta -= 1

            self._was_at_g1[gate] = at_g1

        new_count = self.state + delta
        return max(0, new_count)

    def ui_type(self):
        return {'type': 'int', 'range': (0, 31)}

    def format_state(self):
        return f"{self.state} people"

"""Device — abstract base for every kind of controllable device.

Subclasses live in device_types.py. Each subclass implements:
  - compute_state():   derive the new state from controlled_by sensors
  - apply_state():     (optional) push self.state to real hardware
  - ui_type():         (optional) which override widget DeviceWidget builds
  - format_state():    (optional) UI string

Manual override
---------------
Same pattern as Sensor. manual_override + override_state let the UI bypass
the computed state. When override is on, update() copies override_state into
self.state and skips compute_state().

apply_state() runs only when the state actually changes (compared to the
previous tick), so it's safe to map directly to hardware writes.
"""

from abc import ABC, abstractmethod


class Device(ABC):
    """Abstract base for all devices. Subclasses must implement compute_state()."""

    def __init__(self, name, controlled_by=None):
        """name:          shown as the label in the UI.
        controlled_by:    list of sensors this device reads from. None → empty.
        """
        self.name = name
        self.state = None
        self.manual_override = False
        self.override_state = None
        self.room = None
        self.controlled_by = controlled_by or []

    def update(self):
        """Refresh self.state, then call apply_state() if it changed."""
        previous = self.state
        if self.manual_override:
            self.state = self.override_state
        else:
            self.state = self.compute_state()

        if self.state != previous:
            self.apply_state()

    @abstractmethod
    def compute_state(self):
        """Return the new state given current sensor values."""
        pass

    def apply_state(self):
        """Push self.state to external hardware. Default: no-op."""
        pass

    def format_state(self):
        """Return a human-readable string of self.state for the UI label."""
        return str(self.state)

    def ui_type(self):
        """Tell DeviceWidget which override input widget to build.

        Same vocabulary as Sensor.ui_type. Default guesses from self.state's
        Python type; override in subclasses for custom ranges or enum options.
        """
        if isinstance(self.state, bool):
            return {'type': 'bool'}
        elif isinstance(self.state, int):
            return {'type': 'int', 'range': (0, 100)}
        elif isinstance(self.state, float):
            return {'type': 'float', 'range': (0.0, 100.0)}
        else:
            return {'type': 'unknown'}

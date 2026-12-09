"""Sensor — abstract base for every kind of sensor in the house.

Subclasses live in sensor_types.py. Each subclass implements:
  - read_value():    the actual reading (hardware or internal state)
  - format_value():  how to render the value as a UI string
  - ui_type():       which override widget SensorWidget should build

Manual override
---------------
Every sensor carries manual_override + override_value. When override is on,
update() copies override_value into self.value and skips read_value(). This
lets the UI debug controls fake a reading.

Consumers (e.g. PeopleCounter) should always read sensor.value, NOT call
sensor.read_value() directly — otherwise they bypass the override.
"""

from abc import ABC, abstractmethod


class Sensor(ABC):
    """Abstract base for all sensors. Subclasses must implement the three @abstractmethods."""

    def __init__(self, name, type_):
        """name:  shown as the label in the UI.
        type_: display KIND label (e.g. 'gate', 'light'). Purely cosmetic —
               independent of ui_type(), which controls the override widget.
        """
        self.name = name
        self.type = type_
        self.value = None
        self.room = None
        self.manual_override = False
        self.override_value = None

    @abstractmethod
    def read_value(self):
        """Return the actual sensor reading. Bypassed when manual_override is True."""
        pass

    def update(self):
        """Refresh self.value. Called once per GlobalController tick."""
        if self.manual_override:
            self.value = self.override_value
        else:
            self.value = self.read_value()

    @abstractmethod
    def format_value(self):
        """Return a human-readable string of self.value for the UI label."""
        return str(self.value)

    @abstractmethod
    def ui_type(self):
        """Tell SensorWidget which override input widget to build.

        Returns a dict whose 'type' key is one of a fixed vocabulary:
          {'type': 'bool'}                          → checkbox
          {'type': 'int',   'range': (lo, hi)}      → spinbox
          {'type': 'float', 'range': (lo, hi)}      → slider
          {'type': 'gate'}                          → two checkboxes (outer, inner)
          {'type': 'enum',  'options': [...]}       → dropdown

        Independent of self.type, which is the cosmetic display label.
        """
        return {'type': 'unknown'}

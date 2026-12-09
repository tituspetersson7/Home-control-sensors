"""Room — a rectangular area on a Floor with attached sensors and devices.

Occupancy (master doc S5.8)
---------------------------
  tokens          int, moved ONLY by Doorway.cross() when a radar sees a
                  crossing. The authority: a crossing is the one radar event
                  that can't be missed, and a token survives an occupant
                  going still (the radar doesn't).
  doorways        the Doorways touching this room, filled by
                  Floor.add_doorway().
  occupied        tokens > 0. What climate / logging should read.
  active          any radar in this room saw someone recently (with hold).
                  ADVISORY: loses a still occupant, can see through gypsum.
                  Never writes tokens.
  reset_tokens    what the nightly reset (GlobalController) sets tokens to --
                  0 for most rooms, e.g. 1-2 for a bedroom that's slept in.
"""


class Room:
    """A rectangular area on a floor.

    Geometry (x, y, w, h) is set at construction by the floor factory.
    Sensors and devices added via add_sensor / add_device get a back-reference
    to this room via sensor.room / device.room.
    """

    def __init__(self, name, x=0, y=0, w=0, h=0, reset_tokens=0):
        self.name = name
        self.x, self.y, self.w, self.h = x, y, w, h
        self.sensors = []
        self.devices = []
        self.tokens = 0
        self.doorways = []
        self.reset_tokens = reset_tokens

    def add_sensor(self, sensor):
        self.sensors.append(sensor)
        sensor.room = self

    def add_device(self, device):
        self.devices.append(device)
        device.room = self

    # ---- geometry ----
    @property
    def center(self):
        return (self.x + self.w / 2, self.y + self.h / 2)

    # ---- occupancy ----
    @property
    def occupant_count(self):
        return max(0, self.tokens)

    @property
    def occupied(self):
        """Trusted, count-based. Survives a motionless occupant."""
        return self.tokens > 0

    @property
    def active(self):
        """Any radar in this room has an IN track (with hold). Advisory."""
        return any(getattr(s, "active", False) for s in self.sensors)

    @property
    def has_radar(self):
        return any(getattr(s, "type", None) == "radar" for s in self.sensors)

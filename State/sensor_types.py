"""Concrete sensor implementations.

To add a new sensor type:
  1. Subclass Sensor.
  2. Pass a display label as type_ in __init__ (e.g. "light").
  3. Implement read_value(), format_value(), ui_type().

If ui_type() returns one of the existing widget shapes (bool/int/float/gate/
enum), SensorWidget needs no changes. For a genuinely new shape, add a branch
in Interface/sensors/sensor_widget.py — same pattern as DeviceWidget.
"""

from .sensor import Sensor
import math
import time



class LightSensor(Sensor):
    """Ambient illuminance in lux, fed by the ESP32-C3-Zero + VEML7700 node.

    Topic: homecontrol/<floor>/<room>/light
    Payload: {'lux': float, 'rssi': int, 'ts': int}
    """

    def __init__(self, name, topic):
        super().__init__(name, "light")
        self.topic = topic
        self._lux = 0.0
        self.rssi = None
        self.value = self._lux
        self.override_value = 0.0

    def ingest(self, payload):
        lux = payload.get('lux')
        if lux is not None:
            self._lux = float(lux)
        self.rssi = payload.get('rssi', self.rssi)

    def read_value(self):
        return self._lux

    def format_value(self):
        return f'{self.value:.0f} lx'

    def ui_type(self):
        return {'type': 'float', 'range': (0.0, 5000.0)}


class TemperatureSensor(Sensor):
    """Air temperature in °C, fed by the SHT30 node.

    Shares the 'th' topic with HumiditySensor — both register the same topic
    and each picks its own key out of the payload.
    """

    def __init__(self, name, topic):
        super().__init__(name, "temperature")
        self.topic = topic
        self._t_c = 20.0
        self.value = self._t_c
        self.override_value = 20.0

    def ingest(self, payload):
        t = payload.get('t_c')
        if t is not None:
            self._t_c = float(t)

    def read_value(self):
        return self._t_c

    def format_value(self):
        return f'{self.value:.1f} °C'

    def ui_type(self):
        return {'type': 'float', 'range': (-10.0, 50.0)}


class HumiditySensor(Sensor):
    """Relative humidity in %, fed by the SHT30 node (same 'th' topic)."""

    def __init__(self, name, topic):
        super().__init__(name, "humidity")
        self.topic = topic
        self._rh = 50.0
        self.value = self._rh
        self.override_value = 50.0

    def ingest(self, payload):
        h = payload.get('rh')
        if h is not None:
            self._rh = float(h)

    def read_value(self):
        return self._rh

    def format_value(self):
        return f'{self.value:.0f} %RH'

    def ui_type(self):
        return {'type': 'float', 'range': (0.0, 100.0)}


class AirQualitySensor(Sensor):
    """Indoor air quality index (1-5, UBA scale), fed by the ENS160 node.

    Payload: {'aqi': int, 'tvoc': int, 'eco2': int, 'st': str, 'ts': int}
    Ventilation logic consumes AQI only; TVOC/eCO2 kept for display.
    """

    def __init__(self, name, topic):
        super().__init__(name, "air quality")
        self.topic = topic
        self._aqi = 1
        self._tvoc = 0
        self._eco2 = 400
        self._status = 'warmup'
        self.value = self._aqi
        self.override_value = 1

    def ingest(self, payload):
        aqi = payload.get('aqi')
        if aqi is not None:
            self._aqi = int(aqi)
        self._tvoc = int(payload.get('tvoc', self._tvoc))
        self._eco2 = int(payload.get('eco2', self._eco2))
        self._status = payload.get('st', self._status)

    def read_value(self):
        return self._aqi

    def format_value(self):
        if self._status not in ('ok', 'Normal operation'):
            return f'AQI {self.value} ({self._status})'
        return (f'AQI {self.value} · TVOC {self._tvoc} ppb '
                f'· eCO2 {self._eco2} ppm')

    def ui_type(self):
        return {'type': 'int', 'range': (1, 5)}

class RadarSensor(Sensor):
    """One physical LD2450, consumed host-side.

    Owns the filtered, associated target list in FLOOR-PLAN (scene) coordinates
    -- the same frame as the room rectangles and walls, where 1 unit = 1 px =
    1 cm -- and decides, per track, whether that track is IN this room.
    Fed by MQTT through ingest().

    Regions (all scene cm, R = `polygon`, the room)
    -----------------------------------------------
      room    inside R
      buffer  outside R but within `buffer_cm` of its walls. Absorbs coordinate
              jitter along a wall, and a track "teleported" through a wall by a
              reflection (e.g. a metal whiteboard mirroring you into the
              neighbour room). Can be much wider than birth_cm.
      apron   outside R, directly beyond one of the watched Doorways (a whole
              shared wall), up to `apron_cm` deep: the strip of the neighbour
              room the radar uses to see that you went there.
      anything else is rejected in ingest().

    Track states -- "in the room" means state == IN
    -----------------------------------------------
    Every track has a COMMITTED place: IN (this room), OUT via doorway d (in
    the neighbour room behind d), or GHOST (not counted anywhere).

      born > birth_cm from any wall that
        isn't a watched doorway            -> IN
      born within reacquire_cm of where an
        IN track vanished < reacquire_s ago -> IN    (same person, track broken
                                                      by a dropout or a jump)
      born in a doorway's apron            -> OUT via that doorway
      born anywhere else that's accepted:
        < birth_cm from an unwatched wall,
        or out in the buffer               -> GHOST  (e.g. the neighbour, seen
                                                      through the wall)

    Crossings are decided by WHERE A TRACK ENDS UP, not by the exact path:
    the LD2450 is too imprecise to trust a line crossing (it cuts corners,
    jumps through the bit of wall beside a door). When an IN/OUT track shows
    up in a different place (this room, or another doorway's apron), that
    place becomes PENDING. It's committed when
      - the track has been seen there in confirm_frames consecutive radar
        frames (default 3 = 0.6 s at 5 Hz), or
      - the track is lost while pending (walked out of view into that room).
    Returning to the committed place cancels the pending one, so a frame or
    two through the wrong room on the way never counts. Committing moves
    tokens through the doorways involved:
      IN    -> OUT d      d.cross(into=d's other room)
      OUT d -> IN         d.cross(into=this room)
      OUT d -> OUT e      d.cross(into=this room), then e.cross(into=e's
                          other room) -- passed through this room in between
    Which wall: you leave through the wall you were next to. When a track
    is committed to OUT d, the code checks where it was last seen inside this
    room. If that spot was more than side_margin_cm closer to another watched
    doorway e than to d, AND the track never got deeper than redirect_depth_cm
    into d's strip, the crossing is credited to e instead -- the radar
    measures you well while you're in its room, and badly once you're behind
    a wall (a grazing view through gypsum and furniture pulls the estimate
    into a neighbouring strip, but only shallowly; a real entry through d
    goes deep into d's strip, which is in clear view). While the track stays
    behind e, positions in
    d's strip count as the same place, so the bad estimate can't move it on.

    Walls the radar can't see behind. A person going through a wall whose
    far side is out of view (behind gypsum, at a grazing angle) just vanishes
    at it; coming out, they appear at it. So:
      - an IN track that vanishes within door_zone_cm of watched doorway d is
        held for reacquire_s; if nobody reappears within reacquire_cm in that
        time, it is committed as gone through d. A reappearance (a dropout)
        cancels it.
      - a track born within door_zone_cm of watched doorway d, while the room
        behind d is occupied (tokens > 0), has come out through d.
    For someone standing still by a wall the two cancel: dropping out counts
    them in, reappearing counts them back out. A track born in a strip right
    after an IN track vanished nearby is that person continuing, so the
    "which wall" correction above still applies to it.

    GHOST -> IN when it gets > birth_cm from any unwatched wall; GHOST -> OUT d
    when it reaches d's apron. Neither moves a token.

      Positions in the wall buffer never start or change a pending place: an
      IN track anywhere in the buffer stays IN (walking along the wall, or
      being mirrored through it, can't drop you), a GHOST stays GHOST. Only a
      track further out than buffer_cm (and not in an apron) is lost.

    Doorways
    --------
      A radar counts only the Doorways it's told to: radar.watch(doorway),
      each a door of the radar's own room. A radar that watches nothing is a
      presence sensor (`active`) and never touches tokens. The Doorway moves
      the tokens. A watched doorway must be inside the radar's fan, apron
      included, and seen head-on -- in practice from a junction room (S1.2).

    Parameters
    ----------
      origin, angle_deg  radar position (scene cm) and facing; angle_deg = 0 ->
                         boresight along scene +y (DOWN the screen), 90 ->
                         scene -x, 180 -> scene -y, 270 -> scene +x.
      polygon            R, the room boundary, closed, scene coords.
      exclusions         polygons where targets are dropped (door swing, fan).
      buffer_cm          how far OUTSIDE the walls an IN track is still kept
                         (default 20; wider where a reflector mirrors people
                         through a wall).
      birth_cm           how far INSIDE the walls a new track must first appear
                         to count as IN (default 20).
      confirm_frames     consecutive radar frames in a new place before a
                         crossing is committed (default 3).
      side_margin_cm     how much closer the last in-room position must be to
                         another watched doorway to credit that one instead
                         (default 15).
      redirect_depth_cm  ...and only if the track never got deeper than this
                         past the wall it seemed to cross (default 40).
      door_zone_cm       "at a watched wall" for the vanish / appear rules
                         below (default 30).
      reacquire_s, reacquire_cm
                         a new track born within reacquire_cm of an IN track
                         that vanished less than reacquire_s ago inherits IN
                         (defaults 3 s, 120 cm). Covers a track broken by a
                         reflection jump bigger than _MAX_JUMP, or a dropout.
      hold_s             `active` stays True this long after the last IN track
                         (LD2450 drops a still person after ~1 s).
      stale_s            no MQTT frame for this long -> treat as no targets.

    Threading: ingest() runs on paho's thread and publishes ONLY by atomic
    reference rebinds (_targets, _raw, _last_rx). The state machine and token
    moves run on the Qt tick in update(); frames are counted by the frame
    number ingest() stamps on each target, so ticking faster than the 5 Hz
    stream is harmless.
    """

    IN, OUT, GHOST = "in", "out", "ghost"

    _MM_TO_UNIT = 0.1     # radar reports mm; scene is 1 unit = 1 px = 1 cm = 10 mm
    _MAX_JUMP   = 80.0    # cm; NN association breaks beyond this jump per frame
    FOV_DEG     = 60.0    # LD2450 azimuth half-angle (datasheet)
    RANGE_MM    = 6000.0  # LD2450 max range (datasheet)

    def __init__(self, name, topic, origin, angle_deg, polygon,
                 exclusions=(), buffer_cm=20.0, birth_cm=20.0, apron_cm=80.0,
                 confirm_frames=3, side_margin_cm=15.0, redirect_depth_cm=40.0,
                 door_zone_cm=30.0,
                 reacquire_s=3.0, reacquire_cm=120.0,
                 hold_s=5.0, stale_s=1.5):
        super().__init__(name, "radar")
        self.topic        = topic
        self.ox, self.oy  = origin                 # scene coords (cm)
        self.angle_deg    = angle_deg
        self.polygon      = list(polygon)
        self.exclusions   = [list(e) for e in exclusions]
        self.buffer_cm    = buffer_cm
        self.birth_cm     = birth_cm
        self.reacquire_s  = reacquire_s
        self.reacquire_cm = reacquire_cm
        self.apron_cm     = apron_cm
        self.confirm_frames = confirm_frames
        self.side_margin_cm = side_margin_cm
        self.redirect_depth_cm = redirect_depth_cm
        self.door_zone_cm = door_zone_cm
        self.hold_s       = hold_s
        self.stale_s      = stale_s
        # precompute the rotation once; never call sin/cos per target
        r = math.radians(angle_deg)
        self._c, self._s = math.cos(r), math.sin(r)
        self._watched = []        # Doorways this radar counts -- see watch()

        # written by ingest() (paho thread) -- atomic rebinds only
        self._targets  = []       # filtered + associated + classified
        self._raw      = []       # every reported point in scene coords, pre-rejection
        self._last_rx  = None     # monotonic time of last frame
        self._next_id  = 0
        self._rx_count = 0

        # Qt-tick side
        self.value          = []
        self.override_value = []  # override = "mute": pretend the room is empty
        self.raw            = []
        self.states         = {}  # track id -> committed (state, doorway or None)
        self._pending       = {}  # track id -> [(state, doorway), frames, last frame no., max depth]
        self._home          = {}  # track id -> (x, y) last seen inside this room
        self._alias         = {}  # track id -> doorway whose strip counts as its OUT place
        self._pos           = {}  # track id -> (x, y) last tick
        self._lost          = []  # [(x, y, time, doorway or None)] where IN tracks vanished
        self.active         = False   # any IN track recently (with hold)
        self.entered = self.exited = 0
        self.rate_hz        = 0.0
        self._last_present  = None
        self._rate_t0       = time.monotonic()
        self._rate_n0       = 0

    # ---- doors ----
    def watch(self, doorway):
        """Make this radar the one that counts `doorway`. Call after the radar
        is added to its room; the door must belong to that room."""
        if self.room is None:
            raise ValueError(f"{self.name}: add the radar to its room before watch()")
        if self.room not in (doorway.room_a, doorway.room_b):
            raise ValueError(f"{self.name}: {doorway.name} is not a door of {self.room.name}")
        if doorway.observer is not None and doorway.observer is not self:
            raise ValueError(f"{doorway.name} is already counted by {doorway.observer.name}")
        doorway.observer = self
        if doorway not in self._watched:
            self._watched.append(doorway)

    @property
    def doors(self):
        """The Doorways this radar counts (see watch())."""
        return list(self._watched)

    # ---- MQTT side: runs on the paho BACKGROUND thread ----
    def ingest(self, payload):
        """{"targets": [{"x","y","speed",...}], "ts"} with x, y in RADAR mm ->
        transform, classify into room / apron / buffer (or reject), associate."""
        out, raw = [], []
        doors = self.doors                                  # one snapshot per frame
        frame_no = self._rx_count + 1
        for t in payload.get("targets") or []:
            lx, ly = t["x"], t["y"]
            sx, sy = self._to_scene(lx, ly)
            raw.append((sx, sy))
            if any(self._point_in(e, sx, sy) for e in self.exclusions):
                continue
            dc = [d.coords(sx, sy, self.room) for d in doors]
            edge = self._edge_dist(self.polygon, sx, sy)
            # distance to the nearest wall that is NOT a watched doorway: being
            # close to a watched passage wall is normal, not "seen through a wall"
            wall = edge
            if doors and min(self._seg_dist(sx, sy, d.p1, d.p2) for d in doors) <= edge + 1.0:
                wall = float("inf")
            door = None
            if self._point_in(self.polygon, sx, sy):
                region = "room"
            else:
                for k, (s, u) in enumerate(dc):
                    if 0.0 < s <= self.apron_cm and 0.0 <= u <= 1.0:
                        region, door = "apron", k
                        break
                else:
                    if edge <= self.buffer_cm:
                        region = "buffer"
                    else:
                        continue                            # rejected
            out.append({"x": sx, "y": sy, "lx": lx, "ly": ly,
                        "speed": t.get("speed", 0), "region": region,
                        "door": door, "edge": edge, "wall": wall, "doors": doors,
                        "frame": frame_no})
        self._raw     = raw                                 # ATOMIC ref swaps
        self._targets = self._associate(out)
        self._rx_count += 1
        self._last_rx = time.monotonic()

    # ---- Qt side: runs on the GlobalController tick ----
    def _is_stale(self, now):
        return self._last_rx is None or (now - self._last_rx) > self.stale_s

    def read_value(self):
        if self._is_stale(time.monotonic()):
            return []
        return list(self._targets)

    def update(self):
        super().update()                                   # sets self.value
        now = time.monotonic()
        live = not (self.manual_override or self._is_stale(now))
        self.raw = self._raw if live else []
        self._step_states(now, live)

        if any(st == self.IN for st, _ in self.states.values()):
            self._last_present = now
        self.active = (self._last_present is not None
                       and (now - self._last_present) < self.hold_s)

        dt = now - self._rate_t0
        if dt >= 1.0:
            n = self._rx_count
            self.rate_hz = (n - self._rate_n0) / dt
            self._rate_t0, self._rate_n0 = now, n

    def _step_states(self, now, live=True):
        """The state machine in the class docstring. One pass per tick."""
        seen = {t["id"] for t in self.value or []}

        # Tracks that vanished. Commit a pending place ("ended up there"),
        # and remember where IN tracks vanished: for reacquiring them, and --
        # if it was right at a watched wall -- as a crossing that's committed
        # if nobody reappears nearby within reacquire_s. None of this when
        # the whole list vanished because the node went silent / is muted.
        for tid, committed in self.states.items():
            if tid in seen:
                continue
            final = committed
            pend = self._pending.get(tid)
            if pend and live:
                final = self._commit(committed, pend[0], tid, pend[3])
            if final[0] == self.IN and tid in self._pos:
                x, y = self._pos[tid]
                door = self._door_at(x, y) if live else None
                self._lost.append((x, y, now, door))
        keep = []
        for x, y, t0, door in self._lost:
            if now - t0 < self.reacquire_s:
                keep.append((x, y, t0, door))
            elif door is not None:                          # vanished at a wall for good
                print(f"[radar] {self.name}: vanished at {door.name} -> "
                      f"counted as gone through it")
                door.cross(into=door.other(self.room))
                self.exited += 1
        self._lost = keep
        self._home = {k: v for k, v in self._home.items() if k in seen}
        self._alias = {k: v for k, v in self._alias.items() if k in seen}

        new, pending = {}, {}
        for t in self.value or []:
            tid, region = t["id"], t["region"]
            committed = self.states.get(tid)
            if region == "apron":
                place = (self.OUT, t["doors"][t["door"]])
            elif region == "room":
                place = (self.IN, None)
            else:
                place = None                                # buffer: no new evidence
            if region == "room":
                self._home[tid] = (t["x"], t["y"])

            if committed is None:                           # birth
                back = self._reacquire(t["x"], t["y"])
                if back is not None:
                    committed = (self.IN, None)             # same person, track was broken
                    if region != "room":
                        self._home[tid] = back              # ...last seen in here at `back`
                elif region == "room" and t["wall"] > self.birth_cm:
                    committed = (self.IN, None)
                    door = self._door_at(t["x"], t["y"])
                    if door is not None and door.other(self.room).tokens > 0:
                        print(f"[radar] {self.name}: appeared at {door.name} -> "
                              f"counted as come out through it")
                        door.cross(into=self.room)          # came out of an occupied room
                        self.entered += 1
                elif region == "apron":
                    committed = place
                else:
                    committed = (self.GHOST, None)

            if (committed[0] == self.OUT and place is not None and place[0] == self.OUT
                    and place[1] is self._alias.get(tid)):
                place = committed                           # the strip it was misread into

            if committed[0] == self.GHOST:
                if region == "room" and t["wall"] > self.birth_cm:
                    committed = (self.IN, None)
                elif region == "apron":
                    committed = place
            elif place is not None and place != committed:
                depth = (place[1].coords(t["x"], t["y"], self.room)[0]
                         if place[0] == self.OUT else 0.0)
                pend = self._pending.get(tid)
                if pend and pend[0] == place:
                    if t["frame"] != pend[2]:
                        pend = [place, pend[1] + 1, t["frame"], max(pend[3], depth)]
                else:
                    pend = [place, 1, t["frame"], depth]
                if pend[1] >= self.confirm_frames:
                    committed = self._commit(committed, place, tid, pend[3])
                else:
                    pending[tid] = pend
            elif place is None and tid in self._pending:
                pending[tid] = self._pending[tid]           # in the buffer: hold, don't count
            new[tid] = committed
        self.states, self._pending = new, pending
        self._pos = {t["id"]: (t["x"], t["y"]) for t in self.value or []}

    def _door_at(self, x, y):
        """The watched doorway within door_zone_cm of (x, y), nearest first."""
        best, best_d = None, self.door_zone_cm
        for d in self.doors:
            dd = self._seg_dist(x, y, d.p1, d.p2)
            if dd <= best_d:
                best, best_d = d, dd
        return best

    def _commit(self, old, new, tid, depth=0.0):
        """Move tokens for a committed change of place (see class docstring).
        Returns the place actually committed (the doorway may be corrected)."""
        (s0, d0), (s1, d1) = old, new
        self._alias.pop(tid, None)
        home = self._home.get(tid)
        if (s1 == self.OUT and home is not None and len(self.doors) > 1
                and depth <= self.redirect_depth_cm):
            dist = {d: self._seg_dist(home[0], home[1], d.p1, d.p2) for d in self.doors}
            near = min(dist, key=dist.get)
            if near is not d1 and dist[d1] - dist[near] > self.side_margin_cm:
                print(f"[radar] {self.name}: ended up behind {d1.name}, but was last "
                      f"seen next to {near.name} -> crediting {near.name}")
                self._alias[tid] = d1
                d1 = near
                new = (s1, d1)
        if s0 == self.OUT and (s1 == self.IN or d1 is not d0):
            d0.cross(into=self.room)                        # came back into this room
            self.entered += 1
        if s1 == self.OUT and (s0 == self.IN or d1 is not d0):
            d1.cross(into=d1.other(self.room))              # went on into the neighbour
            self.exited += 1
        return new

    def _reacquire(self, x, y):
        """Consume the nearest recent IN-track loss within reacquire_cm.
        Returns where that track was lost, or None. Consuming it also cancels
        a pending 'vanished at a wall' crossing."""
        best, best_d = None, self.reacquire_cm
        for i, (lx, ly, _, _) in enumerate(self._lost):
            d = math.hypot(x - lx, y - ly)
            if d <= best_d:
                best, best_d = i, d
        if best is None:
            return None
        lx, ly, _, _ = self._lost.pop(best)
        return (lx, ly)

    def state_of(self, track_id):
        st = self.states.get(track_id)
        return st[0] if st else None

    @property
    def presence(self):
        """Instantaneous: any track IN this room this tick. No hold."""
        return any(st == self.IN for st, _ in self.states.values())

    @property
    def stale(self):
        return self._is_stale(time.monotonic())

    def format_value(self):
        if self.manual_override:
            return "muted (override)"
        if self.stale:
            return "no data" if self._last_rx is None else "STALE (node silent)"
        n_in = sum(1 for st, _ in self.states.values() if st == self.IN)
        s = "%d tracked, %d in room · %s · %.1f Hz" % (
            len(self.value), n_in, "active" if self.active else "clear", self.rate_hz)
        if self.doors:
            s += " · door in %d / out %d" % (self.entered, self.exited)
        return s

    def ui_type(self):
        return {'type': 'radar'}      # drawn on the map; override = mute, no input widget

    # ---- geometry ----
    def _to_scene(self, x_mm, y_mm):
        x = x_mm * self._MM_TO_UNIT
        y = y_mm * self._MM_TO_UNIT
        # LD2450 +x = the radar's OWN right (measured on the bench, 2026-10-25).
        # On a y-down map, facing (-s, c), your right is (-c, -s) -- hence the
        # minus on both x terms.
        return (self.ox - x * self._c - y * self._s,
                self.oy - x * self._s + y * self._c)

    def fan_points(self, steps=24):
        """Scene-coord outline of the +-FOV_DEG / RANGE_MM coverage wedge,
        built with the SAME transform as the targets, for the map overlay."""
        pts = [(self.ox, self.oy)]
        for i in range(steps + 1):
            th = math.radians(-self.FOV_DEG + 2 * self.FOV_DEG * i / steps)
            pts.append(self._to_scene(self.RANGE_MM * math.sin(th),
                                      self.RANGE_MM * math.cos(th)))
        return pts

    @staticmethod
    def _point_in(poly, x, y):
        """Ray-cast point-in-polygon. poly: list of (x, y), implicitly closed.
        The (yi > y) != (yj > y) guard also skips horizontal edges, so no
        divide-by-zero."""
        inside = False
        n = len(poly)
        j = n - 1
        for i in range(n):
            xi, yi = poly[i]
            xj, yj = poly[j]
            if ((yi > y) != (yj > y)) and \
               (x < (xj - xi) * (y - yi) / (yj - yi) + xi):
                inside = not inside
            j = i
        return inside

    @staticmethod
    def _seg_dist(x, y, a, b):
        """Distance from (x, y) to segment a-b."""
        ex, ey = b[0] - a[0], b[1] - a[1]
        ll = ex * ex + ey * ey
        t = 0.0 if ll == 0 else max(0.0, min(1.0, ((x - a[0]) * ex + (y - a[1]) * ey) / ll))
        return math.hypot(x - a[0] - t * ex, y - a[1] - t * ey)

    @staticmethod
    def _edge_dist(poly, x, y):
        """Shortest distance from (x, y) to the polygon's boundary: min over
        edges of the point-to-segment distance, |q - (a + t(b-a))| with
        t = clamp((q-a).(b-a) / |b-a|^2, 0, 1)."""
        best = float("inf")
        n = len(poly)
        for i in range(n):
            ax, ay = poly[i - 1]
            bx, by = poly[i]
            ex, ey = bx - ax, by - ay
            ll = ex * ex + ey * ey
            t = 0.0 if ll == 0 else max(0.0, min(1.0, ((x - ax) * ex + (y - ay) * ey) / ll))
            best = min(best, math.hypot(x - ax - t * ex, y - ay - t * ey))
        return best

    def _associate(self, pts):
        """Greedy nearest-neighbour association against the previous frame.
        Keeps a target's id if a prior target lies within _MAX_JUMP; otherwise
        mints a new id, so identity survives frame to frame."""
        prev = self._targets
        used = set()
        result = []
        for p in pts:
            best_id, best_d2 = None, self._MAX_JUMP ** 2
            for q in prev:
                if q["id"] in used:
                    continue
                d2 = (p["x"] - q["x"]) ** 2 + (p["y"] - q["y"]) ** 2
                if d2 < best_d2:
                    best_id, best_d2 = q["id"], d2
            if best_id is None:
                best_id = self._next_id
                self._next_id += 1
            used.add(best_id)
            r = dict(p)
            r["id"] = best_id
            result.append(r)
        return result

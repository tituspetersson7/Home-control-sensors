"""Doorway — a passage between two rooms, and the only thing that moves tokens.

A doorway is the passage between two rooms: normally the WHOLE wall segment
the two rooms share (scene cm), not just the door opening. The radar is too
imprecise to tell the door from the wall beside it; what it can tell is
which room a person ended up in, and the shared wall is what separates them.
It belongs to the floor (Floor.add_doorway), which also lists it on both
rooms. Radars don't own doorways: a doorway is counted by at most ONE radar,
its `observer`, set with radar.watch(doorway). That radar calls cross() when
it sees a track go through; the doorway notes the crossing and moves one
token from one room to the other. One observer per door means a crossing can
never be counted twice.

Junction model (master doc S1.2): the radar sits in the junction room
(Passage, Hall, ...) and watches the doors to the rooms around it, seeing
each one head-on. Terminal rooms need no radar to be counted; if they have
one, it's for presence (`active`) and watches nothing.

Tokens are clamped at 0 on write (master doc S5.8 lets them go negative).
A missed entry followed by its exit would otherwise leave -1, and the next
real entry would read as 0 = empty. Only a missed EXIT can persist, and the
nightly reset covers that.

Geometry, for a point q and one of the two rooms:
    s(q) = (q - p1) . n_out      distance OUT of that room past the door line
    u(q) = (q - p1) . d / L^2    position along the door, 0 at p1, 1 at p2
where d = p2 - p1, L = |d|, and n_out is the unit normal pointing away from
that room (towards the other one).
"""

import math
import time


class Doorway:

    def __init__(self, name, p1, p2, room_a, room_b):
        self.name = name
        self.p1 = (float(p1[0]), float(p1[1]))
        self.p2 = (float(p2[0]), float(p2[1]))
        dx, dy = self.p2[0] - self.p1[0], self.p2[1] - self.p1[1]
        self.L = math.hypot(dx, dy)
        if self.L == 0:
            raise ValueError(f"{name}: zero-length doorway")
        self.d = (dx, dy)
        self.room_a, self.room_b = room_a, room_b
        # unit normal; flip it so it points from room_a towards room_b
        nx, ny = dy / self.L, -dx / self.L
        cx, cy = room_a.center
        if (cx - self.p1[0]) * nx + (cy - self.p1[1]) * ny > 0:
            nx, ny = -nx, -ny
        self._n_a_to_b = (nx, ny)

        self.observer = None                                # the one radar counting this door
        self.crossings = {room_a.name: 0, room_b.name: 0}   # entries INTO each room
        self.last_event = None                              # (room entered, monotonic time)

    def other(self, room):
        return self.room_b if room is self.room_a else self.room_a

    def n_out(self, room):
        """Unit normal pointing out of `room`, through the door."""
        nx, ny = self._n_a_to_b
        return (nx, ny) if room is self.room_a else (-nx, -ny)

    def coords(self, x, y, room):
        """(s, u) of point (x, y) relative to `room` -- see module docstring."""
        nx, ny = self.n_out(room)
        qx, qy = x - self.p1[0], y - self.p1[1]
        return (qx * nx + qy * ny,
                (qx * self.d[0] + qy * self.d[1]) / (self.L ** 2))

    def apron(self, room, depth):
        """Corners of the strip `depth` cm deep beyond the door, on the side
        away from `room` -- where a radar in `room` must see you to see you
        come through."""
        nx, ny = self.n_out(room)
        (x1, y1), (x2, y2) = self.p1, self.p2
        return [(x1, y1), (x2, y2),
                (x2 + depth * nx, y2 + depth * ny), (x1 + depth * nx, y1 + depth * ny)]

    def cross(self, into):
        """A crossing into room `into`: move one token across."""
        frm = self.other(into)
        into.tokens += 1
        frm.tokens = max(0, frm.tokens - 1)
        self.crossings[into.name] += 1
        self.last_event = (into, time.monotonic())
        print(f"[door] {self.name}: {frm.name} -> {into.name}  "
              f"({into.name}={into.tokens}, {frm.name}={frm.tokens})")

    def format_state(self):
        a, b = self.room_a.name, self.room_b.name
        return f"into {a}: {self.crossings[a]} · into {b}: {self.crossings[b]}"

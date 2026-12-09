"""RadarOverlay — draws radar coverage, live targets and doorways on the floor map.

Built once per floor (RoomView.set_floor, after floor.draw) and refreshed on
every GlobalController tick. Nothing is created or deleted per tick:

  static, built once   per radar: the +-60 deg / 6 m fan (same transform as the
                       targets, so a wrong angle_deg is obvious), the room
                       polygon (dashed), the wall buffer band, the apron of
                       each of its room's doorways, its position, a status
                       label. Per floor Doorway: the door line.
  pooled, moved/tick   per radar: 3 target dots + 3 raw-point rings (the
                       LD2450 reports at most 3 targets per frame), each with
                       a label. Hidden when unused.

A tick costs a handful of setPos/setVisible calls; Qt's scene index repaints
only the small rectangles that changed. Labels ignore the view transform so
they stay readable at any zoom. Every overlay item ignores the mouse, so
clicks and hover still reach the RoomItems underneath.

What you see
------------
  solid dot, by id    track IN this room (colour = id, no other meaning)
  faded dot           track OUT (in a door apron) or GHOST (born in the wall
                      buffer, e.g. a neighbour through the wall) -- not counted
  grey ring           every point the radar REPORTED, before rejection
                      ("Show rejected"). A ring with no dot on it = rejected.
  pale blue band      the wall buffer: an IN track there stays IN
  orange box          a doorway's apron, as seen from the radar's room
  thick orange line   a Doorway; flashes green for a crossing (label shows
                      into which room)
  room tint           bright green = occupied (tokens), lighter = active only
"""

import time

from PyQt5.QtWidgets import (QGraphicsPolygonItem, QGraphicsEllipseItem,
                             QGraphicsSimpleTextItem, QGraphicsLineItem,
                             QGraphicsPathItem, QGraphicsItem)
from PyQt5.QtGui import (QPen, QBrush, QColor, QPolygonF, QFont,
                         QPainterPath, QPainterPathStroker)
from PyQt5.QtCore import Qt, QPointF

from Interface.room.room_item import RoomItem


_ID_COLOURS = [QColor(220, 50, 47), QColor(38, 139, 210), QColor(133, 153, 0),
               QColor(211, 54, 130), QColor(42, 161, 152), QColor(181, 137, 0)]
_BLUE   = QColor(38, 139, 210)
_DOOR   = QColor(203, 75, 22)
_ENTRY  = QColor(0, 200, 0)
_MAX_TARGETS = 3
_DOT_R = 14.0          # cm -> a ~28 cm blob, roughly a person's shoulders
_RAW_R = 9.0
_FLASH_S = 1.5

_Z_STATIC, _Z_RAW, _Z_DOT, _Z_LABEL = 5, 18, 20, 21


def _inert(item, z):
    """Make an overlay item invisible to the mouse and set its stacking."""
    item.setAcceptedMouseButtons(Qt.NoButton)
    item.setAcceptHoverEvents(False)
    item.setZValue(z)
    return item


def _label(text, size=9, bold=False):
    t = QGraphicsSimpleTextItem(text)
    f = QFont("Arial", size)
    f.setBold(bold)
    t.setFont(f)
    t.setFlag(QGraphicsItem.ItemIgnoresTransformations, True)
    return _inert(t, _Z_LABEL)


def _poly(points):
    return QPolygonF([QPointF(x, y) for x, y in points])


def _cosmetic_pen(colour, width, style=Qt.SolidLine):
    pen = QPen(colour, width, style)
    pen.setCosmetic(True)                  # width in screen px, independent of zoom
    return pen


class _RadarGfx:
    """All scene items belonging to one RadarSensor."""

    def __init__(self, scene, radar):
        self.radar = radar
        self.static = []

        fan = QGraphicsPolygonItem(_poly(radar.fan_points()))
        fan.setPen(QPen(QColor(38, 139, 210, 90), 1, Qt.DashLine))
        fan.setBrush(QBrush(QColor(38, 139, 210, 22)))
        self.static.append(_inert(fan, _Z_STATIC))

        # wall buffer: the boundary stroked 2*buffer_cm wide; the outer half is
        # the band an IN track may stray into (inner half: just drawn, no meaning)
        path = QPainterPath()
        path.addPolygon(_poly(radar.polygon))
        path.closeSubpath()
        stroker = QPainterPathStroker()
        stroker.setWidth(2 * radar.buffer_cm)
        stroker.setJoinStyle(Qt.RoundJoin)
        band = QGraphicsPathItem(stroker.createStroke(path))
        band.setPen(QPen(Qt.NoPen))
        band.setBrush(QBrush(QColor(38, 139, 210, 45)))
        self.static.append(_inert(band, _Z_STATIC))

        room = QGraphicsPolygonItem(_poly(radar.polygon))
        room.setPen(_cosmetic_pen(_BLUE, 2, Qt.DashLine))
        self.static.append(_inert(room, _Z_STATIC + 1))

        for door in radar.doors:
            apron = QGraphicsPolygonItem(_poly(door.apron(radar.room, radar.apron_cm)))
            apron.setPen(_cosmetic_pen(_DOOR, 1, Qt.DashLine))
            apron.setBrush(QBrush(QColor(203, 75, 22, 40)))
            self.static.append(_inert(apron, _Z_STATIC + 1))

        org = QGraphicsEllipseItem(-8, -8, 16, 16)
        org.setPos(radar.ox, radar.oy)
        org.setPen(QPen(Qt.black, 2))
        org.setBrush(QBrush(_BLUE))
        self.static.append(_inert(org, _Z_DOT))

        # boresight tick: 50 cm straight ahead, so facing is visible even
        # when the fan runs off the map
        bx, by = radar._to_scene(0, 500)
        bore = QGraphicsLineItem(radar.ox, radar.oy, bx, by)
        bore.setPen(QPen(_BLUE, 4))
        self.static.append(_inert(bore, _Z_DOT))

        self.status = _label("", 9, bold=True)
        lx, ly = radar._to_scene(-150, 900)     # just ahead of the radar, inside its room
        self.status.setPos(lx, ly)
        self.static.append(self.status)
        self._status_text = None

        self.dots, self.dot_labels, self.rings = [], [], []
        for _ in range(_MAX_TARGETS):
            d = _inert(QGraphicsEllipseItem(-_DOT_R, -_DOT_R, 2 * _DOT_R, 2 * _DOT_R), _Z_DOT)
            d.setPen(QPen(Qt.black, 1.5))
            d.setVisible(False)
            self.dots.append(d)
            lab = _label("")
            lab.setVisible(False)
            self.dot_labels.append(lab)
            r = _inert(QGraphicsEllipseItem(-_RAW_R, -_RAW_R, 2 * _RAW_R, 2 * _RAW_R), _Z_RAW)
            r.setPen(QPen(QColor(90, 90, 90), 2))
            r.setBrush(QBrush(Qt.NoBrush))
            r.setVisible(False)
            self.rings.append(r)

        for it in self.all_items():
            scene.addItem(it)

    def all_items(self):
        return self.static + self.dots + self.dot_labels + self.rings

    def refresh(self, show_rejected):
        radar = self.radar
        targets = (radar.value or [])[:_MAX_TARGETS]
        for i, dot in enumerate(self.dots):
            lab = self.dot_labels[i]
            if i < len(targets):
                t = targets[i]
                state = radar.state_of(t["id"]) or "?"
                c = QColor(_ID_COLOURS[t["id"] % len(_ID_COLOURS)])
                if state != radar.IN:
                    c.setAlpha(80)
                dot.setBrush(QBrush(c))
                dot.setPos(t["x"], t["y"])
                lab.setText("#%d %s  %+.2f, %.2f m" % (
                    t["id"], state.upper(), t["lx"] / 1000.0, t["ly"] / 1000.0))
                lab.setPos(t["x"] + _DOT_R + 2, t["y"] - _DOT_R)
                dot.setVisible(True)
                lab.setVisible(True)
            else:
                dot.setVisible(False)
                lab.setVisible(False)

        raw = radar.raw if show_rejected else []
        for i, ring in enumerate(self.rings):
            if i < len(raw):
                ring.setPos(*raw[i])
                ring.setVisible(True)
            else:
                ring.setVisible(False)

        if radar.manual_override:
            text = "%s · muted" % radar.name
        elif radar.stale:
            text = "%s · NO DATA" % radar.name
        else:
            n_in = sum(1 for st, _ in radar.states.values() if st == radar.IN)
            text = "%s · %d in room · %.1f Hz%s" % (
                radar.name, n_in, radar.rate_hz, " · active" if radar.active else "")
            if radar.doors:
                text += " · tokens %d" % radar.room.tokens
        if text != self._status_text:              # avoid needless repaints
            self.status.setText(text)
            self._status_text = text


class _DoorGfx:
    """One floor Doorway: its line and name; flashes on a crossing."""

    def __init__(self, scene, door):
        self.door = door
        (x1, y1), (x2, y2) = door.p1, door.p2
        self.line = _inert(QGraphicsLineItem(x1, y1, x2, y2), _Z_STATIC + 2)
        self.line.setPen(_cosmetic_pen(_DOOR, 6))
        self.label = _label(door.name, 8)
        self.label.setPos((x1 + x2) / 2 + 6, (y1 + y2) / 2 + 6)
        self._flashing = False
        scene.addItem(self.line)
        scene.addItem(self.label)

    def all_items(self):
        return [self.line, self.label]

    def refresh(self, now):
        ev = self.door.last_event
        flash = bool(ev and now - ev[1] < _FLASH_S)
        if flash != self._flashing:
            self.line.setPen(_cosmetic_pen(_ENTRY, 8) if flash else _cosmetic_pen(_DOOR, 6))
            self.label.setText("%s -> %s" % (self.door.name, ev[0].name) if flash else self.door.name)
            self._flashing = flash


class RadarOverlay:
    """Owns every overlay item for the current floor. See module docstring."""

    def __init__(self, scene):
        self.scene = scene
        self.visible = True
        self.show_rejected = True
        self._radars, self._doors, self._rooms = [], [], []
        self._room_state = {}

    def build(self, floor):
        """Call right after floor.draw(scene). Assumes scene.clear() already
        destroyed any previous overlay items, so only Python refs are dropped."""
        self._radars, self._room_state = [], {}
        self._rooms = [it for it in self.scene.items() if isinstance(it, RoomItem)]
        self._doors = [_DoorGfx(self.scene, d) for d in getattr(floor, "doorways", [])]
        for room in floor.rooms:
            for s in room.sensors:
                if getattr(s, "type", None) == "radar":
                    self._radars.append(_RadarGfx(self.scene, s))
        self.set_visible(self.visible)
        self.refresh()

    def set_visible(self, show):
        self.visible = bool(show)
        for g in self._radars + self._doors:
            for it in g.all_items():
                it.setVisible(self.visible)
        if self.visible:
            self.refresh()

    def set_show_rejected(self, show):
        self.show_rejected = bool(show)
        self.refresh()

    def refresh(self):
        # Occupancy tint is not radar-specific, so it updates even when the
        # overlay is hidden. Repaint a room only when its state changes.
        for it in self._rooms:
            st = (it.room.occupied, it.room.active)
            if self._room_state.get(it) != st:
                self._room_state[it] = st
                it.update()

        if not self.visible:
            return
        now = time.monotonic()
        for g in self._radars:
            g.refresh(self.show_rejected)
        for g in self._doors:
            g.refresh(now)

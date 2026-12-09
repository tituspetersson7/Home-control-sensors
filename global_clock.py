"""GlobalController — the single tick source for the whole app.

Owns the only QTimer in the program. Every tick it walks
floors → rooms → sensors/devices and calls update() on each, then emits the
`updated` signal. RoomPanel subscribes to that signal, so UI refreshes happen
in lockstep with state updates — no per-panel timers, no phase lag.

Sensors/devices added to a room at runtime are picked up automatically on the
next tick (the controller re-walks the floors list each time, not a cached
flat list).

Two passes per tick: every sensor on every floor first, then every device.
A radar moves tokens in its neighbour rooms too, so sensors-then-devices
means every device sees this tick's tokens regardless of room order.

Nightly reset (master doc S5.10): if reset_hour is given, once per day when
the local clock reaches that hour every room's tokens are set to its
reset_tokens. It's the backstop for a missed exit crossing and for someone
already sitting still in a room at boot -- the two holes presence can't fill.
"""

import datetime

from PyQt5.QtCore import QObject, QTimer, pyqtSignal


class GlobalController(QObject):
    updated = pyqtSignal()

    def __init__(self, floors, interval_ms=50, reset_hour=None):
        super().__init__()
        self.floors = floors
        self.reset_hour = reset_hour
        # don't fire on the first tick if the app starts inside the reset hour
        self._last_reset_date = datetime.date.today()

        self.timer = QTimer(self)
        self.timer.setInterval(interval_ms)
        self.timer.timeout.connect(self.update_all)
        self.timer.start()

    def update_all(self):
        rooms = [room for floor in self.floors for room in floor.rooms]
        for room in rooms:
            for sensor in room.sensors:
                sensor.update()
        for room in rooms:
            for device in room.devices:
                device.update()
        self._maybe_reset(rooms)
        self.updated.emit()

    def _maybe_reset(self, rooms):
        if self.reset_hour is None:
            return
        now = datetime.datetime.now()
        if now.hour == self.reset_hour and now.date() != self._last_reset_date:
            self._last_reset_date = now.date()
            for room in rooms:
                room.tokens = room.reset_tokens
            print(f"[clock] nightly token reset at {now:%H:%M}")

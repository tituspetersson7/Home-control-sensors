"""Example ground floor: a made-up layout that exercises every part of the system.

Pattern (mirrored by every floor file):
  make_ground_floor()     factory: builds the Floor with rooms, sensors, doorways
                          and wires _draw as its draw function.
  _draw(floor, scene, …)  renderer: idempotent, only touches the QGraphicsScene,
                          never mutates floor.rooms.

The layout is a junction room (the Hall) with three doorways. One node sits in
the Hall: ambient sensors (light, temperature, humidity, air quality) plus one
LD2450 radar that counts people through all three doorways. Coordinates are in
scene units: 1 unit = 1 cm.

To model your own home, copy this folder, change the rooms and walls, and
change the import in main.py. Keep your own plans out of version control
(Floors/private_*/ is in .gitignore).
"""

from PyQt5.QtGui import QPen, QFont
from PyQt5.QtCore import Qt

from Interface.room.room_item import RoomItem
from State.floor import Floor
from State.room import Room
from State import sensor_types
from State.doorway import Doorway

# MQTT topics published by the Hall node (see firmware/main.py)
T = "homecontrol/ground/hall/"


def make_ground_floor():
    """Build the example floor: rooms, sensors, doorways and its draw function."""
    floor = Floor("Ground floor", draw_fn=_draw)

    hall      = Room("Hall",      400,   300, 220, 150)    # junction room
    bedroom_1 = Room("Bedroom 1", 180,   300, 220, 450)    # left of the hall
    bedroom_2 = Room("Bedroom 2", 400,   450, 220, 300)    # below the hall
    kitchen   = Room("Kitchen",   400,     0, 220, 300)    # above the hall
    for room in (hall, bedroom_1, bedroom_2, kitchen):
        floor.add_room(room)

    # Ambient sensors on the Hall node
    hall.add_sensor(sensor_types.LightSensor("Hall light", T + "light"))
    hall.add_sensor(sensor_types.TemperatureSensor("Hall temp", T + "th"))
    hall.add_sensor(sensor_types.HumiditySensor("Hall humidity", T + "th"))
    hall.add_sensor(sensor_types.AirQualitySensor("Hall air", T + "iaq"))

    # Doorways: the graph edges. Each one is the WHOLE wall the two rooms share.
    bedroom_1_door  = Doorway("Bedroom 1 door",  (400, 300), (400, 450), bedroom_1, hall)
    bedroom_2_door  = Doorway("Bedroom 2 door",  (400, 450), (620, 450), bedroom_2, hall)
    kitchen_opening = Doorway("Kitchen opening", (400, 300), (620, 300), hall, kitchen)
    for door in (bedroom_1_door, bedroom_2_door, kitchen_opening):
        floor.add_doorway(door)

    # One radar on the Hall's right wall at mid-height, facing left (into the
    # room), so all three doorways lie inside its fan. angle_deg=90 -> boresight
    # along scene -x. The polygon is the Hall.
    hall_radar = sensor_types.RadarSensor(
        "Hall radar", T + "mmwave",
        (620, 375), 90,
        [(400, 300), (620, 300), (620, 450), (400, 450)])
    hall.add_sensor(hall_radar)
    hall_radar.watch(bedroom_1_door)
    hall_radar.watch(bedroom_2_door)
    hall_radar.watch(kitchen_opening)

    return floor


def _draw(floor, scene, open_room_panel):
    """Render the floor. Idempotent: only touches the scene, never floor.rooms."""
    outer = QPen(Qt.black); outer.setWidth(20)
    inner = QPen(Qt.black); inner.setWidth(10)
    font = QFont("Arial", 14, QFont.Bold)

    # Outer walls
    scene.addLine(180, 0, 620, 0, outer)
    scene.addLine(620, 0, 620, 750, outer)
    scene.addLine(620, 750, 180, 750, outer)
    scene.addLine(180, 750, 180, 0, outer)
    # Partitions
    scene.addLine(180, 300, 620, 300, inner)     # kitchen above; hall and bedrooms below
    scene.addLine(400, 300, 400, 750, inner)     # bedroom 1 | hall and bedroom 2
    scene.addLine(400, 450, 620, 450, inner)     # hall / bedroom 2

    for room in floor.rooms:
        item = RoomItem(room, room.x, room.y, room.w, room.h)
        item.clicked.connect(open_room_panel)
        scene.addItem(item)
        label = scene.addText(room.name, font)
        br = label.boundingRect()
        label.setPos(room.x + (room.w - br.width()) / 2,
                     room.y + (room.h - br.height()) / 2)

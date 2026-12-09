"""Home Control — application entry point.

Wires together the three top-level pieces:
  - floors:     the state model, built by a Floors/<House>/ factory
  - controller: GlobalController, the only tick source in the app
  - view:       RoomView, the UI window

To switch houses, change the `from Floors.<House>.ground_floor import ...`
line below. Everything else stays the same.
"""

from PyQt5.QtWidgets import QApplication
import sys

from Interface.room.room_view import RoomView
from Floors.example_floor.ground_floor import make_ground_floor
from global_clock import GlobalController
from State.mqtt_bridge import MqttBridge

import config   # copy config.example.py to config.py and edit
BROKER = config.BROKER

def main():
    app = QApplication(sys.argv)

    floors = [
        make_ground_floor(),
    ]
    
    bridge = MqttBridge(BROKER).register_floors(floors)
    bridge.start()
    app.aboutToQuit.connect(bridge.stop)
    
    # reset_hour: nightly token reset (S5.10) -- backstop for a missed exit
    controller = GlobalController(floors, 40, reset_hour=4)

    view = RoomView(floors, controller)
    view.show()

    sys.exit(app.exec_())


if __name__ == "__main__":
    main()

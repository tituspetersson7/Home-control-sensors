"""RoomPanel — popup window showing all sensors and devices in one room.

Opened by RoomView when the user clicks a room. Builds one SensorWidget per
sensor and one DeviceWidget per device, then subscribes to
GlobalController.updated so every widget refreshes on each tick. Has no
timer of its own.

Qt drops the controller→panel signal connection automatically when this
panel is destroyed (WA_DeleteOnClose).
"""

from PyQt5.QtWidgets import QWidget, QVBoxLayout
from Interface.sensors.sensor_widget import SensorWidget
from Interface.devices.device_widget import DeviceWidget


class RoomPanel(QWidget):
    """Popup window for one room. Refreshes its sensor/device widgets on every controller tick."""

    def __init__(self, room, controller):
        super().__init__()
        self.room = room
        self.setWindowTitle(f"Room: {room.name}")
        self.resize(300, 250)

        self.layout = QVBoxLayout()
        self.setLayout(self.layout)

        self.sensor_widgets = [SensorWidget(s) for s in room.sensors]
        for w in self.sensor_widgets:
            self.layout.addWidget(w)

        self.device_widgets = [DeviceWidget(d) for d in room.devices]
        for w in self.device_widgets:
            self.layout.addWidget(w)

        # Refresh on every controller tick. Qt drops the connection automatically
        # when this panel is destroyed.
        controller.updated.connect(self.refresh_all)

    def refresh_all(self):
        for widget in self.sensor_widgets:
            widget.update_display()
        for widget in self.device_widgets:
            widget.update_display()

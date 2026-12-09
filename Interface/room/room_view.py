"""RoomView — the main window.

Shows a floor dropdown (top) and a QGraphicsScene below it rendering the
selected floor. Clicking a room (a RoomItem in the scene) opens that room's
RoomPanel, closing any previous one.

The top bar also toggles the RadarOverlay (live targets, radar fans, door
lines) and whether rejected radar points are shown. The overlay is rebuilt
on every set_floor() because scene.clear() destroys its items, and refreshed
on every GlobalController tick.

Owns no state of its own — floors and their rooms are built by the factory
before RoomView is constructed.
"""

from PyQt5.QtWidgets import (QWidget, QGraphicsView, QGraphicsScene, QVBoxLayout,
                             QHBoxLayout, QComboBox, QCheckBox)
from PyQt5.QtGui import QPainter
from PyQt5.QtCore import Qt, QTimer
from .room_panel import RoomPanel
from .room_item import RoomItem
from .radar_overlay import RadarOverlay


class RoomView(QWidget):
	"""Main window: floor selector + scene + room-panel manager."""

	def __init__(self, floors, controller, parent=None):
		super().__init__(parent)
		self.floors = floors
		self.controller = controller
		self.current_floor = None
		self._panels = {}

		# Layout
		layout = QVBoxLayout(self)
		self.setLayout(layout)
		self.resize(1000, 1000)

		# Top bar: floor selector + overlay toggles
		bar = QHBoxLayout()
		self.floor_selector = QComboBox()
		self.floor_selector.addItems([f.name for f in floors])
		self.floor_selector.currentIndexChanged.connect(self.on_floor_change)
		bar.addWidget(self.floor_selector, 1)
		self.radar_cb = QCheckBox("Radar overlay")
		self.radar_cb.setChecked(True)
		bar.addWidget(self.radar_cb)
		self.rejected_cb = QCheckBox("Show rejected")
		self.rejected_cb.setChecked(True)
		bar.addWidget(self.rejected_cb)
		layout.addLayout(bar)

		# Graphics scene and view
		self.scene = QGraphicsScene()
		self.view = QGraphicsView(self.scene)
		self.view.setRenderHint(QPainter.Antialiasing, True)
		layout.addWidget(self.view)

		self.overlay = RadarOverlay(self.scene)
		self.radar_cb.toggled.connect(self.overlay.set_visible)
		self.rejected_cb.toggled.connect(self.overlay.set_show_rejected)
		self.controller.updated.connect(self.overlay.refresh)

		# Show the first floor initially
		if self.floors:
			self.set_floor(self.floors[0])

	def on_floor_change(self, index):
		"""Called when dropdown selection changes"""
		self.set_floor(self.floors[index])

	def set_floor(self, floor):
		"""Set the current floor and redraw it"""
		self.current_floor = floor
		self.scene.clear()
		# Call the floor's draw function
		floor.draw(self.scene, self.open_room_panel)
		# Pin the scene rect to the floor itself BEFORE adding the overlay, so
		# a radar's 6 m fan can't zoom the map out. (Unset, a QGraphicsScene's
		# rect only ever grows.)
		self.scene.setSceneRect(self.scene.itemsBoundingRect().adjusted(-20, -20, 20, 20))
		self.overlay.build(floor)
		self.view.fitInView(self.scene.sceneRect(), Qt.KeepAspectRatio)

	# The view's own size isn't final until the layout has run, so fitting
	# synchronously in set_floor/resize uses a stale size. Defer one turn.
	def _fit(self):
		self.view.fitInView(self.scene.sceneRect(), Qt.KeepAspectRatio)

	def resizeEvent(self, event):
		super().resizeEvent(event)
		QTimer.singleShot(0, self._fit)

	def showEvent(self, event):
		super().showEvent(event)
		QTimer.singleShot(0, self._fit)

	def open_room_panel(self, room):
		"""Open a panel for the clicked room and close all others."""
		# Close all currently open panels
		for panel in list(self._panels.values()):
			panel.close()
		self._panels.clear()

		# Create and show the new panel
		panel = RoomPanel(room, self.controller)
		panel.setAttribute(Qt.WA_DeleteOnClose, True)
		panel.resize(300, 250)  # optional, reinforce default size
		panel.show()

		self._panels[room.name] = panel

		# Remove from dict when closed
		panel.destroyed.connect(lambda obj, rn=room.name: self._panels.pop(rn, None))

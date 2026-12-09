"""RoomItem — clickable rectangle in the QGraphicsScene representing one Room.

Created by the floor's draw function for each room. Highlights yellow on
hover, emits `clicked(room)` on left-click — RoomView connects that to
open_room_panel(room). Tinted green when the room is occupied (tokens) and
pale green when only radar-active; RadarOverlay calls update() on change.
"""

from PyQt5.QtWidgets import QGraphicsObject
from PyQt5.QtGui import QBrush, QPen, QColor
from PyQt5.QtCore import pyqtSignal, QRectF, Qt


class RoomItem(QGraphicsObject):
	"""Clickable, hover-highlighted rectangle for one Room in the floor view."""

	clicked = pyqtSignal(object)

	def __init__(self, room, x, y, w, h):
		super().__init__()
		self.room = room
		self.rect = QRectF(x, y, w, h)
		self.setAcceptHoverEvents(True)
		self.hovered = False  # flag to track hover state

	def boundingRect(self):
		return self.rect

	def paint(self, painter, option, widget):
		pen = QPen(Qt.red, 2)
		painter.setPen(pen)
		if self.hovered:
			brush = QBrush(Qt.yellow)
		elif getattr(self.room, "occupied", False):
			brush = QBrush(QColor(0, 210, 0, 170))      # tokens > 0: occupied (authoritative)
		elif getattr(self.room, "active", False):
			brush = QBrush(QColor(0, 210, 0, 95))       # radar sees someone (advisory)
		else:
			brush = QBrush(Qt.transparent)
		painter.setBrush(brush)
		painter.drawRect(self.rect)

	def hoverEnterEvent(self, event):
		self.hovered = True
		self.update()  # trigger repaint
		super().hoverEnterEvent(event)

	def hoverLeaveEvent(self, event):
		self.hovered = False
		self.update()
		super().hoverLeaveEvent(event)

	def mousePressEvent(self, event):
		if event.button() == Qt.LeftButton:
			self.clicked.emit(self.room)
		super().mousePressEvent(event)

"""DeviceWidget — display one device in a RoomPanel, with optional manual override.

Layout per device:
  Label:    "name: format_state()"
  Override: QCheckBox toggling device.manual_override
  Input:    a widget built from device.ui_type() — slider/spinbox/checkbox/etc.
            disabled when override is off, enabled when override is on

Mirrors SensorWidget exactly. To support a new device state shape, add a
branch in the ui_type dispatch below.

Refresh is driven by RoomPanel, which calls update_display() on every
GlobalController tick.
"""

from PyQt5.QtWidgets import QWidget, QVBoxLayout, QLabel, QSpinBox, QSlider, QCheckBox, QComboBox
from PyQt5.QtCore import Qt


class DeviceWidget(QWidget):
	"""One row of UI for a single device: label + override checkbox + input widget."""

	def __init__(self, device, parent=None):
		super().__init__(parent)
		self.device = device
		layout = QVBoxLayout(self)
		self.setLayout(layout)

		# Label
		self.label = QLabel(f"{device.name}: {device.format_state()}")
		layout.addWidget(self.label)

		# Manual override checkbox
		self.override_checkbox = QCheckBox("Manual Override")
		self.override_checkbox.setChecked(device.manual_override)
		layout.addWidget(self.override_checkbox)
		self.override_checkbox.stateChanged.connect(self.toggle_manual_override)

		# Determine state widget based on device.ui_type()
		self.input_widget = None
		ui_info = device.ui_type()

		if ui_info['type'] == 'bool':
			self.input_widget = QCheckBox("State")
			self.input_widget.setChecked(device.state)
			self.input_widget.stateChanged.connect(self.override_state_bool)

		elif ui_info['type'] == 'int':
			min_val, max_val = ui_info.get('range', (0, 100))
			self.input_widget = QSpinBox()
			self.input_widget.setRange(min_val, max_val)
			self.input_widget.setValue(device.state)
			self.input_widget.valueChanged.connect(self.override_state_int)

		elif ui_info['type'] == 'float':
			min_val, max_val = ui_info.get('range', (0.0, 100.0))
			self.input_widget = QSlider(Qt.Horizontal)
			self.input_widget.setMinimum(int(min_val*100))
			self.input_widget.setMaximum(int(max_val*100))
			self.input_widget.setValue(int(device.state*100))
			self.input_widget.valueChanged.connect(self.override_state_float)

		elif ui_info['type'] == 'enum':
			self.input_widget = QComboBox()
			for option in ui_info.get('options', []):
				self.input_widget.addItem(option)
			self.input_widget.currentIndexChanged.connect(self.override_state_enum)

		if self.input_widget:
			layout.addWidget(self.input_widget)
			self.set_input_enabled(device.manual_override)

	# Enable or disable input widget depending on manual override
	def set_input_enabled(self, enabled: bool):
		if isinstance(self.input_widget, (QSpinBox, QSlider, QComboBox, QCheckBox)):
			self.input_widget.setEnabled(enabled)

	def toggle_manual_override(self, state):
		self.device.manual_override = bool(state)
		self.set_input_enabled(self.device.manual_override)
		if self.device.manual_override:
			# update device.override_state from current widget value
			self.update_override_from_widget()
			self.device.update()
		else:
			self.device.update()
		self.update_display()

	def update_override_from_widget(self):
		if isinstance(self.input_widget, QSpinBox):
			self.device.override_state = self.input_widget.value()
		elif isinstance(self.input_widget, QSlider):
			self.device.override_state = self.input_widget.value() / 100.0
		elif isinstance(self.input_widget, QCheckBox):
			self.device.override_state = self.input_widget.isChecked()
		elif isinstance(self.input_widget, QComboBox):
			options = self.device.ui_type().get('options', [])
			self.device.override_state = options[self.input_widget.currentIndex()]

	# Override methods for user input
	def override_state_bool(self, val):
		if self.device.manual_override:
			self.device.override_state = bool(val)
			self.device.update()
			self.update_display()

	def override_state_int(self, val):
		if self.device.manual_override:
			self.device.override_state = int(val)
			self.device.update()
			self.update_display()

	def override_state_float(self, val):
		if self.device.manual_override:
			self.device.override_state = val / 100.0
			self.device.update()
			self.update_display()

	def override_state_enum(self, index):
		if self.device.manual_override:
			options = self.device.ui_type().get('options', [])
			self.device.override_state = options[index]
			self.device.update()
			self.update_display()

	def update_display(self):
		self.label.setText(f"{self.device.name}: {self.device.format_state()}")

		if not self.device.manual_override and self.input_widget:
			ui_info = self.device.ui_type()
			if ui_info['type'] == 'bool' and isinstance(self.input_widget, QCheckBox):
				self.input_widget.setChecked(self.device.state)
			elif ui_info['type'] == 'int' and isinstance(self.input_widget, QSpinBox):
				self.input_widget.setValue(self.device.state)
			elif ui_info['type'] == 'float' and isinstance(self.input_widget, QSlider):
				self.input_widget.setValue(int(self.device.state * 100))
			elif ui_info['type'] == 'enum' and isinstance(self.input_widget, QComboBox):
				options = ui_info.get('options', [])
				if self.device.state in options:
					self.input_widget.setCurrentIndex(options.index(self.device.state))

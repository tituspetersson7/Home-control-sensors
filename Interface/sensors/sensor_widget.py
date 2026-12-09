"""SensorWidget — display one sensor in a RoomPanel, with optional debug override.

Layout per sensor:
  Label:    "name (type)<tab>format_value()"
  Override: QCheckBox toggling sensor.manual_override
  Input:    a widget built from sensor.ui_type() — slider/spinbox/checkbox/etc.
            disabled when override is off, enabled when override is on

The override widget kind is dispatched in _build_input() based on the
ui_type() dict — same vocabulary as DeviceWidget. To support a new sensor
shape, add a branch in _build_input, _sync_override_from_widget, and
_sync_widget_from_value.

Refresh is driven by RoomPanel, which calls update_display() on every
GlobalController tick.
"""

from PyQt5.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QLabel,
    QCheckBox, QSpinBox, QSlider, QComboBox,
)
from PyQt5.QtCore import Qt


class SensorWidget(QWidget):
    """One row of UI for a single sensor: label + override checkbox + input widget."""

    def __init__(self, sensor):
        super().__init__()
        self.sensor = sensor

        layout = QVBoxLayout(self)
        self.setLayout(layout)

        self.label = QLabel()
        layout.addWidget(self.label)

        ui_info = sensor.ui_type()
        self.input_widget = None
        self.override_checkbox = None

        if ui_info['type'] != 'unknown':
            self.override_checkbox = QCheckBox("Manual Override")
            self.override_checkbox.setChecked(sensor.manual_override)
            self.override_checkbox.stateChanged.connect(self.toggle_manual_override)
            layout.addWidget(self.override_checkbox)

            self.input_widget = self._build_input(ui_info)
            if self.input_widget:
                layout.addWidget(self.input_widget)
                self.input_widget.setEnabled(sensor.manual_override)

        self.update_display()

    # ---------- input widget construction ----------
    def _build_input(self, ui_info):
        kind = ui_info['type']

        if kind == 'gate':
            container = QWidget()
            row = QHBoxLayout(container)
            row.setContentsMargins(0, 0, 0, 0)
            outer_cb = QCheckBox("Outer")
            inner_cb = QCheckBox("Inner")
            outer, inner = self.sensor.override_value
            outer_cb.setChecked(outer)
            inner_cb.setChecked(inner)
            outer_cb.stateChanged.connect(self._apply_gate)
            inner_cb.stateChanged.connect(self._apply_gate)
            row.addWidget(outer_cb)
            row.addWidget(inner_cb)
            container.outer_cb = outer_cb
            container.inner_cb = inner_cb
            return container

        if kind == 'bool':
            cb = QCheckBox("Value")
            cb.setChecked(bool(self.sensor.override_value))
            cb.stateChanged.connect(lambda v: self._set_override(bool(v)))
            return cb

        if kind == 'int':
            min_v, max_v = ui_info.get('range', (0, 100))
            sb = QSpinBox()
            sb.setRange(min_v, max_v)
            sb.setValue(int(self.sensor.override_value or 0))
            sb.valueChanged.connect(self._set_override)
            return sb

        if kind == 'float':
            min_v, max_v = ui_info.get('range', (0.0, 100.0))
            sl = QSlider(Qt.Horizontal)
            sl.setMinimum(int(min_v * 100))
            sl.setMaximum(int(max_v * 100))
            sl.setValue(int((self.sensor.override_value or 0.0) * 100))
            sl.valueChanged.connect(lambda v: self._set_override(v / 100.0))
            return sl

        if kind == 'enum':
            cb = QComboBox()
            for opt in ui_info.get('options', []):
                cb.addItem(opt)
            cb.currentIndexChanged.connect(
                lambda i: self._set_override(ui_info['options'][i])
            )
            return cb

        return None

    # ---------- user input → sensor override ----------
    def _apply_gate(self):
        if self.sensor.manual_override and self.input_widget is not None:
            self.sensor.override_value = (
                self.input_widget.outer_cb.isChecked(),
                self.input_widget.inner_cb.isChecked(),
            )

    def _set_override(self, value):
        if self.sensor.manual_override:
            self.sensor.override_value = value

    def toggle_manual_override(self, state):
        self.sensor.manual_override = bool(state)
        if self.input_widget:
            self.input_widget.setEnabled(self.sensor.manual_override)
        if self.sensor.manual_override:
            self._sync_override_from_widget()
        self.update_display()

    def _sync_override_from_widget(self):
        """When override turns on, snapshot whatever the widget currently shows as the override value."""
        kind = self.sensor.ui_type()['type']
        if kind == 'gate':
            self.sensor.override_value = (
                self.input_widget.outer_cb.isChecked(),
                self.input_widget.inner_cb.isChecked(),
            )
        elif kind == 'bool':
            self.sensor.override_value = self.input_widget.isChecked()
        elif kind == 'int':
            self.sensor.override_value = self.input_widget.value()
        elif kind == 'float':
            self.sensor.override_value = self.input_widget.value() / 100.0
        elif kind == 'enum':
            opts = self.sensor.ui_type().get('options', [])
            self.sensor.override_value = opts[self.input_widget.currentIndex()]

    # ---------- sensor value → display ----------
    def update_display(self):
        self.label.setText(
            f"{self.sensor.name} ({self.sensor.type})\t{self.sensor.format_value()}"
        )
        if self.input_widget and not self.sensor.manual_override:
            self._sync_widget_from_value()

    def _sync_widget_from_value(self):
        if self.sensor.value is None:
            return
        kind = self.sensor.ui_type()['type']
        if kind == 'gate':
            outer, inner = self.sensor.value
            self.input_widget.outer_cb.setChecked(outer)
            self.input_widget.inner_cb.setChecked(inner)
        elif kind == 'bool':
            self.input_widget.setChecked(bool(self.sensor.value))
        elif kind == 'int':
            self.input_widget.setValue(int(self.sensor.value))
        elif kind == 'float':
            self.input_widget.setValue(int(self.sensor.value * 100))
        elif kind == 'enum':
            opts = self.sensor.ui_type().get('options', [])
            if self.sensor.value in opts:
                self.input_widget.setCurrentIndex(opts.index(self.sensor.value))

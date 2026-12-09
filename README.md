# Home Control: sensor nodes and a people-counting host

A home-automation system built from the ground up: custom sensor nodes, a dedicated
sensor network, and a host application that turns raw radar and sensor readings into
"which rooms are occupied right now". Personal project.

**Status.** Sensing and occupancy counting work. Controlling lamps and thermostats from
that data is not connected yet.

<img src="docs/node-open.jpg" alt="Sensor node with the lid off: ENS160 air-quality board and HLK-LD2450 radar in the 3D-printed PETG enclosure" width="420">

*A node with the lid off: ENS160 air-quality board and HLK-LD2450 radar in the printed
enclosure, with the ESP32-C3 and wiring underneath.*

## What it does

```
sensor nodes (ESP32-C3, MicroPython)                host (Python, PyQt5)
  light, temp/humidity, air quality, 24 GHz radar     State/      rooms, sensors, doorways, tokens
        │  Wi-Fi: own access point on a Raspberry Pi   Interface/  floor-plan UI with radar overlay
        ▼                                              Floors/     one file per house layout
  MQTT broker (Mosquitto, same Raspberry Pi)  ───────▶ global clock ticks sensors, then devices
```

- **Nodes.** One universal node design: a Waveshare ESP32-C3-Zero running MicroPython, with
  an I²C group (VEML7700 light, SHT30 temperature and humidity, ENS160 air quality) and one
  HLK-LD2450 24 GHz radar on UART. Each sensor is a self-contained channel; a failed sensor
  disables only its own channel.
- **Network.** The nodes join a dedicated 2.4 GHz network run by the Raspberry Pi, which
  also runs the MQTT broker, so the household router is out of the loop.
- **Occupancy model.** The home is a graph: rooms are nodes, doorways are edges, and each
  occupant is a token sitting in one room. A radar that watches a doorway moves the token
  across it. The count is dead-reckoned from crossings and is the trusted signal. Radar
  presence in a room is advisory and never writes the count.
- **Crossing detection.** The LD2450 is too imprecise to trust a line crossing, so a
  crossing is decided by where a track ends up: IN, OUT (through a given doorway) or GHOST
  (seen through a wall), committed after a few consistent frames. See `State/sensor_types.py`
  (`RadarSensor`) for the full rules, including re-acquiring tracks that vanish at a wall.
- **Enclosure.** Parametric FreeCAD model, printed in PETG (`cad/`).

The design document (`docs/Sensor Node_Master Design_Final.docx`) covers the reasoning,
pin map, power budget, bring-up findings and bill of materials.

## Try it without hardware

```
pip install PyQt5 paho-mqtt
cp config.example.py config.py      # set BROKER to your MQTT broker
python main.py
```

`Floors/example_floor/ground_floor.py` is a small made-up layout (a hall with three
doorways and one radar). To model your own home, copy it, change the rooms and walls and
change the import in `main.py`. `mqtt_probe.py` is a headless check that data reaches the
sensor objects.

## Flashing a node

```
cp firmware/config.example.py firmware/config.py   # node id, broker, Wi-Fi name and password
python -m mpremote connect COM9 cp firmware/config.py :lib/config.py
python -m mpremote connect COM9 cp firmware/main.py :main.py
```

Copy the sensor drivers (`ens160.py`, `veml7700.py`, `sht31.py`, `ld2450.py`) to `:lib/`.
Credentials live in `config.py`, which is in `.gitignore`. `radar_test.py`, `net_test.py`
and `walk_test.py` are bring-up tools for the radar, the network and a walk test.

## Layout

| Path | Contents |
|---|---|
| `State/` | rooms, sensors, devices, doorways, MQTT bridge |
| `Interface/` | PyQt5 floor-plan UI and radar overlay |
| `Floors/` | house layouts (one example included) |
| `firmware/` | MicroPython code for the nodes, drivers and bring-up scripts |
| `cad/` | FreeCAD enclosure and print files |
| `docs/` | master design document and block diagram |

## How this was made

I designed the system: the architecture, the class and file structure (rooms, sensors,
doorways, tokens), the sensor selection, the wiring and the enclosure layout in CAD. I
bought and wired the sensors myself. AI assistance was used for a lot of the code,
especially to get the sensors booted and connected and sending data, always within a
design I had laid out beforehand.

## Licence

MIT, see [LICENSE](LICENSE). `firmware/veml7700.py`, `firmware/ens160.py` and `firmware/sht31.py` are
third-party drivers (all MIT) and keep their own notices; `firmware/ld2450.py`
is original to this project.

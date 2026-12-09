"""Headless MQTT bridge test. Proves data arrives and routes correctly
into the sensor objects, with no Qt involved.

Run:  python mqtt_probe.py
"""

import time

import config   # copy config.example.py to config.py and edit
from Floors.example_floor.ground_floor import make_ground_floor
from State.mqtt_bridge import MqttBridge

BROKER = config.BROKER


def main():
    floors = [make_ground_floor()]
    bridge = MqttBridge(BROKER).register_floors(floors)
    bridge.start()

    try:
        while True:
            time.sleep(2)
            for floor in floors:
                for room in floor.rooms:
                    for s in room.sensors:
                        if getattr(s, 'topic', None):
                            s.update()          # what GlobalController does per tick
                            print(f'{room.name:12} {s.name:22} {s.format_value()}')
            print(f'-- {bridge.messages_seen} msgs seen --')
    except KeyboardInterrupt:
        bridge.stop()


if __name__ == '__main__':
    main()

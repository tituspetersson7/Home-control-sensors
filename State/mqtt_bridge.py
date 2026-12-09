"""MqttBridge — the single MQTT ingress point for the host application.

Owns one paho client, subscribes to the household topic root, and routes each
message to whichever sensors registered that topic. Sensors register
themselves by exposing two things: a `topic` attribute and an `ingest(payload)`
method (the §3.6 contract).

Threading
---------
paho runs its network loop on its own thread, so `ingest()` is called OFF the
Qt main thread. That is safe only because every `ingest()` does nothing but
stash a plain Python value on the sensor. GlobalController reads that value
once per tick on the main thread. No Qt object is ever touched from the
network thread, and no lock is needed because each value is a single
atomic rebind.

NEVER call anything Qt-related from inside an ingest().
"""

import json

import paho.mqtt.client as mqtt


class MqttBridge:
    """Routes MQTT payloads into sensor.ingest() by topic."""

    def __init__(self, broker, port=1883, client_id='homecontrol-host',
                 root='homecontrol'):
        self.broker = broker
        self.port = port
        self.root = root
        self.connected = False
        self.messages_seen = 0

        # topic -> [ingest callables]. A list, not a single handler, because
        # the 'th' topic fans out to TemperatureSensor AND HumiditySensor.
        self._handlers = {}

        # paho 2.x requires an explicit callback API version; 1.x does not
        # accept the argument at all. Support both.
        try:
            self._client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION1,
                                       client_id=client_id)
        except AttributeError:
            self._client = mqtt.Client(client_id=client_id)

        self._client.on_connect = self._on_connect
        self._client.on_message = self._on_message
        self._client.on_disconnect = self._on_disconnect

    # ---------- registration ----------
    def register(self, sensor):
        """Register one sensor. Requires sensor.topic and sensor.ingest."""
        topic = getattr(sensor, 'topic', None)
        if not topic:
            raise ValueError(f'{sensor.name}: no topic to register')
        if not hasattr(sensor, 'ingest'):
            raise ValueError(f'{sensor.name}: no ingest() method')
        self._handlers.setdefault(topic, []).append(sensor.ingest)

    def register_floors(self, floors):
        """Walk floors -> rooms -> sensors and register every MQTT-backed one.

        Sensors without a topic (e.g. GateSensor) are skipped silently, so the
        an older floor still builds without complaint.
        """
        for floor in floors:
            for room in floor.rooms:
                for sensor in room.sensors:
                    if getattr(sensor, 'topic', None) and hasattr(sensor, 'ingest'):
                        self.register(sensor)
        return self

    def registered_topics(self):
        return sorted(self._handlers)

    # ---------- lifecycle ----------
    def start(self):
        self._client.connect(self.broker, self.port, keepalive=60)
        self._client.loop_start()          # spawns the network thread

    def stop(self):
        self._client.loop_stop()
        self._client.disconnect()

    # ---------- paho callbacks (network thread) ----------
    def _on_connect(self, client, userdata, flags, rc):
        self.connected = (rc == 0)
        if rc == 0:
            wildcard = f'{self.root}/#'
            client.subscribe(wildcard, qos=1)
            print(f'[bridge] connected to {self.broker}:{self.port}, '
                  f'subscribed {wildcard}')
            print(f'[bridge] routing {len(self._handlers)} topic(s): '
                  f'{self.registered_topics()}')
        else:
            print(f'[bridge] connect failed rc={rc}')

    def _on_disconnect(self, client, userdata, rc):
        self.connected = False
        print(f'[bridge] disconnected rc={rc} (paho will auto-retry)')

    def _on_message(self, client, userdata, msg):
        self.messages_seen += 1
        try:
            payload = json.loads(msg.payload.decode())
        except (ValueError, UnicodeError) as e:
            print(f'[bridge] bad payload on {msg.topic}: {e}')
            return

        handlers = self._handlers.get(msg.topic)
        if not handlers:
            return                          # topic we don't model; ignore
        for handler in handlers:
            try:
                handler(payload)
            except Exception as e:          # one bad sensor must not kill the thread
                print(f'[bridge] ingest error on {msg.topic}: {e!r}')

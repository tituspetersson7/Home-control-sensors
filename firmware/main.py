"""
Home Control -- node main.py, modular per-sensor structure.
Each sensor is a self-contained class owning its own driver, read
cadence, and MQTT payload shape. main() builds the list of channels
this specific node is populated with, then runs one shared loop.
 
 
V3.2 hardening:
  - connect_forever(): a failed boot-time connect retries with backoff
    instead of killing the program.
  - build(): a channel whose sensor will not initialise is left out,
    it no longer takes the whole node down with it.
  - sensor reads are caught per channel; publish/socket errors still
    reach the reconnect path, so the two classes stay distinct.
 
 
V3.4 connection-robustness fixes:
  - wifi_up() issues an explicit disconnect() + 200 ms settle before
    connect(), so the IDF driver's NVS-cached auto-reconnect cannot race
    our own association attempt ("Wifi Internal State Error").
  - The watchdog is owned by Node and fed during every blocking wait, so
    a slow reconnect can no longer trip a reset mid-recovery.
  - reconnect() drops the stale client; publish() is a no-op while the
    node is disconnected, and the loop guard catches Exception rather
    than OSError alone.
  - RadarChannel is rate-limited and publishes qos=0 / retain=False.
 
 
V3.4 bring-up fixes (bench-verified, this node):
  - Radar moved to UART1 tx=GPIO4 / rx=GPIO3. GPIO20/21 are the UART0
    console pins on the ESP32-C3-Zero (Waveshare pinout) and a radar
    there streams into the REPL's stdin. Note the failure was SILENT:
    UART(1, tx=Pin(21), rx=Pin(20)) constructs without raising, so
    build() did not catch it -- the channel came up and never produced
    a frame. Second radar / Config B remains UNRESOLVED (see main()).
  - _escape_hatch(): hold BOOT for 3 s after reset to skip main(). The
    WDT below cannot be disarmed once constructed and is not cleared by
    a soft reset, so without this a bad main.py needs a full erase-flash
    to recover from.
  - RadarChannel UART gets rxbuf=1024. LightChannel blocks ~640 ms per
    read cycle (see its comment), which was accumulating ~211 bytes in a
    256-byte default FIFO -- 45 bytes of margin, under two frames.
  - LightChannel samples 16 -> 4. veml7700.read_lux() sleeps 40 ms and
    IT is 100 ms, so ~10 of the 16 samples were duplicate conversions.
"""
 
 
import config   # copy config.example.py to config.py (not in git) and edit
import time
import network
import ujson
from machine import Pin, I2C, UART, WDT
from umqtt.simple import MQTTClient
 
 
import veml7700
import sht31
import ens160
import ld2450
 
 
 
 
class Node:
    """Owns the Wi-Fi/MQTT connection once, shared by every channel."""
 
 
    def __init__(self, node_id, broker, ssid, psk):
        self.node_id = node_id
        self.broker = broker
        self.ssid, self.psk = ssid, psk
        self.wlan = None
        self.mqtt = None
        self.wdt = None          # set by main() once the WDT is armed
 
 
    # ---- watchdog-safe waiting ------------------------------------------
    #
    # Every blocking path below (association wait, backoff sleep, socket
    # connect) can outlast the 30 s watchdog. Feeding from inside those
    # waits is what stops a slow recovery from becoming a reset loop:
    # without it, a link that takes 40 s to come back can never come back
    # at all, because the reset fires first and the backoff restarts.
 
    def feed(self):
        if self.wdt is not None:
            self.wdt.feed()
 
    def _sleep(self, seconds):
        """time.sleep() that keeps the watchdog fed."""
        end = time.ticks_add(time.ticks_ms(), int(seconds * 1000))
        while time.ticks_diff(end, time.ticks_ms()) > 0:
            self.feed()
            time.sleep_ms(200)
 
 
    def wifi_up(self):
        w = network.WLAN(network.STA_IF)
        w.active(True)
        w.config(pm=network.WLAN.PM_NONE)   # mains-powered: no power save
        if not w.isconnected():
            # The IDF radio driver auto-reconnects from cached NVS
            # credentials the moment the interface goes active. If that is
            # still in flight when we call connect(), the driver raises
            # "Wifi Internal State Error". Tear the association down first
            # and let it settle.
            try:
                w.disconnect()
            except OSError:
                pass
            self._sleep(0.2)
 
            w.connect(self.ssid, self.psk)
            t0 = time.ticks_ms()
            while not w.isconnected():
                if time.ticks_diff(time.ticks_ms(), t0) > 15000:
                    raise OSError('wifi status=%d' % w.status())
                self.feed()
                time.sleep_ms(200)
        self.wlan = w
        print('WIFI OK', w.ifconfig()[0], 'rssi', w.status('rssi'))
 
 
    def mqtt_up(self):
        self.feed()                          # socket connect can block ~10 s
        c = MQTTClient(self.node_id, self.broker, keepalive=60)
        c.connect()
        self.mqtt = c
        self.feed()
        print('MQTT OK ->', self.broker)
 
 
    def connect(self):
        self.wifi_up()
        self.mqtt_up()
 
 
    def connect_forever(self):
        """Boot-time connect that survives a flaky first attempt.
 
 
        A single unguarded connect() is fatal: one bad CONNACK and the node
        is dead until someone power-cycles it. Backoff per S3.6.
        """
        backoff = 1
        while True:
            try:
                self.connect()
                return
            except Exception as e:
                print('CONNECT FAIL', e, '- retry in %ds' % backoff)
                self._sleep(backoff)
                backoff = min(backoff * 2, 60)
 
 
    def reconnect(self):
        # Drop the stale client first. If reconnect fails, publish() must
        # find self.mqtt None and skip, rather than calling into a dead
        # socket and raising something the loop guard was not shaped for.
        try:
            if self.mqtt is not None:
                self.mqtt.disconnect()
        except Exception:
            pass
        self.mqtt = None
 
        self._sleep(2)
        try:
            self.connect()
        except Exception as e:
            print('RECONNECT FAIL', e)   # retain=true: host holds last values
 
 
    def publish(self, topic, payload, retain=True, qos=1):
        if self.mqtt is None:
            return                       # disconnected; drop this sample
        self.mqtt.publish(topic, ujson.dumps(payload), retain=retain, qos=qos)
 
 
    def rssi(self):
        try:
            return self.wlan.status('rssi')
        except Exception:
            return None
 
 
 
 
class LightChannel:
    name = 'light'
 
 
    # samples=4, not 16. veml7700.read_lux() contains time.sleep(.04), so
    # each sample costs 40 ms of BLOCKING wait -- 16 samples was 640 ms per
    # cycle, during which nothing else ticks and the radar's UART FIFO fills
    # (~211 bytes against a 256-byte default; see RadarChannel rxbuf).
    # It is also mostly wasted: at IT=100 ms a 40 ms gap re-reads the same
    # conversion, so only ~1 in 2.5 samples was distinct. 4 samples covers
    # ~2 real conversions for 160 ms.
    def __init__(self, i2c, topic, period_s=30, samples=4):
        # it=100, gain=1/4 per S4.1 -- ~0.27 lx/count, ~17,600 lx full-scale.
        # This driver's own default is it=25, gain=1/8 -- wrong for this design.
        self.sensor = veml7700.VEML7700(address=0x10, i2c=i2c, it=100, gain=1/4)
        self.topic = topic
        self.period_s = period_s
        self.samples = samples
        self.next_t = 0
 
 
    def tick(self, t, node):
        if t < self.next_t:
            return
        try:
            lux = sum(self.sensor.read_lux()
                      for _ in range(self.samples)) / self.samples
        except OSError as e:
            print('light: sensor read failed', e)
            self.next_t = t + self.period_s
            return
        node.publish(self.topic, {'lux': lux, 'rssi': node.rssi(), 'ts': t})
        self.next_t = t + self.period_s
 
 
 
 
class TempHumChannel:
    name = 'th'
 
 
    def __init__(self, i2c, topic, period_s=30):
        self.sensor = sht31.SHT31(i2c, addr=0x44)
        self.topic = topic
        self.period_s = period_s
        self.next_t = 0
        self.last_tc = 20.0    # fallback compensation pair until first good read
        self.last_rh = 50.0
 
 
    def tick(self, t, node):
        if t < self.next_t:
            return
        try:
            t_c, rh = self.sensor.get_temp_humi()
        except OSError as e:
            print('th: sensor read failed', e)
            self.next_t = t + self.period_s
            return
        self.last_tc, self.last_rh = round(t_c, 2), round(rh, 1)
        node.publish(self.topic, {'t_c': self.last_tc, 'rh': self.last_rh,
                                  'rssi': node.rssi(), 'ts': t})
        self.next_t = t + self.period_s
 
 
 
 
class IAQChannel:
    name = 'iaq'
 
 
    def __init__(self, i2c, topic, th_channel, address=0x53,
                 period_s=60, comp_period_s=60):
        # ADDR strapping varies by breakout: 0x52 (low) or 0x53 (high).
        # This board is 0x53 -- scan the bus before assuming, S7.2.
        self.sensor = ens160.ENS160(i2c, address=address)
        self.sensor.operating_mode = 2            # standard gas-sensing mode
        self.topic = topic
        self.period_s = period_s
        self.comp_period_s = comp_period_s
        self.next_t = 0
        self.next_comp_t = 0
        self.th = th_channel   # cross-channel read for compensation feed, S7.4
 
 
    def tick(self, t, node):
        try:
            if t >= self.next_comp_t:
                self.sensor.temperature = self.th.last_tc
                self.sensor.humidity = self.th.last_rh / 100.0  # wants 0.0-1.0
                self.next_comp_t = t + self.comp_period_s
 
 
            if t < self.next_t or not self.sensor.new_data:
                return
 
 
            aqi = self.sensor.AQI       # {'value': 1-5, 'text': '...'}
            payload = {
                'aqi': aqi['value'], 'tvoc': self.sensor.TVOC,
                'eco2': self.sensor.ECO2,
                'st': self.sensor.signal_rating['text'], 'ts': t,
            }
        except OSError as e:
            print('iaq: sensor read failed', e)
            self.next_t = t + self.period_s
            return
        node.publish(self.topic, payload)
        self.next_t = t + self.period_s
 
 
 
 
class RadarChannel:
    name = 'mmwave'
 
 
    def __init__(self, uart_id, tx, rx, topic, period_ms=200):
        # LD2450: 256000 8N1, data lines cross (radar TX->our RX). S5.5/S5.6.
        #
        # rxbuf=1024, not the 256-byte default. The stream is ~330 B/s and
        # other channels block: LightChannel's read cycle alone is ~160 ms
        # (was 640 ms), and a qos=1 publish waits on a PUBACK. At 256 bytes
        # the FIFO holds only ~8 frames, so a blocking channel overflows it,
        # bytes are dropped mid-frame, and ld2450 has to resync past the
        # damage. 1024 bytes is ~3 s of headroom for a few hundred bytes of
        # RAM. Note ld2450's own 512-byte cap protects against STALENESS
        # (it returns the newest frame) but cannot protect the hardware FIFO
        # underneath it -- these are separate problems.
        uart = UART(uart_id, baudrate=256000, bits=8, parity=None, stop=1,
                    tx=Pin(tx), rx=Pin(rx), rxbuf=1024)
        self.sensor = ld2450.LD2450(uart)
        self.topic = topic
        self.period_ms = period_ms
        self.next_ms = 0
 
 
    def tick(self, t, node):
        # The radar streams at 10 Hz. Publishing every frame at qos=1 means
        # blocking on a PUBACK ten times a second, which stalls the whole
        # loop on a marginal link. Rate-limit to 5 Hz and send fire-and-
        # forget: position is a live stream, not state worth retaining --
        # a retained target list is stale the instant it is written, and
        # would be replayed to the host on every reconnect as if current.
        #
        # This decimation is clean, not lossy-at-random: ld2450.read_frame()
        # drains everything buffered and returns the NEWEST complete frame.
        # But it does halve the sampling of a Doorway crossing line to 5 Hz,
        # which sets the fastest walk speed that can be reliably caught (S5.5).
        if time.ticks_diff(time.ticks_ms(), self.next_ms) < 0:
            return
        self.next_ms = time.ticks_add(time.ticks_ms(), self.period_ms)
 
        try:
            targets = self.sensor.read_frame()
        except OSError as e:
            print('mmwave: read failed', e)
            return
        if targets is not None:
            node.publish(self.topic, {'targets': targets, 'ts': t},
                         retain=False, qos=0)
 
 
 
 
def build(cls, *args, **kwargs):
    """Construct one channel; on failure log it and return None.
 
 
    Every dead-node fault during bring-up (wrong pinout, wrong ENS160
    address) threw during construction and took the whole node with it.
    A channel that cannot come up is now simply absent.
 
    Catches Exception, not OSError: UART() raises ValueError on an invalid
    pin, so a radar wiring mistake would otherwise still kill the node --
    the exact failure mode this wrapper exists to prevent.
 
    LIMIT, learned in V3.4: this only catches faults that RAISE. A radar on
    the wrong-but-valid pins (GPIO20/21) constructs fine and then never
    yields a frame. 'channels up' listing a channel is not evidence that
    channel works -- only traffic on its topic is.
    """
    try:
        return cls(*args, **kwargs)
    except Exception as e:
        print('%s: init failed, channel disabled (%s)' % (cls.name, e))
        return None
 
 
 
 
def _escape_hatch(seconds=3):
    """Hold BOOT (GPIO9) during the first N seconds after reset to skip main().
 
    Do NOT hold BOOT through the reset itself -- that enters the ROM
    bootloader, which is the more destructive recovery path.
 
    This exists because main.py auto-runs at boot and main() arms a WDT that
    cannot be disarmed once constructed and is NOT cleared by a soft reset.
    Without this window there is no reliable moment for mpremote to copy a
    fixed file onto a node running bad firmware, and the only way back is a
    full erase-flash. V3.4 bring-up lost an evening to exactly that.
    """
    btn = Pin(9, Pin.IN, Pin.PULL_UP)
    print('escape window: hold BOOT for %ds to stay in the REPL' % seconds)
    t0 = time.ticks_ms()
    while time.ticks_diff(time.ticks_ms(), t0) < seconds * 1000:
        if btn.value() == 0:
            print('BOOT held -- main() skipped, REPL is yours')
            return True
        time.sleep_ms(20)
    return False
 
 
 
 
def main():
    node = Node(
        node_id=config.NODE_ID,
        broker=config.BROKER,       # Raspberry Pi, Mosquitto
        ssid=config.SSID,
        psk=config.PSK,
    )
 
    # Armed before the first connect attempt, and handed to the node so
    # every blocking wait inside connect/reconnect keeps it fed.
    wdt = WDT(timeout=30_000)
    node.wdt = wdt
 
    node.connect_forever()
 
 
    i2c = I2C(0, scl=Pin(6), sda=Pin(5), freq=100_000)
    print('i2c scan:', [hex(a) for a in i2c.scan()])
 
 
    # th is built first and kept as a named reference because IAQChannel needs
    # it for gas compensation (S7.4): a dead SHT30 -> th is None -> IAQ disabled.
    th = build(TempHumChannel, i2c, b'homecontrol/ground/hall/th')
    channels = [
        build(LightChannel, i2c, b'homecontrol/ground/hall/light'),
        th,
        build(IAQChannel, i2c, b'homecontrol/ground/hall/iaq',
              th_channel=th) if th else None,
        # Radar is independent -- no cross-channel feed -- so it goes straight
        # in. Config A (one radar): UART1, tx=GPIO4, rx=GPIO3. S5.5/S5.6.
        #
        # NOT GPIO20/21. Those are UART0 console pins on the ESP32-C3-Zero
        # (Waveshare pinout, pins 17/18) -- a radar wired there streams into
        # the REPL's stdin. Bench-verified V3.4. Also avoid GPIO10 (onboard
        # WS2812 DIN), GPIO18/19 (USB D-/D+), GPIO2/8/9 (strapping).
        build(RadarChannel, 1, 4, 3, b'homecontrol/ground/hall/mmwave'),
        #
        # Config B (two radars on one node) is UNRESOLVED as of V3.4, not
        # merely uncommented. It needs UART0 for the second radar, and UART0
        # did not work on this firmware when tested on the bench -- mechanism
        # not yet established (console owns the pins? the controller? both?).
        # GPIO3/4 are in any case now taken by the presence radar above.
        # Resolve before committing the two-radar enclosure geometry in S3.7:
        #   (a) custom firmware with the IDF console on USB-Serial/JTAG only,
        #   (b) one radar per node, presence and gateway in separate boxes.
        #   build(RadarChannel, 0, ?, ?, b'homecontrol/ground/<room>/mmwave/1'),
    ]
    channels = [c for c in channels if c is not None]
    print('channels up:', [c.name for c in channels])
 
 
    while True:
        node.feed()
        t = time.time()
        try:
            for ch in channels:
                ch.tick(t, node)
        except Exception as e:
            # Exception, not OSError: a publish into a torn-down client can
            # raise AttributeError, which OSError alone would let through
            # and kill the node.
            print('publish failed, reconnecting:', e)
            node.reconnect()
        time.sleep_ms(200)
 
 
 
 
if not _escape_hatch():
    main()
 
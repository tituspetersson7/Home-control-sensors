# net_test.py  —  run: mpremote connect /dev/ttyACM0 run net_test.py
# Needs config.py on the device (copy of config.example.py with real values).
import time, network, socket

import config
SSID   = config.SSID
PSK    = config.PSK
BROKER = config.BROKER
PORT   = 1883

w = network.WLAN(network.STA_IF)
w.active(True)
if not w.isconnected():
    print('connecting to', SSID)
    w.connect(SSID, PSK)
    t0 = time.ticks_ms()
    while not w.isconnected():
        if time.ticks_diff(time.ticks_ms(), t0) > 15000:
            print('WIFI FAIL  status =', w.status())
            raise SystemExit
        time.sleep_ms(200)
print('WIFI OK')
print('  ifconfig =', w.ifconfig())
print('  rssi     =', w.status('rssi'))

print('TCP ->', BROKER, PORT)
try:
    addr = socket.getaddrinfo(BROKER, PORT)[0][-1]
    s = socket.socket(); s.settimeout(6)
    t0 = time.ticks_ms(); s.connect(addr)
    print('  TCP OK in', time.ticks_diff(time.ticks_ms(), t0), 'ms')
    s.close()
except OSError as e:
    print('  TCP FAIL errno =', e.args[0], '-', e)

try:
    import umqtt.simple
    print('umqtt.simple OK')
except ImportError:
    print('umqtt.simple MISSING')

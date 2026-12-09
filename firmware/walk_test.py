# walk_test.py -- run: python -m mpremote connect COM9 run walk_test.py
from machine import UART, Pin
import time

u = UART(1, baudrate=256000, tx=Pin(4), rx=Pin(3), rxbuf=1024)

def decode(b):
    """One 8-byte target slot -> (x_mm, y_mm, speed_cm_s) or None."""
    if b == b'\x00' * 8:
        return None
    xr = b[0] | b[1] << 8
    yr = b[2] | b[3] << 8
    sr = b[4] | b[5] << 8
    x = (xr - 0x8000) if xr & 0x8000 else -xr
    y = (yr - 0x8000) if yr & 0x8000 else -yr
    s = (sr - 0x8000) if sr & 0x8000 else -sr
    return x, y, s

u.read()
t0 = time.ticks_ms()
buf = b''
while time.ticks_diff(time.ticks_ms(), t0) < 20000:
    chunk = u.read()
    if chunk:
        buf += chunk
    i = buf.find(b'\xaa\xff\x03\x00')
    while i >= 0 and len(buf) >= i + 30:
        f = buf[i:i + 30]
        buf = buf[i + 30:]
        if f[28:30] == b'\x55\xcc':
            ts = [decode(f[4 + 8 * n:12 + 8 * n]) for n in range(3)]
            print(' | '.join('---' if t is None
                             else '%+5d,%+5d %+4d' % t for t in ts))
        i = buf.find(b'\xaa\xff\x03\x00')
    time.sleep_ms(50)
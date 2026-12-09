"""radartest.py -- LD2450 UART bring-up test.

Standalone. Does not touch main.py, wifi, MQTT, or any I2C sensor.
No watchdog is created, so the REPL stays usable throughout.

Copy to the board, then run it:

    mpremote connect /dev/ttyACM0 cp radartest.py :
    mpremote connect /dev/ttyACM0 run radartest.py

(If main.py is running and holding the port, Ctrl-C out of the REPL first.)

Prints a verdict telling you exactly which layer is broken.
"""

from machine import UART, Pin
import time

# Config A per S5.5/S5.6: presence radar on UART1.
# Data lines CROSS: ESP32 TX -> radar RX, radar TX -> ESP32 RX.
TX = 21          # ESP32 TX  -> radar RX
RX = 20          # ESP32 RX  <- radar TX
BAUD = 256000    # LD2450 factory default


def test(baud=BAUD, tx=TX, rx=RX, seconds=3):
    print()
    print('=== LD2450 UART TEST ===')
    print('uart1  tx=GPIO%d  rx=GPIO%d  baud=%d' % (tx, rx, baud))

    u = UART(1, baudrate=baud, bits=8, parity=None, stop=1,
             tx=Pin(tx), rx=Pin(rx))
    time.sleep(1)

    # Drain anything already sitting in the FIFO from before we opened it,
    # so the capture below reflects the live stream and not stale bytes.
    if u.any():
        u.read(u.any())

    buf = bytearray()
    t0 = time.ticks_ms()
    while time.ticks_diff(time.ticks_ms(), t0) < seconds * 1000:
        n = u.any()
        if n:
            buf.extend(u.read(n))
        time.sleep_ms(20)

    n = len(buf)
    print('captured %d bytes in %d s' % (n, seconds))

    if n == 0:
        print()
        print('VERDICT: NO BYTES AT ALL.')
        print('  The ESP32 hears nothing on GPIO%d. One of:' % rx)
        print('   1. Radar not powered -- it needs 5V (VBUS), NOT 3V3.')
        print('   2. Radar TX not connected to ESP32 GPIO%d.' % rx)
        print('      TX-to-TX is the classic error; the lines must CROSS.')
        print('   3. No common ground between radar and ESP32.')
        print('   4. Dead or miswired radar module.')
        return False

    print('first 60 bytes:')
    print(' '.join('%02X' % b for b in buf[:60]))

    hdr = bytes(buf).count(b'\xAA\xFF\x03\x00')
    print('frame header AA FF 03 00 seen %d times' % hdr)

    print()
    if hdr:
        print('VERDICT: RADAR IS STREAMING CORRECTLY.')
        print('  Wiring and baud are good. Expected ~%d frames, got %d.'
              % (10 * seconds, hdr))
        print('  If main.py still publishes nothing, the fault is in')
        print('  ld2450.py or RadarChannel, not the hardware.')
        return True

    print('VERDICT: BYTES ARRIVING, BUT NO VALID FRAME HEADER.')
    print('  The wire is fine -- this is a framing/baud mismatch.')
    print('  Almost always the wrong baud rate. Try:')
    print('     import radartest; radartest.sweep()')
    return False


def sweep():
    """Try every plausible baud rate and report which one frames correctly.

    Use when test() says bytes are arriving but no header is found -- rather
    than guessing one rate at a time, this walks the list in one pass.
    """
    for baud in (256000, 115200, 921600, 57600, 9600):
        print()
        print('---------- trying %d ----------' % baud)
        try:
            if test(baud=baud, seconds=2):
                print()
                print('>>> WORKING BAUD RATE: %d' % baud)
                print('>>> set this in RadarChannel in main.py')
                return baud
        except Exception as e:
            print('  failed at %d: %s' % (baud, e))
    print()
    print('No baud rate produced valid frames.')
    print('If bytes arrived at every rate, suspect a floating RX pin.')
    return None


test()
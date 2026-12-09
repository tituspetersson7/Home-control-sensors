"""ld2450.py -- node-side driver for the HLK-LD2450 24 GHz FMCW radar.


Home Control sensor node. Copied to the node as :lib/ld2450.py (see master
design doc S3.8); consumed by the node's RadarChannel (S5.6/S8.1). Produces the
raw per-frame target list that the host-side RadarSensor.ingest() filters,
associates and interprets (S5.7/S5.8). The driver does NOT filter, associate,
or interpret -- it only frames the UART stream and decodes coordinates.


TARGET DATA FRAME (streamed at ~10 Hz, 256000 baud 8N1):
    AA FF 03 00 | target0 (8) | target1 (8) | target2 (8) | 55 CC
    = 4 header + 24 payload + 2 tail = 30 bytes.
Each 8-byte target slot:
    x  (int16, mm)   y (int16, mm)   speed (int16, cm/s)   resolution (uint16, mm)
An unused slot is 8 zero bytes.


DECODE TRAP (the one thing that goes silently wrong -- master doc S5.6):
    x, y and speed are INVERTED SIGN-MAGNITUDE, not two's complement.
    bit15 == 1 -> positive ; bit15 == 0 -> negative ; bits0..14 -> magnitude.
    Read as a plain signed int16 you get plausible-but-wrong, direction-
    dependent values. _decode16() below is the correct decode; verify it once
    against a known two-way walk-through (this also validates the Doorway a/b
    sign in the host, the second of the two stacked conventions -- S5.6/S5.8).


CONVENTIONS (numeric decode per datasheet; physical direction NOT datasheet-
fixed -- confirm on the bench, S5.6):
    x     : millimetres, + right of boresight / - left  (to confirm)
    y     : millimetres, forward range from the module (always > 0 for a target)
    speed : cm/s, + receding / - approaching  (to confirm)
    res   : millimetres, distance-resolution field (unsigned)


The "id" in each dict is only the frame SLOT INDEX (0..2) -- it is not a stable
identity across frames. Persistent IDs are assigned host-side by
RadarSensor's nearest-neighbour association (S5.8).
"""




class LD2450:
    HEADER = b"\xAA\xFF\x03\x00"
    TAIL = b"\x55\xCC"
    MAX_TARGETS = 3
    FRAME_LEN = 4 + 8 * MAX_TARGETS + 2   # 30


    def __init__(self, uart, max_buf=512):
        """uart: an already-configured machine.UART (256000, 8N1).
        max_buf: hard cap on the internal byte buffer; oldest bytes are dropped
                 past it so a wedged link can never grow memory without bound."""
        self.uart = uart
        self._buf = bytearray()
        self._max_buf = max_buf


    # ---- public API -------------------------------------------------------
    def read_frame(self):
        """Consume buffered UART bytes; return the NEWEST complete frame's
        targets, or None if no complete frame has arrived since the last call.


        Returns:
            None           -- no complete frame this call (nothing to publish)
            []             -- a valid frame reporting zero targets (room clear)
            [dict, ...]    -- up to MAX_TARGETS active-target dicts
        """
        self._fill()
        buf = bytes(self._buf)
        n = len(buf)
        latest = None
        pos = 0
        while True:
            idx = buf.find(self.HEADER, pos)
            if idx < 0:
                # No header. Keep only a short tail in case a header straddles
                # the boundary between this read and the next.
                keep = n - 3
                if keep > pos:
                    pos = keep
                break
            if n - idx < self.FRAME_LEN:
                # Header seen but the frame hasn't fully arrived yet. Drop any
                # leading garbage, keep the partial frame for the next call.
                pos = idx
                break
            frame = buf[idx:idx + self.FRAME_LEN]
            if frame[-2:] == self.TAIL:
                latest = self._parse(frame)
                pos = idx + self.FRAME_LEN
            else:
                pos = idx + 4
        if pos:
            self._buf = bytearray(buf[pos:])
        return latest


    # ---- internals --------------------------------------------------------
    def _fill(self):
        n = self.uart.any()
        if n:
            chunk = self.uart.read(n)
            if chunk:
                self._buf.extend(chunk)
                if len(self._buf) > self._max_buf:
                    self._buf = bytearray(self._buf[-self._max_buf:])  # keep only the freshest bytes


    @staticmethod
    def _decode16(lo, hi):
        # Inverted sign-magnitude -- see DECODE TRAP in the module docstring.
        raw = lo | (hi << 8)
        mag = raw & 0x7FFF
        return mag if (raw & 0x8000) else -mag


    def _parse(self, frame):
        body = frame[4:4 + 8 * self.MAX_TARGETS]    # 24 bytes
        targets = []
        for slot in range(self.MAX_TARGETS):
            o = slot * 8
            b = body[o:o + 8]
            if not any(b):                          # all-zero slot = no target
                continue
            targets.append({
                "id": slot,                         # provisional; host re-IDs
                "x": self._decode16(b[0], b[1]),    # mm, +right / -left
                "y": self._decode16(b[2], b[3]),    # mm, forward range
                "speed": self._decode16(b[4], b[5]),# cm/s, +receding / -approaching
                "res": b[6] | (b[7] << 8),          # mm, unsigned
            })
        return targets


    # ---- optional: configuration commands (bring-up / one-time setup) ------
    # NOTE: these are NOT in the HLK-LD2450 *instruction manual*; that document
    # covers only the reporting protocol. Command WORDS below are from the HLK
    # family convention and must be VERIFIED against the LD2450 serial-protocol
    # doc before relying on them. The module streams multi-target data by
    # default (plug-and-play), so the runtime path never needs these.
    #   Command frame: FD FC FB FA | uint16-LE payload length | payload | 04 03 02 01
    CMD_HEADER = b"\xFD\xFC\xFB\xFA"
    CMD_TAIL = b"\x04\x03\x02\x01"


    def _send_command(self, word, value=b""):
        payload = bytes((word & 0xFF, (word >> 8) & 0xFF)) + value
        n = len(payload)
        self.uart.write(self.CMD_HEADER
                        + bytes((n & 0xFF, (n >> 8) & 0xFF))
                        + payload + self.CMD_TAIL)
        # ACK frames are echoed back on the same UART; read/parse them if you
        # need confirmation. Omitted here to keep the runtime path pure.


    def enable_config(self):
        self._send_command(0x00FF, b"\x01\x00")


    def end_config(self):
        self._send_command(0x00FE)


    def set_multi_target(self):
        self.enable_config(); self._send_command(0x0090); self.end_config()


    def set_single_target(self):
        self.enable_config(); self._send_command(0x0080); self.end_config()




def dump(uart, count=240):
    """Bring-up step 1 (S5.6): print raw bytes as hex before any parsing, to
    prove power / wiring / baud. Look for the AA FF 03 00 header repeating every
    30 bytes. Call from the REPL with the UART already open."""
    seen = 0
    row = 0
    while seen < count:
        n = uart.any()
        if n:
            for byte in uart.read(n):
                print("%02X" % byte, end=" ")
                seen += 1
                row += 1
                if row == 30:           # one frame per line if synced
                    print()
                    row = 0
    print()


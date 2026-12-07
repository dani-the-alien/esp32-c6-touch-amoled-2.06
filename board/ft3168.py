# FT3168 capacitive touch driver for the ESP32-C6-Touch-AMOLED-2.06.
#
# Pure MicroPython over I2C, like the PMIC driver -- no custom firmware needed.
#
# Two behaviours that will waste your afternoon, both measured on hardware:
#
# 1. The controller does NOT acknowledge on I2C after a plain power-up. A fresh scan finds five
#    devices and 0x38 is not among them. Pulsing its reset line brings it onto the bus, so
#    Touch() does that in its constructor.
#
# 2. It then stops acknowledging for ~6 ms roughly every 13.7 s, forever. Over 22,802 polls in
#    120 s, 7 reads failed (0.03%), every outage 5-6 ms. This is not sleep and polling does not
#    prevent it: it is intrinsic housekeeping. The documented AUTO_CLB register (0xA0) is
#    read-only here, so it cannot be turned off. Espressif's own esp_lcd_touch_ft5x06 simply
#    lets the failed read propagate and loses that sample; this driver retries instead.

import time

from micropython import const

import machine

ADDR = const(0x38)

PIN_SCL = const(7)
PIN_SDA = const(8)
PIN_RESET = const(10)
PIN_INT = const(15)

_REG_NUM_POINTS = const(0x02)
_REG_P1 = const(0x03)
_REG_CHIP_ID = const(0xA3)
_REG_VENDOR_ID = const(0xA8)
_REG_THRESHOLD = const(0x80)
_REG_REPORT_RATE = const(0x88)

CHIP_ID = const(0x64)
VENDOR_ID = const(0x11)

# Top two bits of the X-high byte. 3 means "nothing here", which is what empty slots report.
EVENT_DOWN = const(0)
EVENT_UP = const(1)
EVENT_CONTACT = const(2)
EVENT_NONE = const(3)

EVENT_NAMES = {EVENT_DOWN: "down", EVENT_UP: "up", EVENT_CONTACT: "contact", EVENT_NONE: "none"}

WIDTH = const(410)
HEIGHT = const(502)

# The register map has room for two points and this driver parses both, but on this board the
# controller has never once reported npoints > 1. With two fingers held well apart (measured
# 234 px, about 20 mm on a 35 mm panel) it reports ONE point and alternates between them,
# roughly every 100-200 ms. That is self-capacitance behaviour: it senses both contacts but
# cannot resolve them as a pair.
#
# The hazard: a naive drag handler sees a single finger teleporting back and forth across the
# screen. Treat this as a single-touch panel. See `settled()` for a guard.
MAX_POINTS = const(2)


class Touch:
    def __init__(self, i2c=None, addr=ADDR, reset=True):
        self.i2c = i2c or machine.I2C(0, scl=machine.Pin(PIN_SCL), sda=machine.Pin(PIN_SDA),
                                      freq=400_000)
        self.addr = addr
        self.int_pin = machine.Pin(PIN_INT, machine.Pin.IN, machine.Pin.PULL_UP)
        if reset:
            self.reset()
        cid = self._r8(_REG_CHIP_ID)
        if cid != CHIP_ID:
            raise OSError("no FT3168 at 0x%02x (chip id 0x%02x)" % (addr, cid))

    def reset(self):
        """Pulse the reset line. Without this the controller does not answer on I2C at all."""
        rst = machine.Pin(PIN_RESET, machine.Pin.OUT)
        rst.value(0)
        time.sleep_ms(20)
        rst.value(1)
        time.sleep_ms(200)

    def _read(self, reg, n, retries=3):
        """Read with retries, to ride out the periodic ~6 ms unresponsive window."""
        for attempt in range(retries):
            try:
                return self.i2c.readfrom_mem(self.addr, reg, n)
            except OSError:
                if attempt == retries - 1:
                    raise
                time.sleep_ms(4)
        return None  # unreachable

    def _r8(self, reg):
        return self._read(reg, 1)[0]

    def touches(self):
        """All current contacts as a list of (x, y, event, point_id).

        Reads the point registers in one burst: polling them separately can straddle a report
        and mix coordinates from two different samples."""
        n = self._r8(_REG_NUM_POINTS) & 0x0F
        if n == 0 or n > MAX_POINTS:
            return []
        data = self._read(_REG_P1, 6 * n)
        out = []
        for i in range(n):
            b = data[i * 6:i * 6 + 6]
            event = b[0] >> 6
            if event == EVENT_NONE:
                continue
            x = ((b[0] & 0x0F) << 8) | b[1]
            y = ((b[2] & 0x0F) << 8) | b[3]
            pid = b[2] >> 4
            out.append((x, y, event, pid))
        return out

    def read(self):
        """First contact as (x, y), or None. The convenience call for simple UIs."""
        t = self.touches()
        return (t[0][0], t[0][1]) if t else None

    def settled(self, samples=3, tolerance=20, interval_ms=20):
        """A position only after it holds still, or None.

        Guards against the alternating-contact behaviour above: with two fingers down the
        controller flips between them, so a single read() can land on either. Requiring
        consecutive agreeing samples rejects that, at the cost of ~60 ms of latency."""
        first = self.read()
        if first is None:
            return None
        for _ in range(samples - 1):
            time.sleep_ms(interval_ms)
            nxt = self.read()
            if nxt is None:
                return None
            if abs(nxt[0] - first[0]) > tolerance or abs(nxt[1] - first[1]) > tolerance:
                return None
        return first

    def touched(self):
        """True while a finger is down. The INT line is active-low and is cheaper to poll than
        an I2C transaction, so it is the first check."""
        return self.int_pin.value() == 0

    @property
    def threshold(self):
        return self._r8(_REG_THRESHOLD)

    @property
    def report_rate(self):
        return self._r8(_REG_REPORT_RATE)

    def info(self):
        return "FT3168 chip 0x%02X vendor 0x%02X threshold %d rate %d" % (
            self._r8(_REG_CHIP_ID), self._r8(_REG_VENDOR_ID),
            self.threshold, self.report_rate)


def connect():
    return Touch()

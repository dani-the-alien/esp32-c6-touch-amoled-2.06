# Bring-up check for the ESP32-C6-Touch-AMOLED-2.06 under MicroPython.
#
# Headless bring-up: deliberately touches nothing that needs the display, so it also works on a
# plain upstream MicroPython build with no `amoled` module. (With this repo's custom firmware the
# screen IS available -- see board/display_test.py.)
#
# The expected I2C addresses below were guesses when this was written; the scan has since been
# run and found six devices: 0x18, 0x34 (AXP2101, confirmed), 0x38, 0x40, 0x51, 0x6B.
#
# Run over the wire, not as main.py, until it has passed once:
#   tools/venv/bin/mpremote connect /dev/ttyACM0 run board/selftest.py

import gc
import time

import machine

I2C_SCL = 7
I2C_SDA = 8
BOOT_BUTTON = 9  # from the schematic (net BOOT / Key1); the wiki's "GPIO0" is wrong

# The six devices actually found on this bus by a real scan. Listing both the primary and the
# alternate address of a chip would make the "no answer" line below always report a false
# absence, so each chip appears once, at the address it really answers on.
EXPECTED = {
    0x18: "ES8311 audio codec (probable)",
    0x34: "AXP2101 PMIC",
    0x38: "FT3168 touch",
    0x40: "ES7210 mic ADC (probable)",
    0x51: "PCF85063 RTC",
    0x6B: "QMI8658 IMU",
}


TOUCH_RESET = 10


def reset_touch():
    """The FT3168 does not acknowledge on I2C after a plain power-up: a fresh scan finds five
    devices, not six. Pulsing its reset line brings it onto the bus. Verified on hardware."""
    rst = machine.Pin(TOUCH_RESET, machine.Pin.OUT)
    rst.value(0)
    time.sleep_ms(20)
    rst.value(1)
    time.sleep_ms(150)


def scan_i2c():
    print("--- I2C scan on scl=%d sda=%d" % (I2C_SCL, I2C_SDA))
    i2c = machine.I2C(0, scl=machine.Pin(I2C_SCL), sda=machine.Pin(I2C_SDA), freq=100_000)
    before = i2c.scan()
    reset_touch()
    found = i2c.scan()
    if 0x38 in found and 0x38 not in before:
        print("  (0x38 appeared only after pulsing the touch reset line)")
    if not found:
        print("  NOTHING FOUND.")
        print("  Check wiring/pins first. The PMIC is NOT the likely cause: on this board the")
        print("  rails come up on chip defaults with no configuration (see notes/).")
        return i2c, found
    for addr in found:
        print("  0x%02x  %s" % (addr, EXPECTED.get(addr, "unidentified")))
    missing = [n for a, n in EXPECTED.items() if a not in found]
    if missing:
        print("  (no answer at the usual address for: %s)" % ", ".join(sorted(set(missing))))
    return i2c, found


def check_ble():
    """Measure what the BLE stack costs. Measured at about 29 KB on this board; with 512 KB of
    SRAM and no PSRAM, that is a real fraction of the heap and decides how ambitious a headless
    project can be."""
    print("--- BLE")
    gc.collect()
    before = gc.mem_free()
    try:
        import bluetooth
    except ImportError:
        print("  no bluetooth module — this firmware was built without BLE")
        return
    ble = bluetooth.BLE()
    ble.active(True)
    gc.collect()
    after = gc.mem_free()
    print("  up, mac=%s" % (bytes(ble.config("mac")[1]).hex(":"),))
    print("  heap: %d -> %d free (stack cost ~%d bytes)" % (before, after, before - after))
    ble.active(False)


def check_memory():
    gc.collect()
    print("--- memory")
    print("  free heap: %d bytes" % gc.mem_free())
    print("  a full 410x502 RGB565 framebuffer would need 411640 bytes — it never fits.")


def check_button():
    print("--- BOOT button (GPIO%d, active low)" % BOOT_BUTTON)
    pin = machine.Pin(BOOT_BUTTON, machine.Pin.IN, machine.Pin.PULL_UP)
    print("  reads %d right now (0 = pressed). Hold it and re-run to confirm it changes." % pin.value())


def main():
    print("ESP32-C6-Touch-AMOLED-2.06 bring-up")
    print("freq: %d MHz" % (machine.freq() // 1_000_000))
    check_memory()
    scan_i2c()
    check_button()
    check_ble()
    print("--- done")


if __name__ == "__main__":
    main()

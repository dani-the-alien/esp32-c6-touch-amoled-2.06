# First-light test for the `amoled` display module.
#
# Its pieces were each run by hand on board B 2026-11-29 and work; this script as a whole has
# not been run end to end.
#
# Needs firmware/micropython-amoled-*.bin; the stock MicroPython build has no `amoled` module.
#   tools/venv/bin/mpremote connect /dev/ttyACM0 run board/display_test.py

import gc
import time

import framebuf

import amoled

# One full frame is 402 KB against 512 KB of SRAM, so drawing happens in horizontal bands.
# 40 rows is 32 KB, which leaves the heap room to breathe.
BAND_ROWS = 40

# The panel is a rounded rectangle, corner radius ~115 px measured. A square corner only becomes
# solid about 34 px in, so this inset keeps content clear of all four corners with margin.
# See notes/hardware-notes.md.
SAFE_INSET = 48

RED = amoled.color565(255, 0, 0)
GREEN = amoled.color565(0, 255, 0)
BLUE = amoled.color565(0, 0, 255)
WHITE = amoled.color565(255, 255, 255)
BLACK = amoled.color565(0, 0, 0)


def new_band(rows=BAND_ROWS):
    """A framebuf the full width of the panel and `rows` tall, drawable with the usual
    FrameBuffer methods. Colours must come from amoled.color565: framebuf stores RGB565 in
    little-endian order and the panel wants the high byte first, so color565 pre-swaps."""
    buf = bytearray(amoled.WIDTH * rows * 2)
    fb = framebuf.FrameBuffer(buf, amoled.WIDTH, rows, framebuf.RGB565)
    return buf, fb


def test_fill(d):
    print("--- fill: three colours, whole screen")
    for name, colour in (("red", RED), ("green", GREEN), ("blue", BLUE)):
        t = time.ticks_ms()
        d.fill(colour)
        print("  %-5s %d ms" % (name, time.ticks_diff(time.ticks_ms(), t)))
        time.sleep(1)


def test_bands(d):
    print("--- bands: gradient down the screen")
    buf, fb = new_band()
    t = time.ticks_ms()
    y = 0
    while y < amoled.HEIGHT:
        rows = min(BAND_ROWS, amoled.HEIGHT - y)
        rows &= ~1  # blit regions must be even-aligned in both axes
        if rows == 0:
            break
        level = int(255 * y / amoled.HEIGHT)
        fb.fill(amoled.color565(level, 0, 255 - level))
        d.blit(buf, 0, y, amoled.WIDTH, rows)
        y += rows
    print("  whole screen in bands: %d ms" % time.ticks_diff(time.ticks_ms(), t))


def test_text(d):
    """Note the band is the full panel width, so blitting it repaints everything either side of
    the text too. Keep text inside SAFE_INSET or the corners will clip it."""
    print("--- text and shapes")
    d.fill(BLACK)
    buf, fb = new_band(64)
    fb.fill(BLACK)
    fb.text("hello watch", SAFE_INSET, 10, WHITE)
    fb.text("410 x 502 AMOLED", SAFE_INSET, 26, GREEN)
    fb.rect(SAFE_INSET, 4, amoled.WIDTH - 2 * SAFE_INSET, 56, RED)
    d.blit(buf, 0, 200, amoled.WIDTH, 64)


def test_brightness(d):
    """WRDISBV on this panel is 8-bit: 0..255, one parameter byte."""
    print("--- brightness ramp")
    for level in (32, 128, 255, 128):
        d.brightness(level)
        time.sleep(0.4)


def main():
    gc.collect()
    print("free heap before display init: %d" % gc.mem_free())
    d = amoled.Display(max_rows=64, brightness=200)
    gc.collect()
    print("free heap after  display init: %d" % gc.mem_free())

    test_fill(d)
    test_bands(d)
    test_text(d)
    test_brightness(d)
    print("--- done; display left on")


if __name__ == "__main__":
    main()

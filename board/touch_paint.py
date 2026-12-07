# Draw on the watch with your finger. The smallest thing that proves display + touch work
# together, and a reasonable first program to read if you are learning this board.
#
#   tools/venv/bin/mpremote connect /dev/ttyACM0 run board/touch_paint.py
#
# Tap the bar near the top to clear and change colour.

import time

import framebuf

import amoled
import ft3168

# The panel is a rounded rectangle (radius ~115 px). Content must stay this far from EVERY
# edge, including the top -- a full-width bar at y=0 gets its ends eaten by the corner arc,
# which is easy to do by accident and looks like a text-rendering bug rather than geometry.
SAFE = 48

BAR_Y = SAFE + 8        # inside the safe area, not hard against the top
BAR_H = 56
CANVAS_TOP = BAR_Y + BAR_H + 8

# Sized to a fingertip, not to the pixel grid: a fingertip covers ~80 px of this panel, so an
# 8 px dot is invisible underneath it while you draw.
BRUSH = 20

COLOURS = (
    amoled.color565(255, 60, 60),
    amoled.color565(60, 255, 120),
    amoled.color565(80, 150, 255),
    amoled.color565(255, 220, 0),
)


def draw_bar(d, idx):
    buf = bytearray(amoled.WIDTH * BAR_H * 2)
    fb = framebuf.FrameBuffer(buf, amoled.WIDTH, BAR_H, framebuf.RGB565)
    fb.fill(amoled.color565(0, 0, 0))
    fb.fill_rect(SAFE, 4, amoled.WIDTH - 2 * SAFE, BAR_H - 8, amoled.color565(40, 40, 48))
    fb.text("CLEAR", SAFE + 12, 22, amoled.color565(255, 255, 255))
    fb.fill_rect(amoled.WIDTH - SAFE - 36, 14, 24, 24, COLOURS[idx])
    d.blit(buf, 0, BAR_Y, amoled.WIDTH, BAR_H)


def clamp(v, lo, hi):
    return lo if v < lo else (hi if v > hi else v)


def dab(d, x, y, colour):
    """One brush mark, clamped into the safe canvas and even-aligned for the panel."""
    bx = clamp(x - BRUSH // 2, SAFE, amoled.WIDTH - SAFE - BRUSH) & ~1
    by = clamp(y - BRUSH // 2, CANVAS_TOP, amoled.HEIGHT - SAFE - BRUSH) & ~1
    d.fill_rect(bx, by, BRUSH, BRUSH, colour)


def stroke(d, a, b, colour):
    """Join two samples, so a fast drag leaves a line rather than a dotted trail."""
    steps = max(abs(b[0] - a[0]), abs(b[1] - a[1])) // (BRUSH // 3) + 1
    for i in range(steps + 1):
        dab(d, a[0] + (b[0] - a[0]) * i // steps,
            a[1] + (b[1] - a[1]) * i // steps, colour)


def main(run_seconds=0):
    d = amoled.Display(brightness=220)
    t = ft3168.connect()
    colour = 0
    d.fill(amoled.color565(0, 0, 0))
    draw_bar(d, colour)
    last = None
    t0 = time.ticks_ms()

    while run_seconds == 0 or time.ticks_diff(time.ticks_ms(), t0) < run_seconds * 1000:
        try:
            p = t.read()
        except OSError:
            continue  # the controller's periodic ~6 ms unresponsive window
        if p is None:
            last = None
            time.sleep_ms(8)
            continue
        x, y = p
        if BAR_Y <= y < BAR_Y + BAR_H:
            colour = (colour + 1) % len(COLOURS)
            d.fill(amoled.color565(0, 0, 0))
            draw_bar(d, colour)
            while t.read() is not None:   # one tap, one action
                time.sleep_ms(20)
            last = None
            continue
        if y < CANVAS_TOP:
            continue
        if last is None:
            dab(d, x, y, COLOURS[colour])
        else:
            stroke(d, last, (x, y), COLOURS[colour])
        last = (x, y)


if __name__ == "__main__":
    main()

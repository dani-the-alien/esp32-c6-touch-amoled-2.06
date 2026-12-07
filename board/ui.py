# Opt-in checked drawing for the ESP32-C6-Touch-AMOLED-2.06.
#
# The panel addresses a rectangle but the glass is a rounded rectangle, so content drawn near a
# corner is written correctly and simply never seen. That failure does not look like geometry --
# a clipped label reads as a font or layout bug -- so it sends you looking in the wrong place.
#
# This module checks element boxes in SCREEN coordinates and tells you. It is opt-in: use
# ui.Band instead of a bare framebuf and you get the checks; nothing else changes behaviour.
#
#   import ui
#   ui.policy("raise")                      # off | warn | raise, default warn
#   b = ui.Band(d, y=160, rows=64)
#   b.text("hello", 56, 8, ui.WHITE)
#   b.blit()
#
# Deliberately NOT enforced in the display driver: a full-screen fill legitimately covers the
# corners, so a blanket rule would break the most ordinary operation there is. And a blit is the
# wrong granularity anyway -- text is drawn into a full-width band, so checking the blit flags
# the band (fine) while missing the label (not fine). Elements are the right unit.

import framebuf

import amoled
import panel

OFF = "off"
WARN = "warn"
RAISE = "raise"

_policy = WARN

FONT_W = 8
FONT_H = 8

WHITE = amoled.color565(255, 255, 255)
BLACK = amoled.color565(0, 0, 0)
RED = amoled.color565(255, 60, 60)
GREEN = amoled.color565(0, 255, 120)
BLUE = amoled.color565(80, 150, 255)


def policy(mode=None):
    """Get or set the checking policy. Default WARN: a watch face that refuses to render is
    worse than one slightly clipped, so RAISE is for development."""
    global _policy
    if mode is not None:
        if mode not in (OFF, WARN, RAISE):
            raise ValueError("policy must be off, warn or raise")
        _policy = mode
    return _policy


def check(x, y, w, h, what="element"):
    """Verify a screen-space box is entirely on the glass. Returns True if it is."""
    if _policy == OFF:
        return True
    if panel.rect_visible(x, y, w, h):
        return True
    lo, hi = panel.visible_x_range(y)
    msg = ("%s at (%d,%d) %dx%d is off the glass; visible x on row %d is %d..%d"
           % (what, x, y, w, h, y, lo, hi))
    if _policy == RAISE:
        raise panel.OffScreen(msg)
    print("ui: " + msg)
    return False


class Band:
    """A full-width horizontal strip of the screen, drawn into and then blitted.

    Knows its own screen offset, which is the whole point: the check has to happen in screen
    coordinates, and a bare framebuf does not know where it will land."""

    def __init__(self, display, y, rows, colour=None):
        if rows % 2 or y % 2:
            raise ValueError("y and rows must be even (panel window alignment)")
        self.d = display
        self.y0 = y
        self.rows = rows
        self.buf = bytearray(amoled.WIDTH * rows * 2)
        self.fb = framebuf.FrameBuffer(self.buf, amoled.WIDTH, rows, framebuf.RGB565)
        if colour is not None:
            self.fb.fill(colour)

    def fill(self, colour):
        self.fb.fill(colour)
        return self

    def text(self, s, x, y, colour=WHITE):
        check(x, self.y0 + y, FONT_W * len(s), FONT_H, "text %r" % s)
        self.fb.text(s, x, y, colour)
        return self

    def fill_rect(self, x, y, w, h, colour):
        check(x, self.y0 + y, w, h, "fill_rect")
        self.fb.fill_rect(x, y, w, h, colour)
        return self

    def rect(self, x, y, w, h, colour):
        check(x, self.y0 + y, w, h, "rect")
        self.fb.rect(x, y, w, h, colour)
        return self

    def hline(self, x, y, w, colour):
        check(x, self.y0 + y, w, 1, "hline")
        self.fb.hline(x, y, w, colour)
        return self

    def vline(self, x, y, h, colour):
        check(x, self.y0 + y, 1, h, "vline")
        self.fb.vline(x, y, h, colour)
        return self

    def blit(self):
        """Push to the display. The band itself is not checked: a full-width band is normal and
        its ends are expected to fall off the glass."""
        self.d.blit(self.buf, 0, self.y0, amoled.WIDTH, self.rows)
        return self


def centre_text(s):
    """x that centres a string, which is usually what you wanted anyway."""
    return (amoled.WIDTH - FONT_W * len(s)) // 2

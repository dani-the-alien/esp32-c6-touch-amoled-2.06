# Visual calibration for the panel's viewable area.
#
# The display addresses 410x502 but the glass is a rounded rectangle, so some addressable
# pixels are never seen. These routines make that boundary visible so it can be checked by eye
# and, if your panel differs, re-measured.
#
#   tools/venv/bin/mpremote connect /dev/ttyACM0 run board/calibrate.py
#
# or call the individual routines:
#   import calibrate; calibrate.outline()

import math
import time

import framebuf

import amoled
import panel

BAND = 64

# Press-and-hold feedback. The panel is ~12.4 px/mm (410 px across a 2.06" diagonal), so a
# 125 px radius is about 10 mm -- outside a fingertip contact patch, so the ring stays visible
# around the finger instead of under it.
HOLD_MS = 2000
RING_RADIUS = 125
RING_STEPS = 120

# Inset -> colour, outermost first. The first ring whose corners close completely tells you the
# corner radius: a square corner at inset i closes when i >= 0.293 * R.
RINGS = (
    (0, (255, 255, 255), "white"),
    (16, (255, 0, 0), "red"),
    (32, (0, 255, 0), "green"),
    (48, (80, 150, 255), "blue"),
    (64, (255, 220, 0), "yellow"),
    (80, (0, 255, 255), "cyan"),
    (96, (255, 0, 255), "magenta"),
)


def _display(brightness=220):
    d = amoled.Display(brightness=brightness)
    d.fill(amoled.color565(0, 0, 0))
    return d


def rings(thickness=4):
    """Concentric rings at increasing inset. Report the first ring whose corners close all the
    way round: that bounds the corner radius from below and above."""
    d = _display()
    for inset, rgb, name in RINGS:
        c = amoled.color565(*rgb)
        w = amoled.WIDTH - 2 * inset
        h = amoled.HEIGHT - 2 * inset
        d.fill_rect(inset, inset, w, thickness, c)
        d.fill_rect(inset, amoled.HEIGHT - inset - thickness, w, thickness, c)
        d.fill_rect(inset, inset, thickness, h, c)
        d.fill_rect(amoled.WIDTH - inset - thickness, inset, thickness, h, c)
    for inset, _, name in RINGS:
        print("  inset %3d = %s" % (inset, name))
    print("the first ring with four closed corners bounds the radius: R is about inset/0.293")
    return d


def outline():
    """Draw the viewable boundary that panel.py PREDICTS, one pixel band at a time.

    This is the direct test of CORNER_RADIUS: if the model is right, this outline sits exactly
    at the edge of the lit area the whole way round. If it floats inside the glass, the radius
    is set too large; if it is clipped away at the corners, too small."""
    d = _display()
    buf = bytearray(amoled.WIDTH * BAND * 2)
    fb = framebuf.FrameBuffer(buf, amoled.WIDTH, BAND, framebuf.RGB565)
    green = amoled.color565(0, 255, 120)
    prev = None
    for top in range(0, amoled.HEIGHT, BAND):
        rows = min(BAND, amoled.HEIGHT - top)
        if rows % 2:
            rows -= 1
        if rows <= 0:
            break
        fb.fill(amoled.color565(0, 0, 0))
        for r in range(rows):
            lo, hi = panel.visible_x_range(top + r)
            # Join to the previous row. Sampling the boundary once per row leaves gaps wherever
            # it runs close to horizontal -- near the top and bottom the x step per row is tens
            # of pixels, so isolated dots render as dashes instead of a curve.
            y = top + r
            if y == 0 or y == amoled.HEIGHT - 1:
                # The flat top and bottom edges: here the boundary IS the whole span between
                # lo and hi, not two endpoints. Tracing only left/right leaves these rows as a
                # pair of isolated dots, which is why the outline looked open at top and bottom.
                fb.hline(lo, r, hi - lo + 1, green)
            elif prev is not None:
                plo, phi = prev
                fb.hline(min(plo, lo), r, abs(lo - plo) + 2, green)
                fb.hline(min(phi, hi) - 1, r, abs(hi - phi) + 2, green)
            else:
                fb.hline(lo, r, 2, green)
                fb.hline(hi - 1, r, 2, green)
            prev = (lo, hi)
        d.blit(buf, 0, top, amoled.WIDTH, rows)
    print("green line = predicted edge of the glass (CORNER_RADIUS = %d)" % panel.CORNER_RADIUS)
    print("it should hug the lit edge all the way round")
    return d


def safe_area():
    """Fill the guaranteed-visible rectangle, so you can see how much you really have."""
    d = _display()
    x, y, w, h = panel.safe_rect()
    d.fill_rect(x, y, w, h, amoled.color565(0, 90, 40))
    d.fill_rect(x, y, w, 4, amoled.color565(0, 255, 120))
    d.fill_rect(x, y + h - 4, w, 4, amoled.color565(0, 255, 120))
    d.fill_rect(x, y, 4, h, amoled.color565(0, 255, 120))
    d.fill_rect(x + w - 4, y, 4, h, amoled.color565(0, 255, 120))
    print("safe area %dx%d at (%d,%d) - every corner should be clear of the glass edge"
          % (w, h, x, y))
    return d


def touch_alignment(seconds=60):
    """Tap the targets; the reported coordinate is drawn back. Confirms touch and display agree
    on where things are, which cannot be checked without a human finger."""
    import ft3168

    d = _display()
    t = ft3168.connect()
    targets = ((80, 100), (300, 100), (80, 400), (300, 400), (190, 250))
    for x, y in targets:
        d.fill_rect(x - 10, y - 10, 20, 20, amoled.color565(255, 0, 0))
    print("tap each red square; reported coordinates print here")
    t0 = time.ticks_ms()
    last = None
    while time.ticks_diff(time.ticks_ms(), t0) < seconds * 1000:
        try:
            p = t.settled()
        except OSError:
            continue
        if p and (last is None or abs(p[0] - last[0]) > 12 or abs(p[1] - last[1]) > 12):
            near = min(targets, key=lambda q: (q[0] - p[0]) ** 2 + (q[1] - p[1]) ** 2)
            err = ((near[0] - p[0]) ** 2 + (near[1] - p[1]) ** 2) ** 0.5
            print("  touch (%3d,%3d)  nearest target (%3d,%3d)  off by %.0f px"
                  % (p[0], p[1], near[0], near[1], err))
            d.fill_rect(max(0, p[0] - 4) & ~1, max(0, p[1] - 4) & ~1, 8, 8,
                        amoled.color565(0, 255, 255))
            last = p
        time.sleep_ms(20)
    return d


def _render(d, fb, buf, radius, edges, msg):
    """Red everywhere the model says the glass is NOT, 1 px green on the boundary.

    The point of the inversion: if the model is right you see NO red at all, because every red
    pixel is off-glass. Red appearing means the model is cutting away glass that really exists.
    Judging "is there any red" by eye is far easier than judging "which ring closes first"."""
    old = (panel.CORNER_RADIUS, panel.BORDER_TOP, panel.BORDER_BOTTOM,
           panel.BORDER_LEFT, panel.BORDER_RIGHT)
    panel.CORNER_RADIUS = radius
    panel.BORDER_TOP, panel.BORDER_BOTTOM = edges["top"], edges["bottom"]
    panel.BORDER_LEFT, panel.BORDER_RIGHT = edges["left"], edges["right"]
    red = amoled.color565(255, 0, 0)
    green = amoled.color565(0, 255, 120)
    black = amoled.color565(0, 0, 0)
    try:
        for top in range(0, amoled.HEIGHT, BAND):
            rows = min(BAND, amoled.HEIGHT - top)
            if rows % 2:
                rows -= 1
            if rows <= 0:
                break
            fb.fill(black)
            left_b, top_b, right_b, bottom_b = panel.bounds()
            for r in range(rows):
                y = top + r
                lo, hi = panel.visible_x_range(y)
                if lo > hi:
                    fb.hline(0, r, amoled.WIDTH, red)
                    continue
                if lo > 0:
                    fb.hline(0, r, lo, red)
                if hi < amoled.WIDTH - 1:
                    fb.hline(hi + 1, r, amoled.WIDTH - 1 - hi, red)
                if y == top_b or y == bottom_b:
                    # The flat top and bottom edges: the boundary here is the whole span, not
                    # two endpoints. Drawing only the per-row endpoints leaves these edges
                    # with red outside but no green on the inside, unlike the left and right.
                    fb.hline(lo, r, hi - lo + 1, green)
                else:
                    fb.pixel(lo, r, green)
                    fb.pixel(hi, r, green)
            if msg and top <= 240 < top + rows:
                fb.text(msg, 120, 240 - top, amoled.color565(255, 255, 255))
            d.blit(buf, 0, top, amoled.WIDTH, rows)
    finally:
        (panel.CORNER_RADIUS, panel.BORDER_TOP, panel.BORDER_BOTTOM,
         panel.BORDER_LEFT, panel.BORDER_RIGHT) = old


def _ring_xy(centre, i):
    a = 2 * math.pi * i / RING_STEPS - math.pi / 2
    x = int(centre[0] + RING_RADIUS * math.cos(a)) & ~1
    y = int(centre[1] + RING_RADIUS * math.sin(a)) & ~1
    return x, y


def _ring_dot(d, centre, i, colour):
    x, y = _ring_xy(centre, i)
    if 0 <= x <= amoled.WIDTH - 2 and 0 <= y <= amoled.HEIGHT - 2 and panel.visible(x, y):
        d.fill_rect(x, y, 2, 2, colour)


def _ring_erase(d, centre, count):
    """The ring sits well inside the boundary, over black, so erasing with black is exact."""
    for i in range(count):
        _ring_dot(d, centre, i, amoled.color565(0, 0, 0))


def interactive(step=2, radius=None, log="cal_log.txt"):
    """Adjust the viewable-area model by touch, then save it.

    Two gesture scales, because one number cannot describe this panel: the glass is not
    centred on the addressable grid, so the edges need adjusting independently.

      HALF swipe, between the centre and one edge -> moves THAT edge only
          away from the centre = expand, toward the centre = contract
      FULL swipe, all the way across              -> moves BOTH edges on that axis
          right / up = expand, left / down = contract
      DIAGONAL swipe                              -> corner radius (up = smaller = expand)
      press and hold the centre for 2 s           -> save and exit; a ring draws around your
                                                     finger and closing it is the save

    There is deliberately no pinch: this panel reports a single touch point and alternates
    between two fingers, so a pinch is indistinguishable from one finger teleporting.

    Tune until the red is just gone and the green line sits on the glass edge all the way
    round. Every gesture is appended to `log` on the board, so a session can be reviewed.
    """
    import ft3168

    if radius is None:
        radius = panel.CORNER_RADIUS
    edges = {"top": panel.BORDER_TOP, "bottom": panel.BORDER_BOTTOM,
             "left": panel.BORDER_LEFT, "right": panel.BORDER_RIGHT}

    d = amoled.Display(brightness=220)
    t = ft3168.connect()
    buf = bytearray(amoled.WIDTH * BAND * 2)
    fb = framebuf.FrameBuffer(buf, amoled.WIDTH, BAND, framebuf.RGB565)
    cx, cy = amoled.WIDTH // 2, amoled.HEIGHT // 2
    logf = open(log, "a") if log else None

    def note(msg):
        print(" ", msg)
        if logf:
            logf.write(msg + "\n")
            logf.flush()   # so the session can be read while it is still running

    def show(extra=""):
        _render(d, fb, buf, radius, edges,
                "R%d T%d B%d%s" % (radius, edges["top"], edges["bottom"], extra))

    show()
    note("start R=%d %s" % (radius, edges))

    start = last = None
    start_t = 0
    ring_drawn = 0
    ring_centre = None
    MIN_SWIPE = 40

    while True:
        try:
            p = t.read()
        except OSError:
            continue
        now = time.ticks_ms()

        if p is not None:
            if start is None:
                start, start_t = p, now
            last = p
            holding = (abs(p[0] - cx) < 90 and abs(p[1] - cy) < 90
                       and abs(start[0] - cx) < 90 and abs(start[1] - cy) < 90)
            if holding:
                if ring_centre is None:
                    ring_centre = start
                elapsed = time.ticks_diff(now, start_t)
                want = min(RING_STEPS, elapsed * RING_STEPS // HOLD_MS)
                while ring_drawn < want:
                    _ring_dot(d, ring_centre, ring_drawn, amoled.color565(0, 255, 120))
                    ring_drawn += 1
                if elapsed >= HOLD_MS:
                    panel.save(radius=radius, top=edges["top"], bottom=edges["bottom"],
                               left=edges["left"], right=edges["right"])
                    note("SAVED R=%d %s" % (radius, edges))
                    _render(d, fb, buf, radius, edges, "SAVED")
                    if logf:
                        logf.close()
                    return radius, edges
            elif ring_drawn:
                _ring_erase(d, ring_centre, ring_drawn)
                ring_drawn, ring_centre = 0, None
            time.sleep_ms(15)
            continue

        if ring_drawn:
            # Lifted before the ring closed: the save did not happen, so take the ring away.
            _ring_erase(d, ring_centre, ring_drawn)
            ring_drawn, ring_centre = 0, None

        if start is None or last is None:
            start = last = None
            time.sleep_ms(15)
            continue

        dx, dy = last[0] - start[0], last[1] - start[1]
        mx, my = (start[0] + last[0]) // 2, (start[1] + last[1]) // 2
        dist = max(abs(dx), abs(dy))
        start = last = None
        if dist < MIN_SWIPE:
            continue

        # `step` px per ~90 px of travel. 2 rather than 1 on purpose: a single-pixel change is
        # easy to miss, and a gesture that appears to do nothing reads as a broken control.
        amount = max(1, dist // 90) * step

        if min(abs(dx), abs(dy)) > 0.6 * dist:
            radius = max(0, min(min(amoled.WIDTH, amoled.HEIGHT) // 2,
                                radius - amount if dy < 0 else radius + amount))
            note("radius %+d -> R=%d" % (-amount if dy < 0 else amount, radius))
        elif abs(dx) >= abs(dy):
            if abs(dx) > 0.55 * amoled.WIDTH:
                delta = -amount if dx > 0 else amount
                for k in ("left", "right"):
                    edges[k] = max(0, min(80, edges[k] + delta))
                note("both H %+d -> L=%d R=%d" % (delta, edges["left"], edges["right"]))
            else:
                k = "left" if mx < cx else "right"
                outward = (dx < 0) if k == "left" else (dx > 0)
                delta = -amount if outward else amount
                before = edges[k]
                edges[k] = max(0, min(80, edges[k] + delta))
                if edges[k] == before:
                    note("%s AT STOP (%d) - the glass reaches the addressable edge" % (k, before))
                else:
                    note("%s %+d -> %d" % (k, delta, edges[k]))
        else:
            if abs(dy) > 0.55 * amoled.HEIGHT:
                delta = -amount if dy < 0 else amount
                for k in ("top", "bottom"):
                    edges[k] = max(0, min(80, edges[k] + delta))
                note("both V %+d -> T=%d B=%d" % (delta, edges["top"], edges["bottom"]))
            else:
                k = "top" if my < cy else "bottom"
                outward = (dy < 0) if k == "top" else (dy > 0)
                delta = -amount if outward else amount
                before = edges[k]
                edges[k] = max(0, min(80, edges[k] + delta))
                if edges[k] == before:
                    note("%s AT STOP (%d) - the glass reaches the addressable edge" % (k, before))
                else:
                    note("%s %+d -> %d" % (k, delta, edges[k]))
        show()


if __name__ == "__main__":
    outline()

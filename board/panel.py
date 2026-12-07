# Panel geometry for the ESP32-C6-Touch-AMOLED-2.06.
#
# The panel addresses a full 410x502 rectangle, but the glass is a ROUNDED rectangle. Pixels
# near the corners are addressable and are simply never seen. Writing them is harmless, costs
# nothing, and loses your content silently -- which is the problem: it presents as a font or
# layout bug rather than as geometry, so people debug the wrong thing.
#
# This module is the geometry, separate from the driver, so it can be read and corrected
# without rebuilding firmware. If your panel measures differently, change CORNER_RADIUS and
# re-run board/calibrate.py.

WIDTH = 410
HEIGHT = 502

# Measured twice, by independent methods that agree within 2 px:
#   - fitting a photo of a solid-white fill: three corners gave 113, 118, 113 (a fourth read
#     145, attributed to bezel occlusion at the photo's viewing angle)
#   - interactive tuning by eye and finger with calibrate.interactive(): converged on 113
# Good to a couple of pixels, not exact. Re-measure per panel with calibrate.interactive().
CORNER_RADIUS = 113

# A square corner at inset i clears a corner radius R when i >= R*(1 - 1/sqrt(2)) ~= 0.293*R,
# which is ~34 px here. 48 adds margin for the measurement's own uncertainty, and is the number
# quoted throughout the docs.
SAFE_INSET = 48

# How far the viewable area is inset from the addressable area, PER EDGE. Four numbers rather
# than one because the glass is not necessarily centred on the addressable grid: on the unit
# measured here the model's bottom boundary fell off the glass entirely while the top was still
# just visible, which a single symmetric border cannot express.
# Measured with board/calibrate.py interactive().
# Measured with calibrate.interactive(): the glass reaches the addressable edge horizontally
# (left/right sat on the clamp at 0 through fifteen further attempts to push them out), with
# about one pixel lost top and bottom. Essentially symmetric -- an apparent asymmetry seen
# earlier turned out to be the corner radius being 2 px too large, not an offset panel.
BORDER_TOP = 1
BORDER_BOTTOM = 1
BORDER_LEFT = 0
BORDER_RIGHT = 0

NVS_NAMESPACE = "panel"
_KEYS = ("radius", "top", "bottom", "left", "right")


def save(radius=None, top=None, bottom=None, left=None, right=None):
    """Persist a calibration to NVS.

    NVS rather than a file on the filesystem: a user calibrating their own board will later
    flash a firmware update, and `erase-flash` takes the filesystem with it. NVS lives in its
    own partition and survives that, so the calibration outlives the thing that caused it."""
    import esp32

    values = {
        "radius": CORNER_RADIUS if radius is None else radius,
        "top": BORDER_TOP if top is None else top,
        "bottom": BORDER_BOTTOM if bottom is None else bottom,
        "left": BORDER_LEFT if left is None else left,
        "right": BORDER_RIGHT if right is None else right,
    }
    nvs = esp32.NVS(NVS_NAMESPACE)
    for k in _KEYS:
        nvs.set_i32(k, values[k])
    nvs.commit()
    _apply(values)
    return values


def load():
    """Read a stored calibration, or None if this board has never been calibrated."""
    import esp32

    try:
        nvs = esp32.NVS(NVS_NAMESPACE)
        values = {k: nvs.get_i32(k) for k in _KEYS}
    except OSError:
        return None
    _apply(values)
    return values


def forget():
    """Erase the stored calibration and go back to the built-in defaults."""
    import esp32

    nvs = esp32.NVS(NVS_NAMESPACE)
    for k in _KEYS:
        try:
            nvs.erase_key(k)
        except OSError:
            pass
    nvs.commit()


def _apply(values):
    global CORNER_RADIUS, BORDER_TOP, BORDER_BOTTOM, BORDER_LEFT, BORDER_RIGHT
    CORNER_RADIUS = values["radius"]
    BORDER_TOP, BORDER_BOTTOM = values["top"], values["bottom"]
    BORDER_LEFT, BORDER_RIGHT = values["left"], values["right"]


# A calibration stored on THIS board wins over the built-in defaults, which are only the values
# measured on one unit and may not describe another.
load()


def set_border(value):
    """Set all four edges at once."""
    global BORDER_TOP, BORDER_BOTTOM, BORDER_LEFT, BORDER_RIGHT
    BORDER_TOP = BORDER_BOTTOM = BORDER_LEFT = BORDER_RIGHT = value


def bounds():
    """The viewable rectangle before corner rounding: (left, top, right, bottom), inclusive."""
    return (BORDER_LEFT, BORDER_TOP, WIDTH - 1 - BORDER_RIGHT, HEIGHT - 1 - BORDER_BOTTOM)


class OffScreen(ValueError):
    """Raised when a draw would land where the glass is not."""


def visible(x, y):
    """True if this pixel is actually on the glass."""
    left, top, right, bottom = bounds()
    if x < left or x > right or y < top or y > bottom:
        return False
    r = CORNER_RADIUS
    for cx, cy in ((left + r, top + r), (right - r, top + r),
                   (left + r, bottom - r), (right - r, bottom - r)):
        if ((x < cx if cx == left + r else x > cx)
                and (y < cy if cy == top + r else y > cy)):
            dx, dy = x - cx, y - cy
            return dx * dx + dy * dy <= r * r
    return True


def rect_visible(x, y, w, h):
    """True if every pixel of this rectangle is on the glass.

    Checking the four corners is sufficient: the visible region is convex, so a rectangle whose
    corners are all inside is entirely inside."""
    return (visible(x, y) and visible(x + w - 1, y)
            and visible(x, y + h - 1) and visible(x + w - 1, y + h - 1))


def safe_rect():
    """The largest axis-aligned rectangle guaranteed visible: (x, y, w, h)."""
    return (SAFE_INSET, SAFE_INSET, WIDTH - 2 * SAFE_INSET, HEIGHT - 2 * SAFE_INSET)


def clamp_rect(x, y, w, h):
    """Move a rectangle into the safe area, shrinking it only if it cannot fit."""
    sx, sy, sw, sh = safe_rect()
    w = min(w, sw)
    h = min(h, sh)
    x = min(max(x, sx), sx + sw - w)
    y = min(max(y, sy), sy + sh - h)
    return x, y, w, h


def visible_x_range(y):
    """The first and last visible x on a given row, or an empty range (lo > hi).

    Useful for full-width bands, which are the usual way this bites: a band at y=0 is
    addressable across its whole width but only its middle is on the glass."""
    left, top, right, bottom = bounds()
    if y < top or y > bottom:
        return 1, 0
    r = CORNER_RADIUS
    if y < top + r:
        dy = (top + r) - y
    elif y > bottom - r:
        dy = y - (bottom - r)
    else:
        return left, right
    inset = r - int(max(r * r - dy * dy, 0) ** 0.5)
    return left + inset, right - inset

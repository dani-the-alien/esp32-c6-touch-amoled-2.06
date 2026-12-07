# esp32-c6-touch-amoled-2.06

MicroPython support for the **Waveshare ESP32-C6-Touch-AMOLED-2.06** — a watch-shaped ESP32-C6
board with a 410 × 502 AMOLED, capacitive touch, IMU, RTC and battery management.

The headline: **stock MicroPython cannot drive this screen**, because the panel is QSPI and
`machine.SPI` has only a single data line. This repo contains a MicroPython build with a C
display driver compiled in, plus Python drivers for the other peripherals, so the whole board can
be used from Python.

The display, PMIC, WiFi and WebREPL are verified on real hardware; measured numbers below come
from a board, not a datasheet. Peripherals with no driver yet are listed as such, and anything
inferred rather than tested says so.

> Not affiliated with Waveshare.

## Hardware

| | |
|---|---|
| MCU | ESP32-C6, single RISC-V core @ 160 MHz (+ LP core), rev v0.2 |
| RAM | 512 KiB HP SRAM, 16 KiB LP SRAM. **No PSRAM** (~283 KB free heap with WiFi up) |
| Flash | 16 MB (mfr `0x20`, dev `0x4018`) |
| Radio | WiFi 6, Bluetooth 5 LE, 802.15.4 (Zigbee/Thread) |
| Display | 2.06" AMOLED 410 × 502, CO5300, **QSPI** |
| Touch | FT3168, I²C `0x38` — **only answers after its reset line (GPIO10) is pulsed** |
| IMU | QMI8658 6-axis, I²C `0x6B` |
| RTC | PCF85063, I²C `0x51` |
| Power | AXP2101 PMIC, I²C `0x34` |
| Audio | ES8311 codec (`0x18`) + probable ES7210 mic ADC (`0x40`), I²S |
| USB | Type-C, native USB-serial-JTAG (no UART bridge) |

Full pin map, panel geometry and gotchas: [`notes/hardware-notes.md`](notes/hardware-notes.md).

## Two things that will bite you

**1. There is no framebuffer, and there cannot be one.** A full RGB565 frame is 402 KiB; free
heap after boot is about **283 KB** with WiFi and WebREPL running. You draw into a band and blit it. `blit()` regions must be
**even-aligned** in x, y, w and h — the panel only accepts windows that start even and end odd,
and silently rounding would shift your pixels, so odd values raise.

**2. The screen is a rounded rectangle**, radius **~113 px**. Corner pixels are addressable but
invisible. Keep anything that must be readable **48 px inboard of every edge** — a
guaranteed-visible area of **314 × 406**. Full width is only safe for y between 113 and 388.

This bites in a way that doesn't look like geometry: a full-width bar at y=0 renders every pixel
correctly, but its ends aren't on the glass, so a label reads as `fAP HERE TO CLEAR` and you go
hunting for a font bug. [`board/ui.py`](board/ui.py) is an opt-in wrapper that checks element
boxes and tells you instead:

```python
import ui
ui.policy("raise")                      # off | warn | raise, default warn
b = ui.Band(d, y=160, rows=64)
b.text("hello", 56, 8, ui.WHITE).blit()
# ui: text 'hello' at (56,14) 40x8 is off the glass; visible x on row 14 is 59..350
```

It is deliberately **not** enforced in the display driver: a full-screen fill legitimately covers
the corners, and a blit is the wrong granularity anyway — text is drawn into a full-width band,
so checking the blit flags the band while missing the label.

## Quick start

Flash the firmware (built by CI; see Releases, or build it yourself below):

```sh
tools/flash.sh detect                    # confirm it really is a C6 with 16 MB
tools/flash.sh custom <firmware.bin>     # backs up, ERASES, writes at 0x0
```

Then:

```python
import framebuf, amoled

d = amoled.Display()                      # brightness defaults to 128
d.fill(amoled.color565(0, 0, 0))
d.fill_rect(60, 60, 200, 80, amoled.color565(255, 0, 0))

buf = bytearray(amoled.WIDTH * 40 * 2)    # one 40-row band = 32 KB
fb = framebuf.FrameBuffer(buf, amoled.WIDTH, 40, framebuf.RGB565)
fb.text("hello", 48, 8, amoled.color565(255, 255, 255))
d.blit(buf, 0, 200, amoled.WIDTH, 40)
```

`board/display_test.py` exercises fills, banded drawing, text and brightness with timings.

### The `amoled` module

| | |
|---|---|
| `Display(pclk=40_000_000, max_rows=64, brightness=128)` | claims SPI2 and brings the panel up |
| `blit(buf, x, y, w, h)` | push RGB565 bytes; all four must be even. `buf` is checked as a **minimum** size — a larger buffer is accepted and the surplus ignored |
| `fill(colour)` / `fill_rect(x, y, w, h, colour)` | streams an internal band, no big buffer needed |
| `brightness(0..255)` | WRDISBV; **8-bit**, see below |
| `display(on)` / `deinit()` | |
| `color565(r, g, b)` | **byte-swapped** for `framebuf` — see below |
| `amoled.WIDTH`, `amoled.HEIGHT` | 410, 502 |

**Use `color565()` for every colour.** `framebuf` stores RGB565 little-endian and the panel wants
the high byte first, so the helper pre-swaps. Doing it in the colour costs nothing; byte-swapping
400 KB per frame on one 160 MHz core does not. A hand-written `0xF800` will come out wrong.

**Brightness is 8-bit, 0..255.** Out-of-range values raise, from both `brightness()` and the
`Display(brightness=…)` argument. (An earlier version of this driver sent
two bytes and advertised 0..1023; the panel latches only the first, so every multiple of 256 set
the level to zero and blacked the screen out. Confirmed on hardware.)

`blit()` waits for the DMA to complete before returning, so the buffer can be reused immediately.

### Measured performance

Measured over repeated runs on a board with WiFi up; they vary, so these are ranges rather than
single figures.

| Operation | Time |
|---|---|
| `fill()`, whole screen (402 KiB) | 60–76 ms |
| Full-screen redraw in 40-row bands via `blit()` | 88–120 ms (~8–11 fps) |
| `fill_rect` 200 × 100 | 4–10 ms |
| **First** `Display()` — panel reset and init sequence | **~320 ms** |
| A later `Display()` while one is open | 0 ms; returns the same object |

`Display()` costs essentially nothing from the MicroPython heap: its DMA descriptors and the
internal fill band come from the IDF heap instead.

## Other peripherals

| Peripheral | Status |
|---|---|
| Display | **working** — `amoled`, compiled into the firmware |
| Power / battery / charging | **working** — [`board/axp2101.py`](board/axp2101.py), pure Python |
| WiFi + WebREPL | **working** — [`board/wifinet.py`](board/wifinet.py) |
| Touch (FT3168) | **working** — [`board/ft3168.py`](board/ft3168.py), pure Python |
| Panel geometry + calibration | **working** — [`board/panel.py`](board/panel.py), [`board/calibrate.py`](board/calibrate.py), stored in NVS |
| IMU (QMI8658) | not written yet |
| RTC (PCF85063) | not written yet |
| Audio (ES8311 / I²S) | not written yet |

The PMIC needs **no rail configuration** — they come up on chip defaults, verified across a full
power cycle. The driver writes only two things: the ADC-enable register, so VBUS and VSYS can be
measured at all, and the write-1-to-clear interrupt latches. It never touches a rail. The **PWR button is not a GPIO**: it reaches the CPU only as
an AXP2101 interrupt, so `axp2101.py` is the only way to see it.

```python
import axp2101
axp2101.connect().report()
```

## Touch

```python
import ft3168
t = ft3168.connect()
t.read()        # (x, y) or None -- already in display coordinates, no transform needed
t.touches()     # all contacts: (x, y, event, point_id)
t.settled()     # a position only after it holds still (see below)
```

Three hardware behaviours the driver handles, none of them documented by the vendor:

- **It is not on the I²C bus after power-up.** A fresh scan finds five devices; 0x38 appears only
  after pulsing its reset line (GPIO10). `Touch()` does this in its constructor.
- **It stops acknowledging for ~6 ms every ~13.7 s, forever** — 7 failures in 22,802 polls. Not
  sleep; polling doesn't prevent it and the `AUTO_CLB` register is read-only here. Espressif's
  own driver just loses that sample; this one retries (8,386 polls, zero unrecovered errors).
- **It is effectively single-touch.** Two fingers 20 mm apart are both sensed, but it reports one
  point and alternates between them. **There is no pinch gesture on this hardware.** `settled()`
  requires consecutive agreeing samples to reject the ping-pong.

## Calibrating your own panel

The built-in geometry was measured on one unit. To measure yours:

```python
import calibrate
calibrate.interactive()
```

Red marks everywhere the model says is *not* glass — so **if the model is right you see no red at
all**, and absence is far easier to judge than "which ring closes first". A green line marks the
boundary.

| Gesture | Effect |
|---|---|
| half swipe, centre ↔ one edge | moves that edge (away = expand) |
| full swipe across | moves both edges on that axis |
| diagonal swipe | corner radius |
| hold centre 2 s | save — a ring draws round your finger and closing it is the save |

Tune until the red is gone and the green line sits on the glass edge, then hold to save. The
result goes to **NVS**, not the filesystem, so it survives `erase-flash` and firmware
updates — which is exactly when a filesystem copy would be lost. `panel.py` loads it on import,
so a calibrated board simply is calibrated.

`calibrate.rings()`, `outline()`, `safe_area()` and `touch_alignment()` are non-interactive
checks for the same geometry.

## Working without a cable

`board/boot.py` optionally joins WiFi and starts WebREPL, so the board can be driven on battery:

```sh
tools/make-wifi-config.sh "<ssid>" 192.168.1.50      # prompts for the password
tools/deploy.sh libs
tools/venv/bin/python tools/wrepl.py "import axp2101; axp2101.connect().report()"
tools/venv/bin/python tools/wrepl.py --put board/axp2101.py axp2101.py
```

⚠️ **WebREPL is unauthenticated-ish by design**: plain `ws://`, and WebREPL caps the password at
9 characters. It is an arbitrary-code-execution shell on your LAN, and the device stores your
WiFi password in plain text where that shell can read it. Fine for a dev board on a home network;
do not expose it beyond one. `board/wifi_config.py` and `board/webrepl_cfg.py` are gitignored.

Note the board's runtime persists between WebREPL sessions, so a module you just pushed stays
cached: `import sys; sys.modules.pop('axp2101', None)` before re-importing.

## Building the firmware

CI builds it on every push; tagged builds are attached to the release. To build locally:

```sh
git clone -b v5.5.2 --depth 1 --recursive https://github.com/espressif/esp-idf.git ~/esp/esp-idf
~/esp/esp-idf/install.sh esp32c6
git clone --depth 1 -b v1.29.0 https://github.com/micropython/micropython.git ~/micropython
MPY_DIR=~/micropython ./mpy/build.sh
```

`build.sh` makes two idempotent edits to the MicroPython tree, because user C module sources
compile against the port's main component and so only see its include path:

1. `ports/esp32/esp32_common.cmake` — adds `esp_lcd` to `IDF_COMPONENTS`.
2. `ports/esp32/main/idf_component.yml` — adds `espressif/esp_lcd_sh8601: "~2.0.1"`.

Version pins are deliberate. **ESP-IDF v5.5.2** is what MicroPython v1.29.0 recommends.
**`esp_lcd_sh8601` ~2.0.1**, not 3.0.0, because 3.0.0 requires IDF ≥ 5.5.4. The CO5300 init
sequence and the 22 px column offset come from Waveshare's BSP for this board
(`waveshare/esp32_c6_touch_amoled_2_06`, Apache-2.0).

The build leaves the MicroPython tree modified and labels the firmware `v1.29.0` from
`git describe` even though it is dirty, so treat a hash as identifying one build rather than as a
reproducible-build guarantee.

### Board definition

`mpy/board/WAVESHARE_ESP32_C6_TOUCH_AMOLED_2_06/` is a standard MicroPython board definition,
shaped for upstream submission. Its one substantive effect is setting 16 MB flash: MicroPython's
default partition table stops at `0x200000` and `main.c` registers a `vfs` partition over the
remainder, giving a **~14.7 MB filesystem**. It does **not** give you the display — that needs
this repo's C module via `USER_C_MODULES`.

## Why a firmware build, and not an importable driver

MicroPython has dynamic native modules (`.mpy` files with compiled code, importable with no
rebuild), and `rv32imc` is a supported target, so this looks like it should be one. It can't be.
From MicroPython's own `docs/develop/natmod.rst`:

> the native module is not linked against the symbol table of the full MicroPython firmware.
> Rather, it is linked against an explicit table of exported symbols found in `mp_fun_table` …
> It is thus not possible to simply call some arbitrary HAL/OS/RTOS/system function

`esp_lcd_new_panel_io_spi` is exactly such a function, and a stock image doesn't even contain
`esp_lcd` to call. Extending `mp_fun_table` doesn't help either: it is a portable table every
port fills, and changing it requires rebuilding the firmware — which is the cost a native module
exists to avoid.

The real fix would be multi-lane support in `machine.SPI`
([micropython#12124](https://github.com/micropython/micropython/issues/12124), open since 2023).
With that, this driver could be pure Python on stock firmware.

## Repo layout

```
board/          code that runs ON the board (MicroPython)
mpy/            the custom firmware: C display module, board definition, build script
tools/          host-side: flashing, deployment, WebREPL
notes/          hardware notes, measurements, register dumps
```

## Licence

MIT — see [LICENSE](LICENSE) — **except** the CO5300 initialisation table and column offset in
`mpy/amoled/amoled.c`, which are derived from Waveshare's Apache-2.0 board support package.
See [NOTICE](NOTICE) and [LICENSES/Apache-2.0.txt](LICENSES/Apache-2.0.txt).

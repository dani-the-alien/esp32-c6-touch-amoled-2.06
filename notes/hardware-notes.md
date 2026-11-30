# ESP32-C6-Touch-AMOLED-2.06 — hardware notes

Measured and verified notes for this board. Where something is vendor-sourced
rather than tested, it says so.

Read this before planning anything. Written 2026-11-29 from the vendor repo, the schematic, and
probing of the actual board.

**What is verified on hardware:** the display pins (the driver works), the shared I²C pins 7/8
and the six addresses on them, the panel geometry, and the PMIC behaviour. **What is
vendor-sourced only:** the audio/I²S pins, the IMU interrupt pins, and BOOT on GPIO9 — these are
read from the schematic and the vendor pin audit, not exercised.

Sources of truth, in descending order of trust:

1. The vendor schematic, `ESP32-C6-Touch-AMOLED-2.06-Schematic-V1.0.pdf`, in Waveshare's
   repository under `Schematic/` (not redistributed here)
2. [`waveshareteam/ESP32-C6-Touch-AMOLED-2.06`](https://github.com/waveshareteam/ESP32-C6-Touch-AMOLED-2.06)
   — `docs/hardware.md` is a deliberate pin audit, and `examples/arduino/libraries/Mylibrary/pin_config.h`
   is what the code actually compiles against
3. the [product wiki](https://www.waveshare.com/wiki/ESP32-C6-Touch-AMOLED-2.06) — **contains
   copy-paste errors from the ESP32-S3 version of this board, see below**

## Pin map

Cross-checked: the vendor's `docs/hardware.md` audit and `pin_config.h` agree with each other.

### Display — QSPI, CO5300, 410 × 502

| Function | GPIO |
|---|---:|
| QSPI clock (`LCD_SCLK`) | 0 |
| QSPI data 0 | 1 |
| QSPI data 1 | 2 |
| QSPI data 2 | 3 |
| QSPI data 3 | 4 |
| Chip select | 5 |
| Reset | 11 |

### Shared I²C bus — touch, IMU, RTC, PMIC all live here

| Function | GPIO |
|---|---:|
| SDA | 8 |
| SCL | 7 |
| Touch (FT3168) interrupt | 15 |
| Touch reset | 10 |
| QMI8658 interrupt 1 | 16 |
| QMI8658 interrupt 2 | 17 |

Four devices on one bus: **FT3168** touch, **AXP2101** PMIC, **QMI8658** IMU, **PCF85063** RTC.
Vendor code runs this bus at 10–400 kHz and treats the PMIC interrupt as not connected (`-1`).

Addresses, from an actual `i2c.scan()` on GPIO 7/8 (**six** devices, not the four the chip list
suggests):

| Address | Device |
|---|---|
| `0x18` | ES8311 audio codec (by elimination — not separately confirmed) |
| `0x34` | **AXP2101 PMU** — confirmed, chip ID `0x4A` read back |
| `0x38` | FT3168 touch — **absent from a fresh scan**; see below |
| `0x40` | likely the ES7210 mic ADC — not confirmed |
| `0x51` | PCF85063 RTC |
| `0x6B` | QMI8658 IMU (the alternate address, not `0x6A`) |

⚠️ **The touch controller is not on the bus after a plain power-up.** A fresh scan returns
**five** addresses, not six. Pulsing its reset line (GPIO10) low for ~20 ms brings it up, after
which `0x38` answers and its vendor-ID register `0xA8` reads `0x11`. Verified on hardware, twice.
`board/selftest.py` does this pulse and says so when it makes the difference.

If a scan returns nothing at all, read the AXP2101 note below before rewiring anything.

### Audio — ES8311 codec, I²S

| Function | GPIO | Direction at the MCU |
|---|---:|---|
| MCLK | 19 | out |
| BCLK / SCLK | 20 | out |
| `ASDOUT` (codec → MCU) | 21 | **in** |
| LRCK | 22 | out |
| `DSDIN` (MCU → codec) | 23 | out |
| Power-amplifier enable | 6 | out |

The vendor audit calls out the direction of 21 vs 23 specifically, which is a hint that it's easy
to get backwards.

### Buttons — ⚠️ the wiki is wrong about both

The product wiki says "BOOT (GPIO0)" and "PWR (GPIO10)". **Both are wrong for this board**, and
not subtly: GPIO0 is the AMOLED QSPI clock and GPIO10 is the touch reset. That text appears to be
inherited from the ESP32-S3 variant.

What's actually true:

- **BOOT = GPIO9**, active low. Established from the schematic: net `BOOT` and `Key1` sit on
  `GPIO9`, which is also the ESP32-C6's standard download-mode strapping pin. *Not yet verified on
  hardware.*
- **PWR is not a GPIO at all.** `Key3` drives the `PWRON` net into the **AXP2101**. Firmware reads
  it over I²C as a PMIC interrupt — the vendor examples enable
  `XPOWERS_AXP2101_PKEY_SHORT_IRQ` / `PKEY_LONG_IRQ`. So **there is no pin to poll for the power
  button**; you talk to the PMIC. A 6-second hold powers the board off in hardware.

The practical consequence: in MicroPython, BOOT (GPIO9) is your only button until you write an
AXP2101 driver.

## The screen is a rounded rectangle — plan the UI inboard

Measured on hardware 2026-11-29: concentric test rings, then a solid-white fill photographed and
fitted numerically. The panel addresses a full 410 x 502, but it is **physically a rounded
rectangle**: corner pixels exist in memory and simply aren't visible. Writing them is harmless.

Validation that the measurement is sound: the lit area's bounding box matches 410:502 to within
0.4%.

**Corner radius ~115 px — fitted, then confirmed on hardware.** Fitting each corner independently
from the white-fill photo gave 113, 118 and 113 px for three corners; the fourth read 145, which
is almost certainly the bezel lip occluding that corner at the photo's viewing angle rather than
a real difference.

The fit was then checked directly: a ring drawn at inset 34 (the predicted tangent point,
`115 x (1 - 1/sqrt(2))` = 33.7) renders **just touching the edge of the pixel field**, and a ring
at 48 is comfortably clear. Prediction and panel agree closely — though "just touching" is an
eyeball judgement, so treat ~115 px as good to a few pixels, not exact. The fit also assumes the
corner is a circular arc, which was not independently checked.

What that means for drawing, where `k` is the inset at which a square corner becomes solid
(`k = R(1 - 1/sqrt(2))`):

| | |
|---|---|
| Measured `k` | **33-35 px** on three corners, 43 px on the fourth |
| **Safe inset — use this** | **48 px** → guaranteed-visible area **314 x 406** |
| Not recommended | 40 px — one corner measured k=43, so 40 would clip it |
| Full panel width is safe | only for **y between 115 and 387** |

Pinning a status bar to the very top or bottom will lose its first and last characters.

> An earlier version of this note said the radius was 90-100 px and that an inset of 32 was safe,
> inferred from the ring test alone. The white-fill fit corrected it: 32 sits right on the
> boundary, so the green ring that looked closed probably had a hairline notch too small to see.

## The memory wall — the number that shapes every plan

```
410 × 502 pixels × 2 bytes (RGB565) = 411,640 bytes ≈ 402 KB
total HP SRAM                        = 512 KB
```

**One full-screen framebuffer does not fit**, and no PSRAM exists on this board to put it in
(the vendor audit says so explicitly, and strips the inherited S3 PSRAM options out of the
example configs). This is a hardware fact, not a language limitation — it applies to C just as
much as to Python.

Everything therefore renders in **partial buffers / bands**, which is what LVGL does by default
and why the vendor ships LVGL 9 rather than a plain framebuffer API. A useful band size is a
fraction of the height: at 1/8 of the screen a band is ~50 KB, which leaves room to live in.

Also budget for: single CPU core at 160 MHz, and a WiFi 6 or BLE stack wanting its own buffers.

## Driver reality check — can I use MicroPython?

### The screen: not from stock firmware — but there is now a custom build

The CO5300 is driven over **QSPI** — one clock, four bidirectional data lanes, command framing
where the opcode goes in the address phase (`0x02` for writes, `0x32` for pixel streams).

MicroPython's `machine.SPI` is **single-data-line only**. There is no quad mode to configure, and
a dynamic native `.mpy` module cannot reach ESP-IDF's `esp_lcd` either, because natmods link
against a fixed symbol table rather than the firmware's.

**This is solved in `mpy/`**: a custom MicroPython v1.29.0 build with an `amoled` module compiled
in, wrapping ESP-IDF's `esp_lcd` + `esp_lcd_sh8601` (the Espressif driver that covers CO5300, and
what Waveshare's own BSP uses). It is built, flashed and verified on hardware.
After that one flash the panel is driven from pure Python.

Two things that search results will mislead you about:

- The ready-made [`dobodu/Lilygo-Amoled-Micropython`](https://github.com/dobodu/Lilygo-Amoled-Micropython)
  module lists CO5300-over-QSPI as working, but **on ESP32-S3** — different architecture, different
  SPI peripheral, and it assumes PSRAM. It is reference material, not a drop-in.
- Falling back to single-line SPI is the other commonly suggested trick. The vendor's own init
  sequence sends its interface-mode command (`0xC4`) *over QSPI* with `use_qspi_interface = 1`, so
  there is no evidence this panel will talk 1-line at all. Untested, and the custom build makes it
  moot.

Note the asymmetry worth remembering: the **S3** version of this same 2.06" watch has real
community firmware (a Rust `no_std` watch, an ESP-Brookesia watch, a MicroPython attempt). The
**C6** version is newer and has essentially none. Search results for this board will keep
offering you S3 projects — the pin map, the core count, the PSRAM and the instruction set all
differ. Treat any S3 code as reference, not as a drop-in.

### Everything else: yes

Official MicroPython has supported `ESP32_GENERIC_C6` since v1.24 (merged Oct 2024), and the
download page lists **BLE and WiFi** as features of the build. Latest stable is **v1.29.0**
(`20260824`).

So in MicroPython you get, with no building required: the radio (BLE + WiFi 6), the whole I²C bus
(IMU, RTC, PMIC, and the touch controller — you can read *touches* without being able to *draw*),
the BOOT button, and 16 MB of flash for a filesystem. That's a step counter, a wake-gesture
logger, an RTC clock, and BLE peer-to-peer work — all without touching the display.

### ESP-IDF / Arduino: the supported path

The vendor repo is in good shape, which is not always true of Waveshare boards:

- ESP-IDF **v5.5.5** and **v6.0.2**, Arduino-ESP32 **v3.3.11**, both exercised in CI.
- Board support is a published managed component, `waveshare/esp32_c6_touch_amoled_2_06` (^2.0.0),
  so an ESP-IDF app is roughly `bsp_display_start()` and then LVGL 9.5.
- Examples: AXP2101 power telemetry, LVGL 9 demos, an esp-brookesia watch UI, QMI8658 motion, an
  audio spectrum analyser. Arduino side adds hello-world, GFX text, PCF85063 clock, IMU UI.
- Their LVGL example partitions the 16 MB as 8 MB app + 7 MB SPIFFS, flash mode QIO.

## Flashing

Native **USB-serial-JTAG** (the C6's own USB), so it enumerates as `/dev/ttyACM0` — a
`303a:1001` "Espressif USB JTAG/serial debug unit". There is no CH340-style USB-UART bridge,
and whole-flash reads are reliable as a result: this board's full 16 MB dumped in ~2 minutes with zero
retries, no chunking needed.

Auto-reset into download mode works, so no BOOT-hold is normally required. If it ever stops
responding: hold **BOOT (GPIO9)** while plugging in.

```sh
./tools/flash.sh detect                # chip, revision, flash size — and proves the port is live
./tools/flash.sh backup                # dated full 16 MB dump into backups/
./tools/flash.sh micropython           # backup, erase, write MicroPython at 0x0
./tools/flash.sh restore <image.bin>   # put a 16 MB dump back
```

MicroPython for a RISC-V ESP32 is written at **offset `0x0`**, not `0x1000`. (Classic Xtensa
ESP32 images go to `0x1000`; C3/C6 images go to `0x0`. Getting this wrong gives a board that
does nothing.)

### ⚠️ AXP2101 before anything else

The PMIC gates power rails. On AXP2101 boards it's common for peripherals to be dark until
firmware configures the PMIC — so a blank `i2c.scan()`, a dead panel, or a board that won't run
from battery are all *plausibly* "the PMIC was never set up" rather than a wiring or driver fault.
Vendor example `01_AXP2101` is the reference for what it expects. Unverified on this unit, but
check it first, because it's cheap to check and expensive to misdiagnose.

Battery: 3.7 V LiPo on an MX1.25 header, charge-managed by the AXP2101, which also reports voltage,
temperature and charge state over I²C. Normal LiPo care applies — it's a bare cell under a strap.

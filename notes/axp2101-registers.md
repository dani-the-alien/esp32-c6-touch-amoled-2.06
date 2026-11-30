# AXP2101 register state while the panel is working

Captured read-only over USB with **no battery connected**, while the
display was running. This is the reference for "a configuration known to power this panel".

This capture is the **no-battery, USB-powered** state; battery behaviour is documented further
down. It was taken under MicroPython, which never touches the PMIC. Whether these values are the
factory firmware's doing or the chip's own defaults is settled below: they are chip defaults.

```
      00 01 02 03 04 05 06 07 08 09 0A 0B 0C 0D 0E 0F
  00: 20 15 00 4A 00 00 00 00 04 00 00 00 00 00 00 00
  10: 34 00 08 03 65 06 04 00 0A 06 A1 00 00 00 09 00
  20: 04 00 06 3F 00 18 08 14 00 00 00 00 00 00 00 00
  30: 03 00 00 00 07 AF BF F2 00 00 00 00 00 00 00 00
  40: FF FC 5F 00 00 00 00 00 50 80 40 00 00 00 00 00
  50: 12 00 02 01 29 58 3E 4C 00 14 37 1E 02 58 00 00
  60: 02 05 08 15 03 02 01 E6 01 05 03 00 00 00 00 00
  70: 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00
  80: 0F 00 12 28 46 64 00 00 00 00 00 00 00 00 00 00
  90: FF 01 1C 1C 19 0D 07 17 0E 00 00 00 00 00 00 00
  A0: 00 35 00 EA 00 00 00 00 00 54 00 03 00 00 00 00
  B0..FF: all 00
```

## Decoded

| Reg | Value | Meaning |
|---|---|---|
| `0x03` | `0x4A` | chip ID — confirms AXP2101 |
| `0x00` | `0x20` | VBUS good (bit5). **Battery-present bit3 is clear** — no cell fitted |
| `0x01` | `0x15` | charger state `0b101` = not charging (consistent with no battery) |
| `0x30` | `0x03` | ADC enables: VBAT and TS on; **VBUS and VSYS ADC are off** |
| `0x80` | `0x0F` | DCDC1-4 enabled, DCDC5 off |
| `0x82` | `0x12` | DCDC1 = **3.3 V** (the main system rail) |
| `0x83` | `0x28` | DCDC2 = 0.9 V |
| `0x84` | `0x46` | DCDC3 = 1.2 V |
| `0x85` | `0x64` | DCDC4 = 1.8 V |
| `0x90` | `0xFF` | all eight LDOs in this register enabled (DLDO2's enable is REG `0x91` bit 0, also set — **nine** rails in total) |
| `0x92` | `0x1C` | ALDO1 = 3.3 V |
| `0x93` | `0x1C` | ALDO2 = 3.3 V |
| `0x94` | `0x19` | ALDO3 = 3.0 V |
| `0x95` | `0x0D` | ALDO4 = 1.8 V |
| `0x96` | `0x07` | BLDO1 = 1.2 V |
| `0x97` | `0x17` | BLDO2 = 2.8 V |
| `0x98` | `0x0E` | **CPUSLDO = 1.2 V** (this rail steps in 50 mV, not 100 mV) |
| `0x99` / `0x9A` | `0x00` | DLDO1 / DLDO2 at their 500 mV minimum — presumably unused here |
| `0x64` | `0x03` | charge target voltage = 4.2 V |
| `0xA4` | `0x00` | fuel gauge 0% — no battery |

LDO voltages decode as `0.5 V + n x 0.1 V`, **except CPUSLDO, which uses 50 mV steps**. DCDC1 is
`1.5 V + n x 0.1 V`. DCDC2-4 use their own piecewise formulas (10 mV steps, then 20 mV) which
this table does not spell out.

⚠️ **Easy mistake, and one this repo originally made:** REG `0x90` bit 6 is **CPUSLDO**, not a
DLDO. That shifts DLDO1 to bit 7 and pushes DLDO2's enable into REG `0x91` bit 0, and the
voltage registers shift with them. Verified against XPowersLib and re-read on hardware.

## Confirmed live readings

With `board/axp2101.py` (pure MicroPython over I2C — the PMIC needs no custom firmware):

```
VBUS present : True        charge state : not-charging
battery      : none fitted charge target: 4200 mV
VBAT 1958 mV   VBUS 5009 mV   VSYS 3696 mV
```

VBAT is meaningless with no cell fitted; it floats and jumps between readings. VBUS at 5.0 V and
VSYS at 3.7 V are both exactly right for USB operation.

## Why this matters

The vendor's own `01_AXP2101` example has **every rail call commented out** — it configures only
measurement, charge current and interrupts. So Waveshare never sets these rails in software,
which is good evidence the values above are the chip's defaults rather than something an
application must reproduce.

## Power key — confirmed on hardware

The PWR button is not a GPIO; it reaches the CPU only as a PMIC interrupt. Bit positions in
REG `0x49`, verified 2026-11-29 by clearing the latches and pressing the button:

| Bit | Event |
|---|---|
| 0 | key released (positive edge) |
| 1 | key pressed (negative edge) |
| 2 | long press |
| 3 | short press |
| 6 / 7 | VBUS removed / inserted |

A short press latched exactly `0x0B` (bits 0, 1, 3) with the long-press bit clear. Bits latch
until written back with 1s, so polling slowly never misses a press — it only coalesces them.

## Resolved — the rails are hardware defaults

A true power cycle was performed on 2026-11-29: USB unplugged with no battery fitted, left off,
replugged (the USB passthrough was cycled too, so the board re-enumerated as a new device).

**The test is self-verifying.** Before the cycle the driver had set `REG 0x30` to `0x0F` to
enable the VBUS/VSYS ADCs. Afterwards it read `0x03` — the factory value. The PMIC therefore
genuinely lost its state and reloaded defaults, rather than riding through the gap on a reservoir
cap. Without that marker the result would have been unfalsifiable.

Diffing all 256 registers before vs after, **only two rows changed, both expected**:

| Row | Before | After | Why |
|---|---|---|---|
| `0x30` | `0F ... 13 8F 0E 73` | `03 ... 00 00 00 00` | ADC enable back to default; VBUS/VSYS data zero because those channels are off again |
| `0x40` | `... 00 0B 00` | `... 40 80 40` | IRQ latches: the `0x0B` from the button test replaced by `vbus-inserted` from the replug |

Everything else is **byte-for-byte identical** — including the two that matter:

- `0x80 = 0x0F` — DCDC1-4 enabled, DCDC1 still 3.3 V
- `0x90 = 0xFF` plus `0x91 = 0x01` — all nine LDOs enabled, all at the same voltages

Confirmed at the glass, not just in registers: after the cold boot, with nothing having written
to the PMIC, `amoled.Display()` + `fill()` put a white rectangle on a green field on the panel
(80 ms, same as warm). Worth stating why that check was necessary — a `fill()` can return
cleanly even into a dead panel, because the SPI DMA completes whether or not the display is
powered. Only a human looking at it closes that gap.

**Conclusion: no PMIC configuration is needed to bring up this board or its display on USB.**
The rails come up by themselves, which is why Waveshare's own example leaves every rail call
commented out. A driver only needs to *read* the PMIC for telemetry; writing rails is optional
and best avoided.

## Battery — verified 2026-11-29

A LiPo was fitted and the PMIC picked it up immediately, with no configuration:

```
battery      : present          charge state : constant-current
VBAT 4053 mV   VBUS 4955 mV   VSYS 4234 mV   fuel gauge : 74 %
latched      : ..., bat-inserted, ...
```

Charging works out of the box at the factory 4.2 V target — the fuel gauge climbed 72% -> 74%
over a few minutes of observation, and `bat-inserted` latched as expected. Still unverified:
behaviour at a low state of charge, and brown-out.

## Gotcha: ADC channels read 0 until they have converted

`vbus_mv()` / `vsys_mv()` return **0**, not an error, if read before the newly enabled channel
has produced a sample — which is indistinguishable from a dead rail, and did cause one wrong
diagnosis here.

Re-enabling a channel on an already-running ADC settles in **1-2 ms** (measured over three
trials). But the first read after the PMIC itself has cold-started took far longer. A fixed
50 ms delay was therefore not enough, and the fix is not a bigger constant: `enable_adc()` polls
until **VSYS** reads non-zero, because VSYS is always live whenever the chip is running. Typical
init+settle is now 3 ms.

## Gotcha: VBUS does not read 0 when USB is unplugged

It rails to near **full scale** — `16376 mV` of a 14-bit range, observed on battery. So a raw
VBUS reading can never be used as a "is USB attached" test, nor as the ADC-ready signal above.
`vbus_mv()` gates on the presence bit in `REG 0x00` and returns 0 when VBUS is absent; the raw
value is still available via `_r14(0x38)` if you want to see it.

An earlier note here claimed VBUS "legitimately reads 0 on battery" — that was wrong, and it was
only caught by running on battery for real.

## Running on battery — verified 2026-11-29

USB unplugged, board untethered, read over WiFi:

```
VBUS present : False -> vbus_mv() 0 mV   (raw ADC 16376 mV)
battery      : not-charging, 75%, VBAT 3913 mV, VSYS 3910 mV
latched      : ..., vbus-removed, ...
```

VSYS tracks VBAT closely on battery, and held **3916 mV while actively driving the panel**. The
display runs untethered with no PMIC configuration, same as on USB.


# Firmware provenance

CI builds the firmware on every push and attaches it to tagged releases; nothing binary is
committed here. This file records how a build is put together and what it is not.

## `micropython-amoled-v1.29.0.bin`

Custom MicroPython v1.29.0 for this board with the `amoled` display module compiled in, built
from `../mpy/` (see the top-level README for the API, the version pins and the MicroPython-tree
edits `build.sh` applies).

The hash changes on every rebuild, so check a binary against the `SHA256SUMS.amoled` published
beside it rather than against any value written into documentation.

Built against ESP-IDF v5.5.2 (MicroPython v1.29.0's recommended version) with
`espressif/esp_lcd_sh8601` pinned to `~2.0.1`, and Waveshare's own CO5300 init sequence. The
board definition sets 16 MB flash, giving a ~14 MB filesystem.

Reproducible only in the loose sense: `build.sh` builds against whatever MicroPython checkout
`MPY_DIR` points at, and lets the IDF component manager re-resolve `~2.0.1` at build time, and it leaves the
MicroPython tree modified (including `lockfiles/dependencies.lock.esp32c6`). The firmware is
labelled `v1.29.0` from `git describe` even though the tree is dirty. Treat the hash as
identifying one build, not as a reproducible-build guarantee.

Write it at offset **`0x0`** — it is a merged image, not the app-only `micropython.bin` beside it
in the build directory:

```sh
../tools/flash.sh custom micropython-amoled-v1.29.0.bin          # erases the chip first
../tools/flash.sh custom --keep-fs micropython-amoled-*.bin      # firmware only, keeps files
```

**Verified on hardware**: display, PMIC, WiFi and WebREPL all exercised on a real board.
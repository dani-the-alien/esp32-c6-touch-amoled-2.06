#!/usr/bin/env bash
# Build MicroPython for the Waveshare ESP32-C6-Touch-AMOLED-2.06 with the `amoled` display
# module compiled in. Produces firmware/micropython-amoled-<ver>.bin in this repo.
#
# Needs an ESP-IDF checkout with the esp32c6 toolchain installed:
#   git clone -b v5.5.2 --depth 1 --recursive https://github.com/espressif/esp-idf.git ~/esp/esp-idf
#   ~/esp/esp-idf/install.sh esp32c6
set -euo pipefail

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO="$(dirname "$HERE")"

IDF_DIR="${IDF_DIR:-$HOME/esp/esp-idf}"
MPY_DIR="${MPY_DIR:-$HOME/dev/micropython}"
BOARD=WAVESHARE_ESP32_C6_TOUCH_AMOLED_2_06

die() { echo "error: $*" >&2; exit 1; }

[[ -f "$IDF_DIR/export.sh" ]] || die "no ESP-IDF at $IDF_DIR (set IDF_DIR)"
[[ -d "$MPY_DIR/ports/esp32" ]] || die "no MicroPython checkout at $MPY_DIR (set MPY_DIR)"

# Two edits to the MicroPython tree, both idempotent.
#
# User C module sources are compiled as part of the port's main IDF component, so they only see
# that component's include path. esp_lcd is not in MicroPython's IDF_COMPONENTS list and
# esp_lcd_sh8601 is not an IDF component at all, so neither header is reachable from a stock tree.
patch_tree() {
    local common="$MPY_DIR/ports/esp32/esp32_common.cmake"
    local manifest="$MPY_DIR/ports/esp32/main/idf_component.yml"

    if ! grep -qE '^\s+esp_lcd$' "$common"; then
        # Insert into the IDF_COMPONENTS list, immediately before its esp_mm entry.
        python3 -I - "$common" <<'PY'
import sys
path = sys.argv[1]
src = open(path).read()
needle = "    esp_mm\n"
assert needle in src, "IDF_COMPONENTS layout changed; patch by hand"
open(path, "w").write(src.replace(needle, "    esp_lcd\n" + needle, 1))
PY
        echo "patched: esp_lcd added to IDF_COMPONENTS"
    fi

    if ! grep -q "esp_lcd_sh8601" "$manifest"; then
        printf '  espressif/esp_lcd_sh8601: "~2.0.1"\n' >> "$manifest"
        echo "patched: esp_lcd_sh8601 added to main/idf_component.yml"
    fi
}

patch_tree

# shellcheck disable=SC1091
source "$IDF_DIR/export.sh" >/dev/null

cd "$MPY_DIR"
make -C mpy-cross -j"$(nproc)" >/dev/null

cd "$MPY_DIR/ports/esp32"
make submodules BOARD_DIR="$HERE/board/$BOARD" >/dev/null
make -j"$(nproc)" \
    BOARD_DIR="$HERE/board/$BOARD" \
    USER_C_MODULES="$HERE/amoled/micropython.cmake"

BUILD_DIR="$MPY_DIR/ports/esp32/build-$BOARD"
[[ -f "$BUILD_DIR/firmware.bin" ]] || die "build produced no firmware.bin"

VER=$(git -C "$MPY_DIR" describe --tags --always 2>/dev/null || echo unknown)
mkdir -p "$REPO/firmware"
OUT="$REPO/firmware/micropython-amoled-$VER.bin"
cp "$BUILD_DIR/firmware.bin" "$OUT"
# Rewritten, not appended, and with a bare filename so `sha256sum -c` works from firmware/.
( cd "$REPO/firmware" && sha256sum "$(basename "$OUT")" > SHA256SUMS.amoled && cat SHA256SUMS.amoled )

echo
echo "built: $OUT"
echo "flash with: $REPO/tools/flash.sh custom $OUT"

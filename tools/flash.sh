#!/usr/bin/env bash
# esptool wrapper for the Waveshare ESP32-C6-Touch-AMOLED-2.06 watch board.
# Read-only by default: every destructive command asks for confirmation first.
set -euo pipefail

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT="$(dirname "$HERE")"
VENV="$HERE/venv"
ESPTOOL="$VENV/bin/esptool"
FLASH_SIZE=0x1000000   # 16 MB

# MicroPython on a RISC-V ESP32 (C3/C6) loads at 0x0, NOT the 0x1000 used by the classic
# classic Xtensa ESP32 images. Writing it to 0x1000 produces a board that never boots.
MP_OFFSET=0x0

die() { echo "error: $*" >&2; exit 1; }

[[ -x "$ESPTOOL" ]] || die "no esptool in $VENV — run: python3 -m venv $VENV && $VENV/bin/pip install esptool mpremote"

# A stale /dev/ttyACM* survives unplugging, and lsusb plus the whole sysfs tree keep insisting the
# board is attached. Opening the node is the only check that tells the truth. O_NONBLOCK with no
# pyserial means DTR/RTS are untouched, so this does not reset a running board.
port_is_real() {
  python3 -I -c "
import os,sys
try:
    os.close(os.open(sys.argv[1], os.O_RDWR|os.O_NOCTTY|os.O_NONBLOCK))
except OSError as e:
    sys.exit(f'{e}')
" "$1"
}

find_port() {
  if [[ -n "${WATCH_PORT:-}" ]]; then
    port_is_real "$WATCH_PORT" || die "WATCH_PORT=$WATCH_PORT is not a live port (stale node, or wrong path)"
    echo "$WATCH_PORT"; return
  fi
  local found=()
  for p in /dev/ttyACM*; do [[ -e "$p" ]] && port_is_real "$p" 2>/dev/null && found+=("$p"); done
  case ${#found[@]} in
    0) die "no live serial port. Check the cable, and remember a stale node lies — nothing opened." ;;
    1) echo "${found[0]}" ;;
    *) die "multiple live ports (${found[*]}). Set WATCH_PORT explicitly — another board may also be attached." ;;
  esac
}

cmd_detect() {
  local port; port=$(find_port)
  echo "port: $port"
  "$ESPTOOL" --port "$port" flash-id
  echo
  echo "Expect: ESP32-C6, 16MB flash. Anything else and you are talking to a different board."
}

cmd_backup() {
  local port; port=$(find_port)
  local mac stamp out
  # esptool prints BASE MAC twice (header and MAC section); take one.
  mac=$("$ESPTOOL" --port "$port" read-mac 2>/dev/null | awk '/BASE MAC/{print $3; exit}' | tr -d ':' | tr '[:upper:]' '[:lower:]')
  [[ -n "$mac" ]] || mac=unknown
  stamp=$(date +%Y%m%d-%H%M%S)
  out="$ROOT/backups/watch-${mac}-${stamp}-16MB.bin"
  mkdir -p "$ROOT/backups"
  echo "dumping 16 MB -> $out"
  "$ESPTOOL" --port "$port" read-flash 0x0 "$FLASH_SIZE" "$out"
  sha256sum "$out"
}

cmd_restore() {
  local img="${1:-}"
  [[ -f "$img" ]] || die "usage: flash.sh restore <image.bin>"
  local size; size=$(stat -c %s "$img")
  [[ "$size" -eq $((FLASH_SIZE)) ]] || die "$img is $size bytes, expected $((FLASH_SIZE)) — that is not a full-flash dump"
  local port; port=$(find_port)
  echo "restoring $img to $port at 0x0 (whole chip)"
  read -rp "this overwrites everything on the board. type yes: " ok
  [[ "$ok" == yes ]] || die "aborted"
  "$ESPTOOL" --port "$port" write-flash 0x0 "$img"
}

cmd_micropython() {
  # A glob array rather than `ls | tail`: the pipeline's exit status is tail's, so a `|| die`
  # after it could never fire, and it mishandles awkward filenames.
  local imgs=("$ROOT"/firmware/ESP32_GENERIC_C6-*.bin)
  local img="${imgs[-1]}"
  [[ -f "$img" ]] || die "no MicroPython image in firmware/"
  echo "about to replace everything on the board with $(basename "$img")."
  echo "the stock image carries a speech model and two apps that Waveshare does not publish"
  echo "as a single blob — a backup is taken first, keep it."
  read -rp "type yes: " ok
  [[ "$ok" == yes ]] || die "aborted"
  cmd_backup
  local port; port=$(find_port)
  "$ESPTOOL" --port "$port" erase-flash
  "$ESPTOOL" --port "$port" write-flash "$MP_OFFSET" "$img"
  echo
  echo "done. MicroPython should be at $MP_OFFSET. REPL: $VENV/bin/mpremote connect $port repl"
  echo "first things worth checking, in this order:"
  echo "  import machine; machine.I2C(0, scl=machine.Pin(7), sda=machine.Pin(8)).scan()"
  echo "  import bluetooth, gc; b=bluetooth.BLE(); b.active(True); print(b.config('mac'), gc.mem_free())"
}

cmd_custom() {
  local keep_fs=0
  if [[ "${1:-}" == "--keep-fs" ]]; then keep_fs=1; shift; fi
  local img="${1:-}"
  [[ -f "$img" ]] || die "usage: flash.sh custom [--keep-fs] <firmware.bin>"

  # MicroPython's esp32 build emits a merged image (bootloader + partition table + app) that is
  # written at 0x0, unlike the app-only micropython.bin next to it in the build directory.
  #
  # The erase is not optional on a first install. write-flash only clears the span it writes
  # (~2 MB), and MicroPython registers its filesystem over everything above 0x200000 — so
  # whatever the previous firmware left up there gets mounted as a filesystem and fails with
  # "filesystem appears to be corrupted" on every boot. Use --keep-fs only to update firmware on
  # a board that already holds a MicroPython filesystem worth preserving.
  echo "about to replace everything on the board with $(basename "$img")."
  if [[ $keep_fs -eq 1 ]]; then
    echo "--keep-fs: NOT erasing; only valid if a MicroPython filesystem is already there."
  fi
  read -rp "type yes: " ok
  [[ "$ok" == yes ]] || die "aborted"
  cmd_backup
  local port; port=$(find_port)
  if [[ $keep_fs -eq 0 ]]; then
    "$ESPTOOL" --port "$port" erase-flash
  fi
  "$ESPTOOL" --port "$port" write-flash "$MP_OFFSET" "$img"
  echo
  echo "done. REPL: $VENV/bin/mpremote connect $port repl"
}

cmd_erase() {
  local port; port=$(find_port)
  read -rp "erase the whole 16 MB chip on $port? type yes: " ok
  [[ "$ok" == yes ]] || die "aborted"
  "$ESPTOOL" --port "$port" erase-flash
}

case "${1:-}" in
  detect)      cmd_detect ;;
  backup)      cmd_backup ;;
  restore)     shift; cmd_restore "$@" ;;
  micropython) cmd_micropython ;;
  custom)      shift; cmd_custom "$@" ;;
  erase)       cmd_erase ;;
  *) cat <<EOF
usage: flash.sh <command>

  detect              chip + flash id, and prove the port is really alive
  backup              dated full 16 MB dump into backups/
  restore <image>     write a full 16 MB dump back (asks first)
  micropython         backup, erase, write firmware/ESP32_GENERIC_C6-*.bin at $MP_OFFSET (asks first)
  custom [--keep-fs] <firmware>
                      backup, erase, write a merged firmware image at $MP_OFFSET (asks first)
                      use this for firmware/micropython-amoled-*.bin
                      --keep-fs skips the erase, to update firmware and keep the filesystem
  erase               erase the whole chip (asks first)

Set WATCH_PORT to pick the port when more than one board is attached.
EOF
     exit 1 ;;
esac

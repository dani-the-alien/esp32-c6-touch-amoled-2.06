#!/usr/bin/env bash
# mpremote wrapper for the watch board.
set -euo pipefail

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT="$(dirname "$HERE")"
MPR="$HERE/venv/bin/mpremote"

die() { echo "error: $*" >&2; exit 1; }
[[ -x "$MPR" ]] || die "no mpremote in $HERE/venv"

port_is_real() {
  python3 -I -c "
import os,sys
try: os.close(os.open(sys.argv[1], os.O_RDWR|os.O_NOCTTY|os.O_NONBLOCK))
except OSError as e: sys.exit(str(e))
" "$1"
}

find_port() {
  if [[ -n "${WATCH_PORT:-}" ]]; then echo "$WATCH_PORT"; return; fi
  local f=()
  for p in /dev/ttyACM*; do [[ -e "$p" ]] && port_is_real "$p" 2>/dev/null && f+=("$p"); done
  [[ ${#f[@]} -eq 1 ]] || die "need exactly one live port, found ${#f[@]}; set WATCH_PORT"
  echo "${f[0]}"
}

# mpremote can fail with "could not enter raw repl" on the first attempt right after the board
# re-enumerates. Probe the link first and retry only that -- retrying the caller's command would
# re-run side-effecting scripts, which is exactly what you don't want from a failed `run`.
mpr() {
  local port; port=$(find_port)
  local n=0
  until "$MPR" connect "$port" exec "pass" >/dev/null 2>&1; do
    n=$((n+1)); [[ $n -ge 3 ]] && die "cannot reach the board on $port after 3 attempts"
    sleep 2
  done
  "$MPR" connect "$port" "$@"
}

# Files that live on the board's filesystem. secrets.py and webrepl_cfg.py are generated and
# gitignored; boot.py must be last so the board is only told to auto-connect once the modules
# it imports are already there.
LIBS=(wifi_config.py webrepl_cfg.py wifinet.py axp2101.py axp_dump.py boot.py)

case "${1:-}" in
  libs)
    for f in "${LIBS[@]}"; do
      [[ -f "$ROOT/board/$f" ]] || die "missing board/$f"
      echo "-> $f"; mpr fs cp "$ROOT/board/$f" ":$f"
    done
    echo "deployed; reset the board to apply boot.py"
    ;;
  run)   shift; [[ $# -ge 1 ]] || die "usage: deploy.sh run <file>"; mpr run "$1" ;;
  main)  shift; [[ $# -ge 1 ]] || die "usage: deploy.sh main <file>"; mpr fs cp "$1" :main.py ;;
  get)   shift; [[ $# -ge 2 ]] || die "usage: deploy.sh get <remote> <local>"; mpr fs cp ":$1" "$2" ;;
  ls)    mpr fs ls ;;
  repl)  mpr repl ;;
  reset) mpr reset ;;   # mpremote reset is a hard reset, not a soft one
  wifi)  mpr exec "import wifinet; print(wifinet.status())" ;;
  *) cat <<EOF
usage: deploy.sh <command>

  libs          copy ${LIBS[*]} onto the board
  run <file>    run a local script on the board without storing it
  main <file>   install a local script as main.py (autostarts)
  get <f> <to>  copy a file off the board
  ls            list the board filesystem
  repl          interactive REPL
  reset         hard reset
  wifi          print WiFi status

Set WATCH_PORT when more than one board is attached.
Over WiFi instead of USB: tools/venv/bin/python tools/wrepl.py "print('hi')"
EOF
     exit 1 ;;
esac

#!/usr/bin/env python3
"""Run MicroPython code on the watch over WebREPL, the way mpremote does it over serial.

WebREPL is a plain REPL carried over a WebSocket on port 8266, so this authenticates, switches
the board into raw REPL and submits code there. Raw REPL is what makes the output clean: the
friendly REPL echoes input and decorates it with prompts, which has to be unpicked afterwards.

    tools/venv/bin/python tools/wrepl.py "import amoled; print(amoled.WIDTH)"
    tools/venv/bin/python tools/wrepl.py --file board/axp2101.py
    tools/venv/bin/python tools/wrepl.py --host 192.168.1.50 "print('hi')"

The password comes from board/secrets.py unless --password is given.
"""

import argparse
import os
import sys
import time

import websocket

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)


def load_defaults():
    host, password = None, None
    path = os.path.join(REPO, "board", "wifi_config.py")
    ns = {}
    if os.path.exists(path):
        with open(path) as f:
            exec(f.read(), ns)  # noqa: S102 - local generated config, not user input
        host = ns.get("IP")
        password = ns.get("WEBREPL_PASSWORD")
    return host, password


class WebREPL:
    def __init__(self, host, password, port=8266, timeout=10):
        self.ws = websocket.create_connection("ws://%s:%d/" % (host, port), timeout=timeout)
        self._expect(b"Password:")
        self.ws.send((password + "\r\n"))
        banner = self._read_until(b">>> ", timeout=timeout)
        if b"denied" in banner or b"Access denied" in banner:
            raise SystemExit("webrepl: access denied (wrong password)")

    def _recv(self):
        d = self.ws.recv()
        return d.encode() if isinstance(d, str) else d

    def _read_until(self, marker, timeout=10):
        buf = b""
        t0 = time.time()
        while marker not in buf:
            if time.time() - t0 > timeout:
                raise TimeoutError("waiting for %r, got %r" % (marker, buf[-200:]))
            buf += self._recv()
        return buf

    def _expect(self, marker, timeout=10):
        return self._read_until(marker, timeout)

    def exec(self, code, timeout=30):
        """Submit code in raw REPL. Returns (stdout, stderr)."""
        self.ws.send("\r\x01")                       # ctrl-A: enter raw REPL
        self._read_until(b"raw REPL; CTRL-B to exit\r\n>")
        self.ws.send(code + "\x04")                  # ctrl-D: execute
        self._read_until(b"OK", timeout=timeout)
        out = self._read_until(b"\x04>", timeout=timeout)
        body = out[: out.index(b"\x04>")]
        stdout, _, stderr = body.partition(b"\x04")
        return stdout.decode(errors="replace"), stderr.decode(errors="replace")

    def put(self, local, remote, timeout=60):
        """Write a local file onto the board. Sent as base64 in chunks because the raw REPL takes
        a line of source at a time, and binary straight through it would be mangled."""
        import base64

        import hashlib

        with open(local, "rb") as f:
            data = f.read()
        want = hashlib.sha256(data).hexdigest()
        tmp = remote + ".part"

        # Upload to a temp name and rename only once the hash matches, so an interrupted push
        # can never leave a truncated boot.py behind.
        _, err = self.exec("f=open(%r,'wb')" % tmp, timeout=timeout)
        if err.strip():
            return "", err
        step = 1024
        for i in range(0, len(data), step):
            b64 = base64.b64encode(data[i:i + step]).decode()
            _, err = self.exec(
                "import binascii; f.write(binascii.a2b_base64(%r))" % b64, timeout=timeout)
            if err.strip():
                self.exec("f.close()", timeout=timeout)
                return "", err
        self.exec("f.close()", timeout=timeout)

        got, err = self.exec(
            "import hashlib, binascii\n"
            "h=hashlib.sha256()\n"
            "f=open(%r,'rb')\n"
            "while True:\n"
            "    b=f.read(512)\n"
            "    if not b: break\n"
            "    h.update(b)\n"
            "f.close()\n"
            "print(binascii.hexlify(h.digest()).decode())" % tmp, timeout=timeout)
        if err.strip():
            return "", err
        if got.strip() != want:
            return "", "hash mismatch for %s: board has %s, expected %s\n" % (
                remote, got.strip()[:16], want[:16])
        _, err = self.exec("import os\ntry: os.remove(%r)\nexcept OSError: pass\nos.rename(%r, %r)"
                           % (remote, tmp, remote), timeout=timeout)
        if err.strip():
            return "", err
        return "%s: %d bytes, sha256 verified\n" % (remote, len(data)), ""

    def close(self):
        try:
            self.ws.send("\r\x02")                   # ctrl-B: back to friendly REPL
            self.ws.close()
        except Exception:
            pass


def main():
    dh, dp = load_defaults()
    ap = argparse.ArgumentParser()
    ap.add_argument("code", nargs="?", help="Python to run on the board")
    ap.add_argument("--file", help="run a local .py file on the board")
    ap.add_argument("--put", nargs=2, metavar=("LOCAL", "REMOTE"),
                    help="copy a local file onto the board over WiFi")
    ap.add_argument("--host", default=dh)
    ap.add_argument("--password", default=dp)
    ap.add_argument("--timeout", type=float, default=30)
    a = ap.parse_args()

    if not a.host or not a.password:
        sys.exit("no host/password: create board/wifi_config.py or pass --host/--password")
    if a.put:
        r = WebREPL(a.host, a.password, timeout=a.timeout)
        try:
            out, err = r.put(a.put[0], a.put[1], timeout=a.timeout)
        finally:
            r.close()
    else:
        code = open(a.file).read() if a.file else a.code
        if not code:
            sys.exit("nothing to run: give CODE, --file or --put")
        r = WebREPL(a.host, a.password, timeout=a.timeout)
        try:
            out, err = r.exec(code, timeout=a.timeout)
        finally:
            r.close()
    if out:
        sys.stdout.write(out)
    if err.strip():
        sys.stderr.write(err)
        sys.exit(1)


if __name__ == "__main__":
    main()

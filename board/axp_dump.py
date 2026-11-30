# Dump every AXP2101 register as a flat hex table, for diffing one machine state against another
# (notably before vs after a true power cycle). Read-only.
#
#   tools/venv/bin/mpremote connect /dev/ttyACM0 run board/axp_dump.py

import machine


def main(scl=7, sda=8, addr=0x34):
    i2c = machine.I2C(0, scl=machine.Pin(scl), sda=machine.Pin(sda), freq=100000)
    for base in range(0x00, 0x100, 16):
        vals = []
        for r in range(base, base + 16):
            try:
                vals.append("%02X" % i2c.readfrom_mem(addr, r, 1)[0])
            except Exception:
                vals.append("--")
        print("%02X: %s" % (base, " ".join(vals)))


if __name__ == "__main__":
    main()

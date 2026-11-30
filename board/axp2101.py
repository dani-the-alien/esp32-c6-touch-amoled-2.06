# AXP2101 power-management driver for the Waveshare ESP32-C6-Touch-AMOLED-2.06.
#
# Pure MicroPython over I2C — no custom firmware needed, unlike the display. This is the chip
# that owns the battery, charging, the power rails and the PWR button (which is NOT a GPIO on
# this board: it is wired to the PMIC's PWRKEY and only readable through here).
#
# Register meanings and voltage decoding follow XPowersLib and were cross-checked against a live
# dump of a working board; see notes/axp2101-registers.md.

import time

from micropython import const

ADDR = const(0x34)

_REG_STATUS1 = const(0x00)
_REG_STATUS2 = const(0x01)
_REG_CHIP_ID = const(0x03)
_REG_ADC_EN = const(0x30)
_REG_VBAT_H = const(0x34)
_REG_TS_H = const(0x36)
_REG_VBUS_H = const(0x38)
_REG_VSYS_H = const(0x3A)
_REG_IRQ_EN0 = const(0x40)
_REG_IRQ_STS0 = const(0x48)
_REG_CHG_CURR = const(0x62)
_REG_CHG_VOLT = const(0x64)
_REG_DCDC_EN = const(0x80)
_REG_DCDC1_V = const(0x82)
_REG_LDO_EN0 = const(0x90)
_REG_LDO_EN1 = const(0x91)
_REG_ALDO1_V = const(0x92)
_REG_FUEL_PCT = const(0xA4)

CHIP_ID = const(0x4A)

# Charger state, REG 0x01 bits [2:0].
CHARGE_STATES = (
    "trickle", "pre-charge", "constant-current", "constant-voltage",
    "done", "not-charging", "reserved-6", "reserved-7",
)

# Rail -> (enable register, enable bit, voltage register, mV per step).
# Note the two easy mistakes here, both confirmed against XPowersLib: bit 6 of REG 0x90 is
# CPUSLDO rather than a DLDO, which shifts DLDO1 to bit 7 and pushes DLDO2's enable out into
# REG 0x91; and CPUSLDO steps in 50 mV, not the 100 mV every other LDO uses.
_LDO_RAILS = (
    ("ALDO1",   _REG_LDO_EN0, 0, 0x92, 100),
    ("ALDO2",   _REG_LDO_EN0, 1, 0x93, 100),
    ("ALDO3",   _REG_LDO_EN0, 2, 0x94, 100),
    ("ALDO4",   _REG_LDO_EN0, 3, 0x95, 100),
    ("BLDO1",   _REG_LDO_EN0, 4, 0x96, 100),
    ("BLDO2",   _REG_LDO_EN0, 5, 0x97, 100),
    ("CPUSLDO", _REG_LDO_EN0, 6, 0x98, 50),
    ("DLDO1",   _REG_LDO_EN0, 7, 0x99, 100),
    ("DLDO2",   _REG_LDO_EN1, 0, 0x9A, 100),
)

CHARGE_TARGET_MV = {1: 4000, 2: 4100, 3: 4200, 4: 4350, 5: 4400}

# IRQ status bits, REG 0x48/0x49/0x4A. The power-key bits in the middle byte were confirmed on
# hardware 2026-11-29: a short press latched exactly bits 0, 1 and 3 (pressed, released, short)
# and left the long-press bit clear.
_IRQ_NAMES = (
    ("bat-under-temp", "bat-over-temp", "bat-chg-under-temp", "bat-chg-over-temp",
     "gauge-new-soc", "wdt-timeout", "warn-level1", "warn-level2"),
    ("pkey-released", "pkey-pressed", "pkey-long", "pkey-short",
     "bat-removed", "bat-inserted", "vbus-removed", "vbus-inserted"),
    ("chg-done", "chg-start", "die-over-temp", "chg-timer",
     "bat-over-voltage", "irq2-bit5", "irq2-bit6", "irq2-bit7"),
)


class AXP2101:
    def __init__(self, i2c, addr=ADDR, enable_adc=True):
        self.i2c = i2c
        self.addr = addr
        cid = self._r8(_REG_CHIP_ID)
        if cid != CHIP_ID:
            raise OSError("not an AXP2101 at 0x%02x (chip id 0x%02x)" % (addr, cid))
        if enable_adc:
            self.enable_adc()

    def _r8(self, reg):
        return self.i2c.readfrom_mem(self.addr, reg, 1)[0]

    def _w8(self, reg, val):
        self.i2c.writeto_mem(self.addr, reg, bytes([val & 0xFF]))

    def _r14(self, reg):
        """ADC results are 14-bit big-endian: 6 low bits of the high byte, then the low byte."""
        d = self.i2c.readfrom_mem(self.addr, reg, 2)
        return ((d[0] & 0x3F) << 8) | d[1]

    def enable_adc(self, settle_ms=400):
        """Turn on the VBUS and VSYS ADCs. The factory state leaves only VBAT and TS enabled, so
        vbus_mv()/vsys_mv() read zero until this runs. Writes only to the ADC-enable register —
        it touches no power rail.

        A newly enabled channel needs a conversion before it reads anything but zero. Re-enabling
        a channel on a running ADC settles in 1-2 ms, but the first read after the PMIC itself
        has cold-started has been seen to take far longer, which looks exactly like a dead rail.
        So poll rather than assume a fixed delay, using VSYS as the ready signal: VSYS is always
        live whenever the chip is running. VBUS is unusable here — with no USB attached its raw
        ADC rails to near full scale rather than reading 0."""
        cur = self._r8(_REG_ADC_EN)
        want = cur | 0x0D
        if want == cur:
            return
        self._w8(_REG_ADC_EN, want)
        t0 = time.ticks_ms()
        while time.ticks_diff(time.ticks_ms(), t0) < settle_ms:
            if self._r14(_REG_VSYS_H):
                return True
            time.sleep_ms(2)
        return False  # caller can tell the ADC never produced a sample

    # ---- status -------------------------------------------------------------

    def vbus_present(self):
        return bool(self._r8(_REG_STATUS1) & 0x20)

    def battery_present(self):
        return bool(self._r8(_REG_STATUS1) & 0x08)

    def charge_state(self):
        return CHARGE_STATES[self._r8(_REG_STATUS2) & 0x07]

    def battery_mv(self):
        """Meaningless with no cell fitted — the reading floats and jumps around."""
        return self._r14(_REG_VBAT_H)

    def vbus_mv(self):
        """0 when no USB is attached. The raw ADC does not read 0 with VBUS absent — it rails to
        near full scale (~16376 mV of a 14-bit range), which is meaningless and looks alarming in
        a report, so it is gated on the presence bit."""
        if not self.vbus_present():
            return 0
        return self._r14(_REG_VBUS_H)

    def vsys_mv(self):
        return self._r14(_REG_VSYS_H)

    def battery_percent(self):
        """The PMIC's own fuel gauge. Reads 0 with no cell fitted."""
        return self._r8(_REG_FUEL_PCT)

    def charge_target_mv(self):
        return CHARGE_TARGET_MV.get(self._r8(_REG_CHG_VOLT) & 0x07)

    # ---- rails --------------------------------------------------------------

    def rails(self):
        """Every LDO with its enable state and voltage, plus DCDC1 (the 3.3 V system rail).
        Read-only: handy for confirming the panel's supply is actually up."""
        out = {}
        cache = {}
        for name, en_reg, bit, vreg, step in _LDO_RAILS:
            if en_reg not in cache:
                cache[en_reg] = self._r8(en_reg)
            mv = 500 + (self._r8(vreg) & 0x1F) * step
            out[name] = (bool(cache[en_reg] & (1 << bit)), mv)
        dc = self._r8(_REG_DCDC_EN)
        out["DCDC1"] = (bool(dc & 0x01), 1500 + (self._r8(_REG_DCDC1_V) & 0x1F) * 100)
        return out

    # ---- power key ----------------------------------------------------------

    def irq_status(self):
        """Raw IRQ status bytes. The PWR button appears here and nowhere else — there is no GPIO
        for it on this board."""
        return tuple(self.i2c.readfrom_mem(self.addr, _REG_IRQ_STS0, 3))

    def events(self):
        """Latched events by name. Bits stay set until clear_irq(), so polling slowly is fine:
        a press is never missed, only coalesced."""
        out = []
        for i, b in enumerate(self.irq_status()):
            for bit in range(8):
                if b & (1 << bit):
                    out.append(_IRQ_NAMES[i][bit])
        return out

    def pressed_short(self):
        return bool(self.irq_status()[1] & 0x08)

    def pressed_long(self):
        return bool(self.irq_status()[1] & 0x04)

    def clear_irq(self, status=None):
        """Clear latched events. Bits are write-1-to-clear, so this writes back exactly the bits
        that were read rather than a blanket 0xFF -- otherwise anything that latches between the
        read and the clear is silently thrown away."""
        if status is None:
            status = self.irq_status()
        self.i2c.writeto_mem(self.addr, _REG_IRQ_STS0, bytes(status))

    # ---- reporting ----------------------------------------------------------

    def report(self):
        print("AXP2101 @0x%02x" % self.addr)
        print("  VBUS present : %s" % self.vbus_present())
        print("  battery      : %s" % ("present" if self.battery_present() else "none fitted"))
        print("  charge state : %s" % self.charge_state())
        print("  charge target: %s mV" % self.charge_target_mv())
        print("  VBAT %5d mV   VBUS %5d mV   VSYS %5d mV"
              % (self.battery_mv(), self.vbus_mv(), self.vsys_mv()))
        print("  fuel gauge   : %d %%" % self.battery_percent())
        print("  rails:")
        for name, (on, mv) in sorted(self.rails().items()):
            print("    %-6s %-3s %4d mV" % (name, "on" if on else "off", mv))
        print("  IRQ status   : %02X %02X %02X" % self.irq_status())
        ev = self.events()
        print("  latched      : %s" % (", ".join(ev) if ev else "(none)"))


def connect(scl=7, sda=8, freq=100000):
    import machine
    i2c = machine.I2C(0, scl=machine.Pin(scl), sda=machine.Pin(sda), freq=freq)
    return AXP2101(i2c)


if __name__ == "__main__":
    connect().report()

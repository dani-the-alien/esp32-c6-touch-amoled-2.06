# WiFi bring-up with a static address, for exploring this board untethered.
#
# Everything here is defensive on purpose: this runs from boot.py on a board that may be on
# battery with no USB attached, so a failure must never cost the REPL. Any exception is caught
# and reported, never raised.

import network
import time

try:
    # Not called "secrets": that name shadows CPython's stdlib module for any host tooling run
    # from this directory.
    import wifi_config as cfg
except ImportError:
    cfg = None


def connect(timeout_ms=8000, verbose=True):
    """Join the network with the static address from wifi_config.py. Returns the ifconfig tuple
    on success, None on failure. Never raises.

    The timeout is deliberately short. boot.py waits on this, so every second here is a second
    before the REPL is usable -- which matters most exactly when WiFi is failing and you need the
    REPL to find out why."""
    if cfg is None:
        if verbose:
            print("wifinet: no wifi_config.py on the board")
        return None
    try:
        wlan = network.WLAN(network.STA_IF)
        wlan.active(True)
        if not wlan.isconnected():
            wlan.ifconfig((cfg.IP, cfg.NETMASK, cfg.GATEWAY, cfg.DNS))
            wlan.connect(cfg.WIFI_SSID, cfg.WIFI_PASSWORD)
            t0 = time.ticks_ms()
            while not wlan.isconnected():
                if time.ticks_diff(time.ticks_ms(), t0) > timeout_ms:
                    if verbose:
                        print("wifinet: timeout joining %r (status %s)"
                              % (cfg.WIFI_SSID, wlan.status()))
                    # Leaving the radio up would keep retrying and drain the battery.
                    wlan.disconnect()
                    wlan.active(False)
                    return None
                time.sleep_ms(250)
        ifcfg = wlan.ifconfig()
        if verbose:
            print("wifinet: up on %s  rssi %s" % (ifcfg[0], wlan.status("rssi")))
        return ifcfg
    except Exception as e:  # noqa: BLE001 - must not take the REPL down with it
        if verbose:
            print("wifinet: failed: %r" % (e,))
        return None


def status():
    wlan = network.WLAN(network.STA_IF)
    if not wlan.active():
        return "inactive"
    if not wlan.isconnected():
        return "active, not connected (status %s)" % wlan.status()
    return "connected %s rssi %s" % (wlan.ifconfig()[0], wlan.status("rssi"))

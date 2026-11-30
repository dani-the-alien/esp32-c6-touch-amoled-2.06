# Runs before main.py on every boot. Brings up WiFi and WebREPL so the board can be reached
# without USB. Wrapped so that nothing here can prevent the REPL from coming up.

try:
    import wifinet

    if wifinet.connect():
        try:
            import webrepl

            webrepl.start()
        except Exception as e:  # noqa: BLE001
            print("boot: webrepl failed: %r" % (e,))
except Exception as e:  # noqa: BLE001
    print("boot: wifi stage failed: %r" % (e,))

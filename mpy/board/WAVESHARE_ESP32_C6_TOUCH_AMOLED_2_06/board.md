The following files are firmware for the Waveshare ESP32-C6-Touch-AMOLED-2.06, a watch-shaped
development board with a 410x502 AMOLED, capacitive touch, a 6-axis IMU, an RTC and a battery
management IC.

The board has 16 MB of flash, which this firmware partitions to give a filesystem of
approximately 14 MB.

The display is driven over QSPI, which `machine.SPI` does not support, so it is not usable from
standard MicroPython.

// Waveshare ESP32-C6-Touch-AMOLED-2.06: watch-shaped board with a 410x502 CO5300 QSPI AMOLED,
// FT3168 touch, QMI8658 IMU, PCF85063 RTC, AXP2101 PMU and an ES8311 audio codec.

#define MICROPY_HW_BOARD_NAME               "Waveshare ESP32-C6-Touch-AMOLED-2.06"
#define MICROPY_HW_MCU_NAME                 "ESP32-C6"

// Native USB-serial-JTAG is the only serial path on this board; there is no USB-UART bridge, so
// the UART REPL would only occupy pins.
#define MICROPY_HW_ENABLE_UART_REPL         (0)

# MicroPython user C module: amoled (Waveshare ESP32-C6-Touch-AMOLED-2.06 display).
#
# The ESP-IDF headers this module needs (esp_lcd, esp_lcd_sh8601) are not reachable from here:
# user module sources compile against the MicroPython main component's include path, so the
# dependencies are added there instead. See ../build.sh, which applies those edits.

add_library(usermod_amoled INTERFACE)

target_sources(usermod_amoled INTERFACE
    ${CMAKE_CURRENT_LIST_DIR}/amoled.c
)

target_include_directories(usermod_amoled INTERFACE
    ${CMAKE_CURRENT_LIST_DIR}
)

target_link_libraries(usermod INTERFACE usermod_amoled)

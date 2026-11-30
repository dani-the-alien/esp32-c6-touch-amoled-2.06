// MicroPython driver for the Waveshare ESP32-C6-Touch-AMOLED-2.06 display:
// a 410x502 CO5300 AMOLED on a 4-lane QSPI bus.
//
// Exists because MicroPython's machine.SPI is single-data-line only, so this panel is
// unreachable from pure Python. The quad-lane transfer lives in ESP-IDF's esp_lcd, which can only
// be called from firmware, hence a compiled-in module rather than an importable .mpy.
//
// There is deliberately no framebuffer here: one 410x502 RGB565 frame is 402 KB against 512 KB of
// SRAM with no PSRAM on this board. Callers draw into a band-sized framebuf and blit it.

#include <string.h>

#include "py/runtime.h"
#include "py/mphal.h"
#include "py/mperrno.h"
#include "py/obj.h"

#include "driver/spi_master.h"
#include "esp_lcd_panel_io.h"
#include "esp_lcd_panel_ops.h"
#include "esp_lcd_panel_vendor.h"
#include "esp_heap_caps.h"
#include "freertos/FreeRTOS.h"
#include "freertos/semphr.h"

#include "esp_lcd_sh8601.h"

#define AMOLED_WIDTH   (410)
#define AMOLED_HEIGHT  (502)

#define AMOLED_PIN_SCLK  (0)
#define AMOLED_PIN_D0    (1)
#define AMOLED_PIN_D1    (2)
#define AMOLED_PIN_D2    (3)
#define AMOLED_PIN_D3    (4)
#define AMOLED_PIN_CS    (5)
#define AMOLED_PIN_RESET (11)

#define AMOLED_SPI_HOST  (SPI2_HOST)

// The panel's visible columns start 22 (0x16) into its memory; rows start at 0. The vendor BSP
// applies the same gap, and the init table's CASET agrees (0x0016..0x01AF = 410 columns).
#define AMOLED_X_GAP (0x16)
#define AMOLED_Y_GAP (0)

#define AMOLED_MAX_BRIGHTNESS (0xff)

// The init sequence ends with the panel dark on purpose, so something must turn it up or a bare
// Display() looks like broken hardware. 128 is visible whether the panel latches one byte or two.
#define AMOLED_DEFAULT_BRIGHTNESS (128)

// esp_lcd gained a panel-level set_brightness only in IDF 5.5.4, which is past the version
// MicroPython is tested against, so brightness goes out as a raw WRDISBV (0x51). In QSPI mode the
// panel takes the command in the address phase, framed the way esp_lcd_sh8601 frames its own.
//
// WRDISBV is 8-bit on this panel: a single parameter byte, 0..255, which is what Waveshare's
// init sequence sends. An earlier version sent two bytes and advertised 0..1023; that silently
// latched only the low byte, so every multiple of 256 set the display to 0 and blacked it out.
// Confirmed on hardware: level 256 produced a completely dark panel.
#define AMOLED_OPCODE_WRITE_CMD (0x02ULL)
#define AMOLED_OPCODE_READ_CMD  (0x03ULL)
#define AMOLED_CMD_WRDISBV      (0x51)

// A queued colour transfer that never completes must not wedge the REPL forever. A full-screen
// blit at 40 MHz is ~20 ms, so this is three orders of magnitude of headroom.
#define AMOLED_DMA_TIMEOUT_MS   (2000)

static inline int amoled_qspi_cmd(int cmd) {
    return (int)((AMOLED_OPCODE_WRITE_CMD << 24) | ((cmd & 0xff) << 8));
}

static inline int amoled_qspi_read_cmd(int cmd) {
    return (int)((AMOLED_OPCODE_READ_CMD << 24) | ((cmd & 0xff) << 8));
}

// CO5300 power-on sequence, taken from Waveshare's BSP for this exact board
// (waveshare/esp32_c6_touch_amoled_2_06 v2.0.1, Apache-2.0). Fields are
// {cmd, data, data_len, delay_ms}.
static const sh8601_lcd_init_cmd_t amoled_init_cmds[] = {
    {0x11, (uint8_t[]){0x00}, 0, 120},                    // sleep out
    {0xC4, (uint8_t[]){0x80}, 1, 0},                      // QSPI interface mode
    {0x44, (uint8_t[]){0x01, 0xD1}, 2, 0},                // tear-effect scanline
    {0x35, (uint8_t[]){0x00}, 1, 0},                      // tear effect on
    {0x53, (uint8_t[]){0x20}, 1, 10},                     // brightness control on
    {0x63, (uint8_t[]){0xFF}, 1, 10},                     // HBM brightness
    {0x51, (uint8_t[]){0x00}, 1, 10},                     // start dark, so a half-drawn screen
    {0x2A, (uint8_t[]){0x00, 0x16, 0x01, 0xAF}, 4, 0},    //   isn't shown during bring-up
    {0x2B, (uint8_t[]){0x00, 0x00, 0x01, 0xF5}, 4, 0},
    {0x29, (uint8_t[]){0x00}, 0, 10},                     // display on
};

typedef struct _amoled_display_obj_t {
    mp_obj_base_t base;
    esp_lcd_panel_io_handle_t io;
    esp_lcd_panel_handle_t panel;
    SemaphoreHandle_t trans_done;
    size_t max_transfer;
    mp_int_t max_rows;
    mp_int_t pclk;
    bool bus_claimed;
    bool active;
} amoled_display_obj_t;

static amoled_display_obj_t *amoled_singleton = NULL;

// esp_lcd queues colour transfers and returns before the DMA finishes. Without waiting, a
// MicroPython buffer could be mutated or collected mid-transfer, so every blit waits for this.
static bool amoled_trans_done_cb(esp_lcd_panel_io_handle_t io, esp_lcd_panel_io_event_data_t *data, void *user_ctx) {
    amoled_display_obj_t *self = (amoled_display_obj_t *)user_ctx;
    BaseType_t higher_prio_woken = pdFALSE;
    xSemaphoreGiveFromISR(self->trans_done, &higher_prio_woken);
    return higher_prio_woken == pdTRUE;
}

static void amoled_check_active(amoled_display_obj_t *self) {
    if (!self->active) {
        mp_raise_ValueError(MP_ERROR_TEXT("display is deinitialised"));
    }
}

static void amoled_check_esp_err(esp_err_t err, const char *what) {
    if (err != ESP_OK) {
        mp_raise_msg_varg(&mp_type_OSError, MP_ERROR_TEXT("%s failed (esp_err %d)"), what, (int)err);
    }
}

// The panel only accepts windows that start on an even coordinate and end on an odd one, so a
// blit region must be even-aligned in both axes. Rounding silently would mean shifting the
// caller's pixels, so this refuses instead.
static void amoled_check_region(mp_int_t x, mp_int_t y, mp_int_t w, mp_int_t h) {
    if (w <= 0 || h <= 0) {
        mp_raise_ValueError(MP_ERROR_TEXT("width and height must be positive"));
    }
    if (x < 0 || y < 0) {
        mp_raise_ValueError(MP_ERROR_TEXT("x and y must not be negative"));
    }
    if ((x | y | w | h) & 1) {
        mp_raise_ValueError(MP_ERROR_TEXT("x, y, w and h must all be even (panel window alignment)"));
    }
    // Written as a subtraction rather than x + w so a huge w cannot overflow the comparison.
    if (w > AMOLED_WIDTH || h > AMOLED_HEIGHT
        || x > AMOLED_WIDTH - w || y > AMOLED_HEIGHT - h) {
        mp_raise_ValueError(MP_ERROR_TEXT("region outside 410x502 panel"));
    }
}

static void amoled_draw(amoled_display_obj_t *self, mp_int_t x, mp_int_t y, mp_int_t w, mp_int_t h, const void *data) {
    amoled_check_esp_err(
        esp_lcd_panel_draw_bitmap(self->panel, x, y, x + w, y + h, data), "draw_bitmap");
    // esp_lcd_sh8601 issues exactly one colour transaction per draw_bitmap, so one take pairs
    // with one give. A future component version that split large transfers would break that.
    if (xSemaphoreTake(self->trans_done, pdMS_TO_TICKS(AMOLED_DMA_TIMEOUT_MS)) != pdTRUE) {
        // DMA may still be reading the caller's buffer, so this object is no longer trustworthy.
        self->active = false;
        mp_raise_OSError(MP_ETIMEDOUT);
    }
}

static void amoled_set_brightness(amoled_display_obj_t *self, mp_int_t level) {
    if (level < 0) {
        level = 0;
    } else if (level > AMOLED_MAX_BRIGHTNESS) {
        level = AMOLED_MAX_BRIGHTNESS;
    }
    const uint8_t params[] = { (uint8_t)level };
    amoled_check_esp_err(
        esp_lcd_panel_io_tx_param(self->io, amoled_qspi_cmd(AMOLED_CMD_WRDISBV), params, sizeof(params)),
        "set_brightness");
}

// Releases whatever has actually been claimed, in reverse order. Driven off the handles rather
// than off `active`, so it also works for a half-built object whose constructor threw.
static void amoled_release(amoled_display_obj_t *self) {
    if (self->panel != NULL) {
        esp_lcd_panel_del(self->panel);
        self->panel = NULL;
    }
    if (self->io != NULL) {
        esp_lcd_panel_io_del(self->io);
        self->io = NULL;
    }
    if (self->bus_claimed) {
        spi_bus_free(AMOLED_SPI_HOST);
        self->bus_claimed = false;
    }
    if (self->trans_done != NULL) {
        vSemaphoreDelete(self->trans_done);
        self->trans_done = NULL;
    }
    if (amoled_singleton == self) {
        amoled_singleton = NULL;
    }
}

static mp_obj_t amoled_display_make_new(const mp_obj_type_t *type, size_t n_args, size_t n_kw, const mp_obj_t *all_args) {
    enum { ARG_pclk, ARG_max_rows, ARG_brightness };
    static const mp_arg_t allowed_args[] = {
        { MP_QSTR_pclk, MP_ARG_KW_ONLY | MP_ARG_INT, {.u_int = 40000000} },
        { MP_QSTR_max_rows, MP_ARG_KW_ONLY | MP_ARG_INT, {.u_int = 64} },
        { MP_QSTR_brightness, MP_ARG_KW_ONLY | MP_ARG_INT, {.u_int = AMOLED_DEFAULT_BRIGHTNESS} },
    };
    mp_arg_val_t args[MP_ARRAY_SIZE(allowed_args)];
    mp_arg_parse_all_kw_array(n_args, n_kw, all_args, MP_ARRAY_SIZE(allowed_args), allowed_args, args);

    if (amoled_singleton != NULL && amoled_singleton->active) {
        // The SPI host and its DMA channel can only be claimed once, so a second Display()
        // hands back the live one. Silently ignoring different settings would be a trap.
        if (args[ARG_max_rows].u_int != amoled_singleton->max_rows
            || args[ARG_pclk].u_int != amoled_singleton->pclk) {
            mp_raise_ValueError(MP_ERROR_TEXT("display already open with different settings; deinit() first"));
        }
        if (args[ARG_brightness].u_int < 0 || args[ARG_brightness].u_int > AMOLED_MAX_BRIGHTNESS) {
            mp_raise_ValueError(MP_ERROR_TEXT("brightness must be 0..255"));
        }
        amoled_set_brightness(amoled_singleton, args[ARG_brightness].u_int);
        return MP_OBJ_FROM_PTR(amoled_singleton);
    }

    if (args[ARG_brightness].u_int < 0 || args[ARG_brightness].u_int > AMOLED_MAX_BRIGHTNESS) {
        mp_raise_ValueError(MP_ERROR_TEXT("brightness must be 0..255"));
    }
    mp_int_t max_rows = args[ARG_max_rows].u_int;
    if (max_rows < 2 || max_rows > AMOLED_HEIGHT) {
        mp_raise_ValueError(MP_ERROR_TEXT("max_rows must be 2..502"));
    }

    amoled_display_obj_t *self = mp_obj_malloc_with_finaliser(amoled_display_obj_t, type);
    self->io = NULL;
    self->panel = NULL;
    self->active = false;
    self->bus_claimed = false;
    self->max_rows = max_rows;
    self->pclk = args[ARG_pclk].u_int;
    self->max_transfer = (size_t)AMOLED_WIDTH * max_rows * 2;

    self->trans_done = xSemaphoreCreateBinary();
    if (self->trans_done == NULL) {
        mp_raise_OSError(MP_ENOMEM);
    }

    // Everything from here can fail. Without this guard a failure would leave SPI2 initialised
    // with `active` still false, so the finaliser would skip cleanup and every later Display()
    // would fail with ESP_ERR_INVALID_STATE until a hard reset.
    nlr_buf_t nlr;
    if (nlr_push(&nlr) != 0) {
        amoled_release(self);
        nlr_jump(nlr.ret_val);
    }

    spi_bus_config_t buscfg = SH8601_PANEL_BUS_QSPI_CONFIG(
        AMOLED_PIN_SCLK, AMOLED_PIN_D0, AMOLED_PIN_D1, AMOLED_PIN_D2, AMOLED_PIN_D3,
        self->max_transfer);
    amoled_check_esp_err(spi_bus_initialize(AMOLED_SPI_HOST, &buscfg, SPI_DMA_CH_AUTO), "spi_bus_initialize");
    self->bus_claimed = true;

    esp_lcd_panel_io_spi_config_t io_config = SH8601_PANEL_IO_QSPI_CONFIG(
        AMOLED_PIN_CS, amoled_trans_done_cb, self);
    io_config.pclk_hz = args[ARG_pclk].u_int;
    amoled_check_esp_err(
        esp_lcd_new_panel_io_spi((esp_lcd_spi_bus_handle_t)AMOLED_SPI_HOST, &io_config, &self->io),
        "new_panel_io_spi");

    sh8601_vendor_config_t vendor_config = {
        .init_cmds = amoled_init_cmds,
        .init_cmds_size = MP_ARRAY_SIZE(amoled_init_cmds),
        .flags = { .use_qspi_interface = 1 },
    };
    esp_lcd_panel_dev_config_t panel_config = {
        .reset_gpio_num = AMOLED_PIN_RESET,
        .rgb_ele_order = LCD_RGB_ELEMENT_ORDER_RGB,
        .bits_per_pixel = 16,
        .vendor_config = &vendor_config,
    };
    amoled_check_esp_err(esp_lcd_new_panel_sh8601(self->io, &panel_config, &self->panel), "new_panel_sh8601");
    amoled_check_esp_err(esp_lcd_panel_reset(self->panel), "panel_reset");
    amoled_check_esp_err(esp_lcd_panel_init(self->panel), "panel_init");
    amoled_check_esp_err(esp_lcd_panel_set_gap(self->panel, AMOLED_X_GAP, AMOLED_Y_GAP), "panel_set_gap");
    amoled_check_esp_err(esp_lcd_panel_disp_on_off(self->panel, true), "panel_disp_on");

    self->active = true;
    amoled_singleton = self;
    amoled_set_brightness(self, args[ARG_brightness].u_int);

    nlr_pop();
    return MP_OBJ_FROM_PTR(self);
}

static mp_obj_t amoled_display_blit(size_t n_args, const mp_obj_t *args) {
    amoled_display_obj_t *self = MP_OBJ_TO_PTR(args[0]);
    amoled_check_active(self);

    mp_buffer_info_t bufinfo;
    mp_get_buffer_raise(args[1], &bufinfo, MP_BUFFER_READ);
    mp_int_t x = mp_obj_get_int(args[2]);
    mp_int_t y = mp_obj_get_int(args[3]);
    mp_int_t w = mp_obj_get_int(args[4]);
    mp_int_t h = mp_obj_get_int(args[5]);
    amoled_check_region(x, y, w, h);

    // A minimum, not an exact match: a larger buffer is accepted and the surplus ignored, so a
    // band buffer can be reused for a shorter final row group.
    size_t need = (size_t)w * h * 2;
    if (bufinfo.len < need) {
        mp_raise_msg_varg(&mp_type_ValueError,
            MP_ERROR_TEXT("buffer is %u bytes, need %u for %ux%u"),
            (unsigned)bufinfo.len, (unsigned)need, (unsigned)w, (unsigned)h);
    }
    if (need > self->max_transfer) {
        mp_raise_msg_varg(&mp_type_ValueError,
            MP_ERROR_TEXT("%u bytes exceeds max_rows limit of %u; raise max_rows"),
            (unsigned)need, (unsigned)self->max_transfer);
    }

    amoled_draw(self, x, y, w, h, bufinfo.buf);
    return mp_const_none;
}
static MP_DEFINE_CONST_FUN_OBJ_VAR_BETWEEN(amoled_display_blit_obj, 6, 6, amoled_display_blit);

// Solid fills would need a 402 KB source buffer to do in one shot, so they stream a reusable
// band of rows instead. The band is DMA-capable and freed before returning.
static void amoled_fill_region(amoled_display_obj_t *self, mp_int_t x, mp_int_t y, mp_int_t w, mp_int_t h, uint16_t colour) {
    mp_int_t band_rows = (mp_int_t)(self->max_transfer / ((size_t)w * 2));
    if (band_rows < 2) {
        mp_raise_ValueError(MP_ERROR_TEXT("region too wide for max_rows"));
    }
    if (band_rows > h) {
        band_rows = h;
    }
    band_rows &= ~1;  // keep every window even-aligned
    if (band_rows < 2) {
        band_rows = 2;
    }

    size_t band_bytes = (size_t)w * band_rows * 2;
    uint16_t *band = heap_caps_malloc(band_bytes, MALLOC_CAP_DMA | MALLOC_CAP_8BIT);
    if (band == NULL) {
        mp_raise_OSError(MP_ENOMEM);
    }
    for (size_t i = 0; i < band_bytes / 2; i++) {
        band[i] = colour;
    }

    nlr_buf_t nlr;
    if (nlr_push(&nlr) == 0) {
        for (mp_int_t row = 0; row < h; row += band_rows) {
            mp_int_t rows = h - row < band_rows ? h - row : band_rows;
            amoled_draw(self, x, y + row, w, rows, band);
        }
        nlr_pop();
        heap_caps_free(band);
    } else {
        heap_caps_free(band);
        nlr_jump(nlr.ret_val);
    }
}

static mp_obj_t amoled_display_fill(mp_obj_t self_in, mp_obj_t colour_in) {
    amoled_display_obj_t *self = MP_OBJ_TO_PTR(self_in);
    amoled_check_active(self);
    amoled_fill_region(self, 0, 0, AMOLED_WIDTH, AMOLED_HEIGHT, (uint16_t)mp_obj_get_int(colour_in));
    return mp_const_none;
}
static MP_DEFINE_CONST_FUN_OBJ_2(amoled_display_fill_obj, amoled_display_fill);

static mp_obj_t amoled_display_fill_rect(size_t n_args, const mp_obj_t *args) {
    amoled_display_obj_t *self = MP_OBJ_TO_PTR(args[0]);
    amoled_check_active(self);
    mp_int_t x = mp_obj_get_int(args[1]);
    mp_int_t y = mp_obj_get_int(args[2]);
    mp_int_t w = mp_obj_get_int(args[3]);
    mp_int_t h = mp_obj_get_int(args[4]);
    amoled_check_region(x, y, w, h);
    amoled_fill_region(self, x, y, w, h, (uint16_t)mp_obj_get_int(args[5]));
    return mp_const_none;
}
static MP_DEFINE_CONST_FUN_OBJ_VAR_BETWEEN(amoled_display_fill_rect_obj, 6, 6, amoled_display_fill_rect);

static mp_obj_t amoled_display_brightness(size_t n_args, const mp_obj_t *args) {
    amoled_display_obj_t *self = MP_OBJ_TO_PTR(args[0]);
    amoled_check_active(self);
    mp_int_t level = mp_obj_get_int(args[1]);
    if (level < 0 || level > AMOLED_MAX_BRIGHTNESS) {
        mp_raise_ValueError(MP_ERROR_TEXT("brightness must be 0..255"));
    }
    amoled_set_brightness(self, level);
    return mp_const_none;
}
static MP_DEFINE_CONST_FUN_OBJ_VAR_BETWEEN(amoled_display_brightness_obj, 2, 2, amoled_display_brightness);

static mp_obj_t amoled_display_on_off(size_t n_args, const mp_obj_t *args) {
    amoled_display_obj_t *self = MP_OBJ_TO_PTR(args[0]);
    amoled_check_active(self);
    bool on = n_args > 1 ? mp_obj_is_true(args[1]) : true;
    amoled_check_esp_err(esp_lcd_panel_disp_on_off(self->panel, on), "disp_on_off");
    return mp_const_none;
}
static MP_DEFINE_CONST_FUN_OBJ_VAR_BETWEEN(amoled_display_on_off_obj, 1, 2, amoled_display_on_off);

static mp_obj_t amoled_display_deinit(mp_obj_t self_in) {
    amoled_display_obj_t *self = MP_OBJ_TO_PTR(self_in);
    self->active = false;
    amoled_release(self);
    return mp_const_none;
}
static MP_DEFINE_CONST_FUN_OBJ_1(amoled_display_deinit_obj, amoled_display_deinit);

static const mp_rom_map_elem_t amoled_display_locals_dict_table[] = {
    { MP_ROM_QSTR(MP_QSTR_blit), MP_ROM_PTR(&amoled_display_blit_obj) },
    { MP_ROM_QSTR(MP_QSTR_fill), MP_ROM_PTR(&amoled_display_fill_obj) },
    { MP_ROM_QSTR(MP_QSTR_fill_rect), MP_ROM_PTR(&amoled_display_fill_rect_obj) },
    { MP_ROM_QSTR(MP_QSTR_brightness), MP_ROM_PTR(&amoled_display_brightness_obj) },
    { MP_ROM_QSTR(MP_QSTR_display), MP_ROM_PTR(&amoled_display_on_off_obj) },
    { MP_ROM_QSTR(MP_QSTR_deinit), MP_ROM_PTR(&amoled_display_deinit_obj) },
    { MP_ROM_QSTR(MP_QSTR___del__), MP_ROM_PTR(&amoled_display_deinit_obj) },
    { MP_ROM_QSTR(MP_QSTR_WIDTH), MP_ROM_INT(AMOLED_WIDTH) },
    { MP_ROM_QSTR(MP_QSTR_HEIGHT), MP_ROM_INT(AMOLED_HEIGHT) },
};
static MP_DEFINE_CONST_DICT(amoled_display_locals_dict, amoled_display_locals_dict_table);

MP_DEFINE_CONST_OBJ_TYPE(
    amoled_display_type,
    MP_QSTR_Display,
    MP_TYPE_FLAG_NONE,
    make_new, amoled_display_make_new,
    locals_dict, &amoled_display_locals_dict
    );

// framebuf stores RGB565 in the chip's little-endian order; the panel wants the high byte first.
// Pre-swapping here keeps blit() a straight DMA of the caller's buffer, instead of byte-swapping
// 400 KB per frame on a single 160 MHz core.
static mp_obj_t amoled_color565(size_t n_args, const mp_obj_t *args) {
    mp_int_t r = mp_obj_get_int(args[0]) & 0xff;
    mp_int_t g = mp_obj_get_int(args[1]) & 0xff;
    mp_int_t b = mp_obj_get_int(args[2]) & 0xff;
    uint16_t c = ((r & 0xf8) << 8) | ((g & 0xfc) << 3) | (b >> 3);
    return MP_OBJ_NEW_SMALL_INT((uint16_t)((c >> 8) | (c << 8)));
}
static MP_DEFINE_CONST_FUN_OBJ_VAR_BETWEEN(amoled_color565_obj, 3, 3, amoled_color565);

static const mp_rom_map_elem_t amoled_module_globals_table[] = {
    { MP_ROM_QSTR(MP_QSTR___name__), MP_ROM_QSTR(MP_QSTR_amoled) },
    { MP_ROM_QSTR(MP_QSTR_Display), MP_ROM_PTR(&amoled_display_type) },
    { MP_ROM_QSTR(MP_QSTR_color565), MP_ROM_PTR(&amoled_color565_obj) },
    { MP_ROM_QSTR(MP_QSTR_WIDTH), MP_ROM_INT(AMOLED_WIDTH) },
    { MP_ROM_QSTR(MP_QSTR_HEIGHT), MP_ROM_INT(AMOLED_HEIGHT) },
};
static MP_DEFINE_CONST_DICT(amoled_module_globals, amoled_module_globals_table);

const mp_obj_module_t amoled_user_cmodule = {
    .base = { &mp_type_module },
    .globals = (mp_obj_dict_t *)&amoled_module_globals,
};

MP_REGISTER_MODULE(MP_QSTR_amoled, amoled_user_cmodule);

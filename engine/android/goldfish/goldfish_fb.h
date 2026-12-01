#ifndef WEARCORE_GOLDFISH_FB_H
#define WEARCORE_GOLDFISH_FB_H

#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>

enum {
    GF_FB_REG_GET_WIDTH = 0x00,
    GF_FB_REG_GET_HEIGHT = 0x04,
    GF_FB_REG_INT_STATUS = 0x08,
    GF_FB_REG_INT_ENABLE = 0x0c,
    GF_FB_REG_SET_BASE = 0x10,
    GF_FB_REG_SET_ROTATION = 0x14,
    GF_FB_REG_SET_BLANK = 0x18,
    GF_FB_REG_GET_PHYS_WIDTH = 0x1c,
    GF_FB_REG_GET_PHYS_HEIGHT = 0x20,
    GF_FB_REG_GET_FORMAT = 0x24
};

enum {
    GF_FB_INT_VSYNC = 1u << 0,
    GF_FB_INT_BASE_FLUSHED = 1u << 1,
    GF_FB_FORMAT_RGB565 = 0x04
};

typedef struct gf_fb {
    uint32_t width;
    uint32_t height;
    uint32_t physical_width_mm;
    uint32_t physical_height_mm;
    uint32_t rotation;
    uint32_t interrupt_status;
    uint32_t interrupt_enable;
    uint32_t framebuffer_base;
    bool blank;
} gf_fb;

void gf_fb_init(gf_fb *fb, uint32_t width, uint32_t height,
                uint32_t physical_width_mm, uint32_t physical_height_mm);
uint32_t gf_fb_read(gf_fb *fb, uint32_t offset);
void gf_fb_write(gf_fb *fb, uint32_t offset, uint32_t value);
void gf_fb_raise_vsync(gf_fb *fb);
void gf_fb_notify_base_flushed(gf_fb *fb);
bool gf_fb_irq_level(const gf_fb *fb);
size_t gf_fb_framebuffer_bytes(const gf_fb *fb);

#endif

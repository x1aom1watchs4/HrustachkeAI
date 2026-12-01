#include "goldfish_fb.h"

#include <string.h>

void gf_fb_init(gf_fb *fb, uint32_t width, uint32_t height,
                uint32_t physical_width_mm, uint32_t physical_height_mm)
{
    if (fb == NULL) {
        return;
    }
    memset(fb, 0, sizeof(*fb));
    fb->width = width;
    fb->height = height;
    fb->physical_width_mm = physical_width_mm;
    fb->physical_height_mm = physical_height_mm;
}

uint32_t gf_fb_read(gf_fb *fb, uint32_t offset)
{
    uint32_t value;

    if (fb == NULL) {
        return 0u;
    }

    switch (offset) {
    case GF_FB_REG_GET_WIDTH:
        return fb->width;
    case GF_FB_REG_GET_HEIGHT:
        return fb->height;
    case GF_FB_REG_INT_STATUS:
        value = fb->interrupt_status;
        fb->interrupt_status = 0u;
        return value;
    case GF_FB_REG_INT_ENABLE:
        return fb->interrupt_enable;
    case GF_FB_REG_SET_BASE:
        return fb->framebuffer_base;
    case GF_FB_REG_SET_ROTATION:
        return fb->rotation;
    case GF_FB_REG_SET_BLANK:
        return fb->blank ? 1u : 0u;
    case GF_FB_REG_GET_PHYS_WIDTH:
        return fb->physical_width_mm;
    case GF_FB_REG_GET_PHYS_HEIGHT:
        return fb->physical_height_mm;
    case GF_FB_REG_GET_FORMAT:
        return GF_FB_FORMAT_RGB565;
    default:
        return 0u;
    }
}

void gf_fb_write(gf_fb *fb, uint32_t offset, uint32_t value)
{
    if (fb == NULL) {
        return;
    }

    switch (offset) {
    case GF_FB_REG_INT_ENABLE:
        fb->interrupt_enable = value & (GF_FB_INT_VSYNC | GF_FB_INT_BASE_FLUSHED);
        break;
    case GF_FB_REG_SET_BASE:
        fb->framebuffer_base = value;
        break;
    case GF_FB_REG_SET_ROTATION:
        fb->rotation = value;
        break;
    case GF_FB_REG_SET_BLANK:
        fb->blank = value != 0u;
        break;
    default:
        break;
    }
}

void gf_fb_raise_vsync(gf_fb *fb)
{
    if (fb != NULL) {
        fb->interrupt_status |= GF_FB_INT_VSYNC;
    }
}

void gf_fb_notify_base_flushed(gf_fb *fb)
{
    if (fb != NULL) {
        fb->interrupt_status |= GF_FB_INT_BASE_FLUSHED;
    }
}

bool gf_fb_irq_level(const gf_fb *fb)
{
    return fb != NULL && (fb->interrupt_status & fb->interrupt_enable) != 0u;
}

size_t gf_fb_framebuffer_bytes(const gf_fb *fb)
{
    if (fb == NULL || fb->width == 0u || fb->height == 0u) {
        return 0u;
    }
    if ((size_t)fb->width > SIZE_MAX / (size_t)fb->height / 2u) {
        return 0u;
    }
    return (size_t)fb->width * (size_t)fb->height * 2u;
}

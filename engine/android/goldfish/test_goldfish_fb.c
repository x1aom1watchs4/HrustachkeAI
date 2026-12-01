#include "goldfish_fb.h"

#include <assert.h>
#include <stdint.h>
#include <stdio.h>

int main(void)
{
    gf_fb fb;

    gf_fb_init(&fb, 320u, 320u, 28u, 28u);
    assert(gf_fb_read(&fb, GF_FB_REG_GET_WIDTH) == 320u);
    assert(gf_fb_read(&fb, GF_FB_REG_GET_HEIGHT) == 320u);
    assert(gf_fb_read(&fb, GF_FB_REG_GET_PHYS_WIDTH) == 28u);
    assert(gf_fb_read(&fb, GF_FB_REG_GET_PHYS_HEIGHT) == 28u);
    assert(gf_fb_read(&fb, GF_FB_REG_GET_FORMAT) == GF_FB_FORMAT_RGB565);
    assert(gf_fb_framebuffer_bytes(&fb) == 204800u);

    gf_fb_write(&fb, GF_FB_REG_SET_BASE, 0x12345000u);
    assert(gf_fb_read(&fb, GF_FB_REG_SET_BASE) == 0x12345000u);
    gf_fb_write(&fb, GF_FB_REG_SET_ROTATION, 1u);
    assert(gf_fb_read(&fb, GF_FB_REG_SET_ROTATION) == 1u);
    gf_fb_write(&fb, GF_FB_REG_SET_BLANK, 1u);
    assert(gf_fb_read(&fb, GF_FB_REG_SET_BLANK) == 1u);

    gf_fb_write(&fb, GF_FB_REG_INT_ENABLE, GF_FB_INT_VSYNC);
    gf_fb_raise_vsync(&fb);
    assert(gf_fb_irq_level(&fb));
    assert(gf_fb_read(&fb, GF_FB_REG_INT_STATUS) == GF_FB_INT_VSYNC);
    assert(!gf_fb_irq_level(&fb));

    gf_fb_write(&fb, GF_FB_REG_INT_ENABLE,
                GF_FB_INT_VSYNC | GF_FB_INT_BASE_FLUSHED);
    gf_fb_notify_base_flushed(&fb);
    assert(gf_fb_irq_level(&fb));
    assert(gf_fb_read(&fb, GF_FB_REG_INT_STATUS) == GF_FB_INT_BASE_FLUSHED);
    assert(!gf_fb_irq_level(&fb));

    gf_fb_init(&fb, UINT32_MAX, UINT32_MAX, 0u, 0u);
    assert(gf_fb_framebuffer_bytes(&fb) == 0u);
    gf_fb_init(&fb, 0u, 320u, 0u, 0u);
    assert(gf_fb_framebuffer_bytes(&fb) == 0u);

    puts("PASS: Goldfish framebuffer MMIO tests");
    return 0;
}

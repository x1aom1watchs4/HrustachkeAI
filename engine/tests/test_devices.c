#include "wearcore_device.h"

#include <assert.h>
#include <stddef.h>
#include <stdint.h>
#include <stdio.h>

int main(void)
{
    wc_device device;
    wc_event event;
    size_t pixels = 0u;
    uint16_t *framebuffer;
    size_t i;

    wc_device_init(&device);

    framebuffer = wc_device_framebuffer(&device, &pixels);
    assert(framebuffer != NULL);
    assert(pixels == 320u * 320u);
    framebuffer[0] = 0xF800u;
    assert(device.framebuffer[0] == 0xF800u);

    assert(wc_device_touch(&device, WC_EVENT_TOUCH_DOWN, 12, 24));
    assert(wc_device_touch(&device, WC_EVENT_TOUCH_MOVE, 15, 27));
    assert(wc_device_touch(&device, WC_EVENT_TOUCH_UP, 15, 27));
    assert(!wc_device_touch(&device, WC_EVENT_TOUCH_MOVE, 15, 27));
    assert(!wc_device_touch(&device, WC_EVENT_TOUCH_DOWN, 320, 10));

    assert(wc_device_button(&device, WC_BUTTON_POWER, true));
    assert(!wc_device_button(&device, WC_BUTTON_POWER, true));
    assert(wc_device_button(&device, WC_BUTTON_POWER, false));
    assert(wc_device_rotate_crown(&device, -3));
    assert(!wc_device_rotate_crown(&device, 0));

    assert(wc_device_poll_event(&device, &event));
    assert(event.type == WC_EVENT_TOUCH_DOWN && event.x == 12 && event.y == 24);
    assert(wc_device_poll_event(&device, &event));
    assert(event.type == WC_EVENT_TOUCH_MOVE && event.x == 15 && event.y == 27);
    assert(wc_device_poll_event(&device, &event));
    assert(event.type == WC_EVENT_TOUCH_UP);
    assert(wc_device_poll_event(&device, &event));
    assert(event.type == WC_EVENT_BUTTON_DOWN && event.button == WC_BUTTON_POWER);
    assert(wc_device_poll_event(&device, &event));
    assert(event.type == WC_EVENT_BUTTON_UP && event.button == WC_BUTTON_POWER);
    assert(wc_device_poll_event(&device, &event));
    assert(event.type == WC_EVENT_CROWN_DELTA && event.value == -3);
    assert(!wc_device_poll_event(&device, &event));

    for (i = 0u; i < WC_EVENT_CAPACITY; i++) {
        assert(wc_device_rotate_crown(&device, 1));
    }
    assert(!wc_device_touch(&device, WC_EVENT_TOUCH_DOWN, 10, 10));
    assert(!device.touch_active);
    for (i = 0u; i < WC_EVENT_CAPACITY; i++) {
        assert(wc_device_poll_event(&device, &event));
    }
    assert(wc_device_touch(&device, WC_EVENT_TOUCH_DOWN, 10, 10));
    assert(device.touch_active);

    puts("PASS: WearCore virtual watch device tests");
    return 0;
}

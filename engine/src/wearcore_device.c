#include "wearcore_device.h"

#include <string.h>

static bool enqueue(wc_device *device, const wc_event *event)
{
    size_t tail;

    if (device == NULL || event == NULL || device->event_count == WC_EVENT_CAPACITY) {
        return false;
    }

    tail = (device->event_head + device->event_count) % WC_EVENT_CAPACITY;
    device->events[tail] = *event;
    device->event_count++;
    return true;
}

void wc_device_init(wc_device *device)
{
    if (device != NULL) {
        memset(device, 0, sizeof(*device));
    }
}

uint16_t *wc_device_framebuffer(wc_device *device, size_t *pixel_count)
{
    if (pixel_count != NULL) {
        *pixel_count = device != NULL
            ? (size_t)WC_DISPLAY_WIDTH * (size_t)WC_DISPLAY_HEIGHT
            : 0u;
    }
    return device != NULL ? device->framebuffer : NULL;
}

bool wc_device_touch(wc_device *device, wc_event_type phase, int32_t x, int32_t y)
{
    wc_event event = {0};

    if (device == NULL || x < 0 || y < 0 ||
        x >= (int32_t)WC_DISPLAY_WIDTH || y >= (int32_t)WC_DISPLAY_HEIGHT) {
        return false;
    }
    if (phase != WC_EVENT_TOUCH_DOWN &&
        phase != WC_EVENT_TOUCH_MOVE &&
        phase != WC_EVENT_TOUCH_UP) {
        return false;
    }

    if (phase == WC_EVENT_TOUCH_DOWN) {
        if (device->touch_active) {
            return false;
        }
    } else if (!device->touch_active) {
        return false;
    }

    event.type = phase;
    event.x = x;
    event.y = y;
    if (!enqueue(device, &event)) {
        return false;
    }

    if (phase == WC_EVENT_TOUCH_DOWN) {
        device->touch_active = true;
    } else if (phase == WC_EVENT_TOUCH_UP) {
        device->touch_active = false;
    }
    return true;
}

bool wc_device_button(wc_device *device, wc_button button, bool pressed)
{
    wc_event event = {0};
    uint32_t mask;

    if (device == NULL || button < WC_BUTTON_POWER || button > WC_BUTTON_VOLUME_DOWN) {
        return false;
    }

    mask = 1u << (uint32_t)button;
    if (((device->pressed_buttons & mask) != 0u) == pressed) {
        return false;
    }

    event.type = pressed ? WC_EVENT_BUTTON_DOWN : WC_EVENT_BUTTON_UP;
    event.button = button;
    if (!enqueue(device, &event)) {
        return false;
    }

    if (pressed) {
        device->pressed_buttons |= mask;
    } else {
        device->pressed_buttons &= ~mask;
    }
    return true;
}

bool wc_device_rotate_crown(wc_device *device, int32_t detents)
{
    wc_event event = {0};

    if (device == NULL || detents == 0) {
        return false;
    }
    event.type = WC_EVENT_CROWN_DELTA;
    event.value = detents;
    return enqueue(device, &event);
}

bool wc_device_poll_event(wc_device *device, wc_event *event)
{
    if (device == NULL || event == NULL || device->event_count == 0u) {
        return false;
    }

    *event = device->events[device->event_head];
    device->event_head = (device->event_head + 1u) % WC_EVENT_CAPACITY;
    device->event_count--;
    return true;
}

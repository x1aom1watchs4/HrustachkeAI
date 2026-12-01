#ifndef WEARCORE_DEVICE_H
#define WEARCORE_DEVICE_H

#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>

#ifdef __cplusplus
extern "C" {
#endif

#define WC_DISPLAY_WIDTH 320u
#define WC_DISPLAY_HEIGHT 320u
#define WC_EVENT_CAPACITY 64u

typedef enum wc_event_type {
    WC_EVENT_TOUCH_DOWN = 1,
    WC_EVENT_TOUCH_MOVE,
    WC_EVENT_TOUCH_UP,
    WC_EVENT_BUTTON_DOWN,
    WC_EVENT_BUTTON_UP,
    WC_EVENT_CROWN_DELTA
} wc_event_type;

typedef enum wc_button {
    WC_BUTTON_POWER = 1,
    WC_BUTTON_BACK,
    WC_BUTTON_VOLUME_UP,
    WC_BUTTON_VOLUME_DOWN
} wc_button;

typedef struct wc_event {
    wc_event_type type;
    int32_t x;
    int32_t y;
    int32_t value;
    wc_button button;
} wc_event;

typedef struct wc_device {
    uint16_t framebuffer[WC_DISPLAY_WIDTH * WC_DISPLAY_HEIGHT];
    wc_event events[WC_EVENT_CAPACITY];
    size_t event_head;
    size_t event_count;
    uint32_t pressed_buttons;
    bool touch_active;
} wc_device;

void wc_device_init(wc_device *device);
uint16_t *wc_device_framebuffer(wc_device *device, size_t *pixel_count);
bool wc_device_touch(wc_device *device, wc_event_type phase, int32_t x, int32_t y);
bool wc_device_button(wc_device *device, wc_button button, bool pressed);
bool wc_device_rotate_crown(wc_device *device, int32_t detents);
bool wc_device_poll_event(wc_device *device, wc_event *event);

#ifdef __cplusplus
}
#endif

#endif

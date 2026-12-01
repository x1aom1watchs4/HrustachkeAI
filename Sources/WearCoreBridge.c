#include "WearCoreBridge.h"
#include "wearcore_device.h"

#include <stdlib.h>

WCDeviceHandle wc_bridge_create(void)
{
    wc_device *device = (wc_device *)calloc(1u, sizeof(*device));
    if (device != NULL) {
        wc_device_init(device);
    }
    return (WCDeviceHandle)device;
}

void wc_bridge_destroy(WCDeviceHandle handle)
{
    free(handle);
}

bool wc_bridge_touch(WCDeviceHandle handle, int phase, int32_t x, int32_t y)
{
    return wc_device_touch((wc_device *)handle, (wc_event_type)phase, x, y);
}

bool wc_bridge_button(WCDeviceHandle handle, int button, bool pressed)
{
    return wc_device_button((wc_device *)handle, (wc_button)button, pressed);
}

bool wc_bridge_crown(WCDeviceHandle handle, int32_t detents)
{
    return wc_device_rotate_crown((wc_device *)handle, detents);
}

int wc_bridge_pending_events(WCDeviceHandle handle)
{
    wc_device *device = (wc_device *)handle;
    return device != NULL ? (int)device->event_count : 0;
}

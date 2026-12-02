#ifndef WEARCORE_BRIDGE_H
#define WEARCORE_BRIDGE_H

#include <stdbool.h>
#include <stdint.h>
#include "WearQemuProcess.h"

#ifdef __cplusplus
extern "C" {
#endif

typedef void *WCDeviceHandle;

WCDeviceHandle wc_bridge_create(void);
void wc_bridge_destroy(WCDeviceHandle handle);
bool wc_bridge_touch(WCDeviceHandle handle, int phase, int32_t x, int32_t y);
bool wc_bridge_button(WCDeviceHandle handle, int button, bool pressed);
bool wc_bridge_crown(WCDeviceHandle handle, int32_t detents);
int wc_bridge_pending_events(WCDeviceHandle handle);

#ifdef __cplusplus
}
#endif

#endif

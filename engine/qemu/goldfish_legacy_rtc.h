/* SPDX-License-Identifier: GPL-2.0-or-later */
#ifndef HW_TIMER_GOLDFISH_LEGACY_RTC_H
#define HW_TIMER_GOLDFISH_LEGACY_RTC_H

#include "hw/sysbus.h"

#define TYPE_GOLDFISH_LEGACY_RTC "goldfish_legacy_rtc"
OBJECT_DECLARE_SIMPLE_TYPE(GoldfishLegacyRTCState, GOLDFISH_LEGACY_RTC)

struct GoldfishLegacyRTCState {
    SysBusDevice parent_obj;
    MemoryRegion iomem;
    qemu_irq irq;
    uint64_t latched_time;
};

#endif

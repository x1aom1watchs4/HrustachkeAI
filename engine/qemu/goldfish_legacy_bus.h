/* SPDX-License-Identifier: GPL-2.0-or-later */
#ifndef HW_MISC_GOLDFISH_LEGACY_BUS_H
#define HW_MISC_GOLDFISH_LEGACY_BUS_H

#include "hw/sysbus.h"

#define TYPE_GOLDFISH_LEGACY_BUS "goldfish-legacy-bus"
OBJECT_DECLARE_SIMPLE_TYPE(GoldfishLegacyBusState, GOLDFISH_LEGACY_BUS)

#define GOLDFISH_LEGACY_BUS_MAX_DEVICES 32

typedef struct GoldfishLegacyBusEntry {
    char name[64];
    uint32_t id;
    uint32_t base;
    uint32_t size;
    uint32_t irq;
    uint32_t irq_count;
} GoldfishLegacyBusEntry;

struct GoldfishLegacyBusState {
    SysBusDevice parent_obj;
    MemoryRegion iomem;
    qemu_irq irq;
    GoldfishLegacyBusEntry devices[GOLDFISH_LEGACY_BUS_MAX_DEVICES];
    uint32_t device_count;
    uint32_t current;
    bool advance_pending;
    uint64_t name_address;
};

void goldfish_legacy_bus_add_device(DeviceState *bus, const char *name,
                                    uint32_t id, uint32_t base, uint32_t size,
                                    uint32_t irq, uint32_t irq_count);

#endif

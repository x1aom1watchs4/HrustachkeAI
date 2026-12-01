/* SPDX-License-Identifier: GPL-2.0-or-later */
#ifndef HW_MISC_GOLDFISH_LEGACY_PIPE_H
#define HW_MISC_GOLDFISH_LEGACY_PIPE_H

#include "hw/sysbus.h"
#include "hw/irq.h"

#define TYPE_GOLDFISH_LEGACY_PIPE "goldfish_legacy_pipe"
OBJECT_DECLARE_SIMPLE_TYPE(GoldfishLegacyPipeState, GOLDFISH_LEGACY_PIPE)

typedef struct GoldfishPipeChannel GoldfishPipeChannel;

struct GoldfishLegacyPipeState {
    SysBusDevice parent_obj;
    MemoryRegion iomem;
    qemu_irq irq;
    GoldfishPipeChannel *pipes;
    GoldfishPipeChannel *signaled_head;
    GoldfishPipeChannel *signaled_tail;
    uint32_t address;
    uint32_t size;
    uint32_t status;
    uint32_t channel;
    uint32_t wakes;
    uint32_t params_addr;
};

#endif

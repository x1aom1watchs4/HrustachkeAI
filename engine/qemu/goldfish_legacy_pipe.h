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
    uint64_t address;
    uint32_t size;
    uint32_t status;
    uint64_t channel;
    uint32_t wakes;
    uint64_t params_addr;
    uint64_t open_buffer_addr;
    uint64_t signalled_buffer_addr;
    uint32_t signalled_buffer_count;
    uint32_t driver_version;
    uint32_t device_version;
    bool driver_version_written;
};

#endif

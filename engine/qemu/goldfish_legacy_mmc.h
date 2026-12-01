/* SPDX-License-Identifier: GPL-2.0-or-later */
#ifndef HW_MISC_GOLDFISH_LEGACY_MMC_H
#define HW_MISC_GOLDFISH_LEGACY_MMC_H

#include "hw/sysbus.h"
#include "hw/irq.h"
#include "sysemu/block-backend.h"

#define TYPE_GOLDFISH_LEGACY_MMC "goldfish_legacy_mmc"
OBJECT_DECLARE_SIMPLE_TYPE(GoldfishLegacyMMCState, GOLDFISH_LEGACY_MMC)

struct GoldfishLegacyMMCState {
    SysBusDevice parent_obj;
    MemoryRegion iomem;
    qemu_irq irq;
    BlockBackend *drive;
    uint32_t buffer_address;
    uint32_t int_status;
    uint32_t int_enable;
    uint32_t arg;
    uint32_t response[4];
    uint32_t block_length;
    uint32_t block_count;
    uint32_t is_sdhc;
};

#endif

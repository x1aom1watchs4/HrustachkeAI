/* SPDX-License-Identifier: GPL-2.0-or-later */
#ifndef HW_MISC_GOLDFISH_LEGACY_NAND_H
#define HW_MISC_GOLDFISH_LEGACY_NAND_H

#include "hw/sysbus.h"
#include "hw/irq.h"
#include "sysemu/block-backend.h"

#define TYPE_GOLDFISH_LEGACY_NAND "goldfish_legacy_nand"
OBJECT_DECLARE_SIMPLE_TYPE(GoldfishLegacyNANDState, GOLDFISH_LEGACY_NAND)

#define GOLDFISH_NAND_MAX_BANKS 3

typedef struct GoldfishNANDBank {
    BlockBackend *blk;
    const char *name;
    uint32_t flags;
    uint32_t page_size;
    uint32_t oob_size;
    uint32_t erase_size;
    uint64_t raw_size;
} GoldfishNANDBank;

struct GoldfishLegacyNANDState {
    SysBusDevice parent_obj;
    MemoryRegion iomem;
    qemu_irq irq;
    BlockBackend *system;
    BlockBackend *userdata;
    BlockBackend *cache;
    uint32_t page_size;
    uint32_t oob_size;
    uint32_t erase_size;
    GoldfishNANDBank banks[GOLDFISH_NAND_MAX_BANKS];
    uint32_t bank_count;
    uint32_t selected_bank;
    uint32_t result;
    uint32_t transfer_size;
    uint64_t address;
    uint64_t data_address;
};

#endif

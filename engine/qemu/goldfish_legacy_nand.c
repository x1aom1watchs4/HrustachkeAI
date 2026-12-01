/* SPDX-License-Identifier: GPL-2.0-or-later
 *
 * Legacy Android Goldfish NAND/MTD interface.
 *
 * The backing files contain interleaved page data and OOB bytes. No command
 * parameter fast path is advertised; the guest uses the legacy MMIO ABI.
 */
#include "qemu/osdep.h"
#include "hw/sysbus.h"
#include "hw/qdev-properties-system.h"
#include "qapi/error.h"
#include "qemu/bitops.h"
#include "exec/address-spaces.h"
#include "migration/vmstate.h"
#include "qemu/log.h"
#include "sysemu/block-backend.h"
#include "block/block.h"
#include "hw/misc/goldfish_legacy_nand.h"

enum {
    REG_VERSION = 0x000,
    REG_NUM_DEV = 0x004,
    REG_DEV = 0x008,
    REG_DEV_FLAGS = 0x010,
    REG_DEV_NAME_LEN = 0x014,
    REG_DEV_PAGE_SIZE = 0x018,
    REG_DEV_EXTRA_SIZE = 0x01c,
    REG_DEV_ERASE_SIZE = 0x020,
    REG_DEV_SIZE_LOW = 0x028,
    REG_DEV_SIZE_HIGH = 0x02c,
    REG_RESULT = 0x040,
    REG_COMMAND = 0x044,
    REG_DATA = 0x048,
    REG_TRANSFER_SIZE = 0x04c,
    REG_ADDR_LOW = 0x050,
    REG_ADDR_HIGH = 0x054,
    REG_CMD_PARAMS_ADDR_LOW = 0x058,
    REG_CMD_PARAMS_ADDR_HIGH = 0x05c,
    REG_DATA_HIGH = 0x100,
};

enum {
    CMD_GET_DEV_NAME = 0,
    CMD_READ = 1,
    CMD_WRITE = 2,
    CMD_ERASE = 3,
    CMD_BLOCK_BAD_GET = 4,
    CMD_BLOCK_BAD_SET = 5,
};

enum {
    DEV_FLAG_READ_ONLY = 1,
    NAND_VERSION_CURRENT = 1,
    NAND_PAGE_SIZE_DEFAULT = 512,
    NAND_OOB_SIZE_DEFAULT = 0,
    NAND_ERASE_SIZE_DEFAULT = 32 * 1024,
    NAND_IO_CHUNK = 64 * 1024,
    NAND_BLOCK_IO_SIZE = 512,
};

static GoldfishNANDBank *goldfish_nand_bank(GoldfishLegacyNANDState *s)
{
    if (s->selected_bank >= s->bank_count) {
        return NULL;
    }
    return &s->banks[s->selected_bank];
}

static bool goldfish_nand_guest_copy(uint64_t guest_addr, void *buffer,
                                     size_t length, bool to_guest)
{
    MemTxResult result;

    if (length == 0) {
        return true;
    }
    if (to_guest) {
        result = address_space_write(&address_space_memory, guest_addr,
                                     MEMTXATTRS_UNSPECIFIED, buffer, length);
    } else {
        result = address_space_read(&address_space_memory, guest_addr,
                                    MEMTXATTRS_UNSPECIFIED, buffer, length);
    }
    return result == MEMTX_OK;
}

static uint32_t goldfish_nand_transfer(GoldfishLegacyNANDState *s,
                                       GoldfishNANDBank *bank,
                                       bool write_to_backend)
{
    uint8_t buffer[NAND_IO_CHUNK];
    uint64_t raw_page_size;
    uint64_t raw_offset;
    uint32_t remaining;
    uint32_t guest_done = 0;
    bool in_oob;

    if (!bank || !bank->blk || s->transfer_size == 0 ||
        s->transfer_size > 16 * 1024 * 1024) {
        return UINT32_MAX;
    }
    raw_page_size = (uint64_t)bank->page_size + bank->oob_size;
    if (!raw_page_size || s->address >= bank->raw_size ||
        s->transfer_size > bank->raw_size - s->address) {
        return UINT32_MAX;
    }
    if (s->data_address > UINT64_MAX - s->transfer_size) {
        return UINT32_MAX;
    }
    if (write_to_backend && (bank->flags & DEV_FLAG_READ_ONLY)) {
        return UINT32_MAX;
    }

    /*
     * The guest MTD driver passes a raw page+OOB start address but a logical
     * data length. Main-area transfers therefore skip OOB bytes at each page
     * boundary. OOB operations start inside the OOB slice and stay there.
     */
    in_oob = (s->address % raw_page_size) >= bank->page_size;
    if (in_oob) {
        uint64_t page_offset = s->address % raw_page_size;
        if (s->transfer_size > raw_page_size - page_offset ||
            s->address > bank->raw_size - s->transfer_size) {
            return UINT32_MAX;
        }
        remaining = s->transfer_size;
        raw_offset = s->address;
        while (remaining) {
            uint32_t chunk = MIN(remaining, (uint32_t)sizeof(buffer));
            if (write_to_backend) {
                if (!goldfish_nand_guest_copy(s->data_address + guest_done,
                                              buffer, chunk, false) ||
                    blk_pwrite(bank->blk, raw_offset, chunk, buffer, 0) < 0) {
                    return UINT32_MAX;
                }
            } else {
                if (blk_pread(bank->blk, raw_offset, chunk, buffer, 0) < 0 ||
                    !goldfish_nand_guest_copy(s->data_address + guest_done,
                                              buffer, chunk, true)) {
                    return UINT32_MAX;
                }
            }
            raw_offset += chunk;
            guest_done += chunk;
            remaining -= chunk;
        }
        return s->transfer_size;
    }

    if ((s->address % raw_page_size) + s->transfer_size >
        bank->raw_size - (s->address / raw_page_size) * bank->oob_size) {
        return UINT32_MAX;
    }
    remaining = s->transfer_size;
    raw_offset = s->address;
    while (remaining) {
        uint32_t page_offset = raw_offset % raw_page_size;
        uint32_t chunk = MIN(remaining, bank->page_size - page_offset);

        if (raw_offset > bank->raw_size || chunk > bank->raw_size - raw_offset) {
            return UINT32_MAX;
        }
        if (write_to_backend) {
            if (!goldfish_nand_guest_copy(s->data_address + guest_done,
                                          buffer, chunk, false) ||
                blk_pwrite(bank->blk, raw_offset, chunk, buffer, 0) < 0) {
                return UINT32_MAX;
            }
        } else {
            if (blk_pread(bank->blk, raw_offset, chunk, buffer, 0) < 0 ||
                !goldfish_nand_guest_copy(s->data_address + guest_done,
                                          buffer, chunk, true)) {
                return UINT32_MAX;
            }
        }
        raw_offset += chunk;
        guest_done += chunk;
        remaining -= chunk;
        if (page_offset + chunk == bank->page_size && remaining) {
            raw_offset += bank->oob_size;
        }
    }

    return s->transfer_size;
}

/*
 * Block backends enforce sector-aligned I/O. NAND OOB markers are single
 * bytes, so access them through a read/modify/write of their containing
 * 512-byte sector rather than issuing unsupported one-byte block requests.
 */
static bool goldfish_nand_read_marker(GoldfishNANDBank *bank,
                                      uint64_t marker_offset,
                                      uint8_t *marker)
{
    uint8_t sector[NAND_BLOCK_IO_SIZE];
    uint64_t sector_offset = marker_offset & ~(uint64_t)(NAND_BLOCK_IO_SIZE - 1);
    size_t in_sector = marker_offset - sector_offset;

    int ret;

    if (!bank || !bank->blk || in_sector >= sizeof(sector) ||
        sector_offset > bank->raw_size ||
        sizeof(sector) > bank->raw_size - sector_offset) {
        qemu_log("goldfish-nand: marker read bounds failure offset=0x%" PRIx64
                 " raw=0x%" PRIx64 "\\n", marker_offset,
                 bank ? bank->raw_size : 0);
        return false;
    }
    ret = blk_pread(bank->blk, sector_offset, sizeof(sector), sector, 0);
    if (ret < 0) {
        qemu_log("goldfish-nand: marker sector read failed offset=0x%" PRIx64
                 " ret=%d\\n", sector_offset, ret);
        return false;
    }
    *marker = sector[in_sector];
    return true;
}

static bool goldfish_nand_write_marker(GoldfishNANDBank *bank,
                                       uint64_t marker_offset,
                                       uint8_t marker)
{
    uint8_t sector[NAND_BLOCK_IO_SIZE];
    uint64_t sector_offset = marker_offset & ~(uint64_t)(NAND_BLOCK_IO_SIZE - 1);
    size_t in_sector = marker_offset - sector_offset;

    int ret;

    if (!bank || !bank->blk || in_sector >= sizeof(sector) ||
        sector_offset > bank->raw_size ||
        sizeof(sector) > bank->raw_size - sector_offset) {
        qemu_log("goldfish-nand: marker write bounds failure offset=0x%" PRIx64
                 " raw=0x%" PRIx64 "\\n", marker_offset,
                 bank ? bank->raw_size : 0);
        return false;
    }
    ret = blk_pread(bank->blk, sector_offset, sizeof(sector), sector, 0);
    if (ret < 0) {
        qemu_log("goldfish-nand: marker RMW read failed offset=0x%" PRIx64
                 " ret=%d\\n", sector_offset, ret);
        return false;
    }
    sector[in_sector] = marker;
    ret = blk_pwrite(bank->blk, sector_offset, sizeof(sector), sector, 0);
    if (ret < 0) {
        qemu_log("goldfish-nand: marker sector write failed offset=0x%" PRIx64
                 " ret=%d\\n", sector_offset, ret);
        return false;
    }
    return true;
}

static uint32_t goldfish_nand_erase(GoldfishNANDBank *bank,
                                    uint64_t offset, uint32_t length)
{
    uint8_t *buffer;
    uint64_t raw_erase_size;
    uint32_t block_done = 0;

    if (!bank || !bank->blk || (bank->flags & DEV_FLAG_READ_ONLY)) {
        return UINT32_MAX;
    }
    raw_erase_size = (uint64_t)(bank->page_size + bank->oob_size) *
                     (bank->erase_size / bank->page_size);
    if (!raw_erase_size || offset % raw_erase_size ||
        length == 0 || length % raw_erase_size ||
        offset > bank->raw_size || length > bank->raw_size - offset) {
        return UINT32_MAX;
    }

    buffer = g_malloc(NAND_IO_CHUNK);
    memset(buffer, 0xff, NAND_IO_CHUNK);
    while (block_done < length) {
        uint64_t block_offset = offset + block_done;
        uint8_t bad_marker = 0xff;
        uint32_t erased = 0;

        /*
         * NAND bad-block markers are stored in the first page's OOB. Keep
         * each marked block marked, even when a multi-block erase is issued.
         */
        if (bank->oob_size &&
            !goldfish_nand_read_marker(bank,
                                       block_offset + bank->page_size,
                                       &bad_marker)) {
            g_free(buffer);
            return UINT32_MAX;
        }
        while (erased < raw_erase_size) {
            uint32_t chunk = MIN((uint32_t)NAND_IO_CHUNK,
                                 (uint32_t)(raw_erase_size - erased));
            if (blk_pwrite(bank->blk, block_offset + erased,
                           chunk, buffer, 0) < 0) {
                g_free(buffer);
                return block_done + erased;
            }
            erased += chunk;
        }
        if (bank->oob_size && bad_marker != 0xff &&
            !goldfish_nand_write_marker(bank,
                                        block_offset + bank->page_size,
                                        bad_marker)) {
            g_free(buffer);
            return UINT32_MAX;
        }
        block_done += raw_erase_size;
    }
    g_free(buffer);
    return block_done;
}

static uint32_t goldfish_nand_bad_block(GoldfishNANDBank *bank,
                                        uint64_t offset, bool mark_bad)
{
    uint8_t marker;
    uint64_t raw_erase_size;
    uint64_t marker_offset;

    if (!bank || !bank->blk) {
        return UINT32_MAX;
    }
    /* The classic ext4 profile has no OOB or bad-block marker support. */
    if (bank->oob_size == 0) {
        return 0;
    }
    raw_erase_size = (uint64_t)(bank->page_size + bank->oob_size) *
                     (bank->erase_size / bank->page_size);
    if (!raw_erase_size || offset % raw_erase_size ||
        offset > bank->raw_size ||
        bank->page_size + 1 > bank->raw_size - offset) {
        return UINT32_MAX;
    }
    marker_offset = offset + bank->page_size;
    if (!goldfish_nand_read_marker(bank, marker_offset, &marker)) {
        return UINT32_MAX;
    }
    if (mark_bad) {
        if (bank->flags & DEV_FLAG_READ_ONLY) {
            qemu_log("goldfish-nand: BLOCK_BAD_SET rejected read-only bank %s\\n",
                     bank->name);
            return UINT32_MAX;
        }
        marker = 0;
        if (!goldfish_nand_write_marker(bank, marker_offset, marker)) {
            return UINT32_MAX;
        }
        return 1;
    }
    return marker == 0xff ? 0 : 1;
}

static void goldfish_nand_execute(GoldfishLegacyNANDState *s, uint32_t command)
{
    GoldfishNANDBank *bank = goldfish_nand_bank(s);
    uint32_t result = UINT32_MAX;

    switch (command) {
    case CMD_GET_DEV_NAME:
        if (bank && s->data_address <= UINT64_MAX - strlen(bank->name) &&
            goldfish_nand_guest_copy(s->data_address, (void *)bank->name,
                                     strlen(bank->name), true)) {
            result = strlen(bank->name);
        }
        break;
    case CMD_READ:
        result = goldfish_nand_transfer(s, bank, false);
        break;
    case CMD_WRITE:
        result = goldfish_nand_transfer(s, bank, true);
        break;
    case CMD_ERASE:
        result = goldfish_nand_erase(bank, s->address, s->transfer_size);
        break;
    case CMD_BLOCK_BAD_GET:
        result = goldfish_nand_bad_block(bank, s->address, false);
        break;
    case CMD_BLOCK_BAD_SET:
        result = goldfish_nand_bad_block(bank, s->address, true);
        break;
    default:
        qemu_log_mask(LOG_UNIMP, "goldfish-nand: unsupported command %u\n",
                      command);
        break;
    }
    s->result = result;
}

static uint64_t goldfish_nand_read(void *opaque, hwaddr offset, unsigned size)
{
    GoldfishLegacyNANDState *s = opaque;
    GoldfishNANDBank *bank = goldfish_nand_bank(s);

    switch (offset) {
    case REG_VERSION: return NAND_VERSION_CURRENT;
    case REG_NUM_DEV: return s->bank_count;
    case REG_DEV: return s->selected_bank;
    case REG_DEV_FLAGS: return bank ? bank->flags : 0;
    case REG_DEV_NAME_LEN: return bank ? strlen(bank->name) : 0;
    case REG_DEV_PAGE_SIZE: return bank ? bank->page_size : 0;
    case REG_DEV_EXTRA_SIZE: return bank ? bank->oob_size : 0;
    case REG_DEV_ERASE_SIZE:
        /* The classic emulator reports zero for ext4 (OOB size zero) to
         * disable guest MTD caching; internal erase operations still use
         * the configured erase block size.
         */
        return bank && bank->oob_size
               ? (uint64_t)(bank->erase_size / bank->page_size) *
                 (bank->page_size + bank->oob_size) : 0;
    case REG_DEV_SIZE_LOW: return bank ? (uint32_t)bank->raw_size : 0;
    case REG_DEV_SIZE_HIGH: return bank ? (uint32_t)(bank->raw_size >> 32) : 0;
    case REG_RESULT: return s->result;
    case REG_DATA: return (uint32_t)s->data_address;
    case REG_DATA_HIGH: return (uint32_t)(s->data_address >> 32);
    case REG_TRANSFER_SIZE: return s->transfer_size;
    case REG_ADDR_LOW: return (uint32_t)s->address;
    case REG_ADDR_HIGH: return (uint32_t)(s->address >> 32);
    default:
        qemu_log_mask(LOG_UNIMP, "goldfish-nand: read at 0x%" HWADDR_PRIx "\n",
                      offset);
        return 0;
    }
}

static void goldfish_nand_write(void *opaque, hwaddr offset,
                                uint64_t value, unsigned size)
{
    GoldfishLegacyNANDState *s = opaque;

    switch (offset) {
    case REG_DEV:
        s->selected_bank = value;
        break;
    case REG_COMMAND:
        goldfish_nand_execute(s, value);
        break;
    case REG_DATA:
        s->data_address = deposit64(s->data_address, 0, 32, value);
        break;
    case REG_DATA_HIGH:
        s->data_address = deposit64(s->data_address, 32, 32, value);
        break;
    case REG_TRANSFER_SIZE:
        s->transfer_size = value;
        break;
    case REG_ADDR_LOW:
        s->address = deposit64(s->address, 0, 32, value);
        break;
    case REG_ADDR_HIGH:
        s->address = deposit64(s->address, 32, 32, value);
        break;
    case REG_CMD_PARAMS_ADDR_LOW:
    case REG_CMD_PARAMS_ADDR_HIGH:
        /* CMD_PARAMS_CAP is deliberately not advertised. */
        break;
    default:
        qemu_log_mask(LOG_UNIMP, "goldfish-nand: write at 0x%" HWADDR_PRIx "\n",
                      offset);
        break;
    }
}

static const MemoryRegionOps goldfish_nand_ops = {
    .read = goldfish_nand_read,
    .write = goldfish_nand_write,
    .endianness = DEVICE_NATIVE_ENDIAN,
    .valid = { .min_access_size = 4, .max_access_size = 4 },
    .impl = { .min_access_size = 4, .max_access_size = 4 },
};

static void goldfish_nand_init(Object *obj)
{
    GoldfishLegacyNANDState *s = GOLDFISH_LEGACY_NAND(obj);
}

static void goldfish_nand_reset_enter(Object *obj, ResetType type)
{
    GoldfishLegacyNANDState *s = GOLDFISH_LEGACY_NAND(obj);
    s->selected_bank = 0;
    s->result = UINT32_MAX;
    s->transfer_size = 0;
    s->address = 0;
    s->data_address = 0;
}

static void goldfish_nand_realize(DeviceState *dev, Error **errp)
{
    GoldfishLegacyNANDState *s = GOLDFISH_LEGACY_NAND(dev);
    BlockBackend *backends[GOLDFISH_NAND_MAX_BANKS] = {
        s->system, s->userdata, s->cache
    };
    const char *names[GOLDFISH_NAND_MAX_BANKS] = {
        "system", "userdata", "cache"
    };
    size_t i;

    /* Geometry remains configurable until the exact API-20 pairing is known. */
    if (!s->page_size || s->page_size > 1024 * 1024 ||
        s->oob_size > 1024 * 1024 || !s->erase_size ||
        s->erase_size > 64 * 1024 * 1024 ||
        s->erase_size % s->page_size != 0) {
        error_setg(errp, "goldfish-nand: invalid geometry page=%u oob=%u erase=%u",
                   s->page_size, s->oob_size, s->erase_size);
        return;
    }

    /* Bank numbers are part of the guest-visible ABI: never compact holes. */
    if ((!s->system && (s->userdata || s->cache)) ||
        (!s->userdata && s->cache)) {
        error_setg(errp, "goldfish-nand: banks must be configured contiguously "
                   "in system, userdata, cache order");
        return;
    }

    for (i = 0; i < GOLDFISH_NAND_MAX_BANKS; i++) {
        GoldfishNANDBank *bank;
        int64_t length;
        bool read_only;
        uint64_t perm;

        if (!backends[i]) {
            continue;
        }
        length = blk_getlength(backends[i]);
        if (length <= 0) {
            error_setg(errp, "goldfish-nand: backend '%s' has invalid size",
                       names[i]);
            return;
        }

        /*
         * An unattached if=none backend has no write permission merely
         * because its image was opened read-write. Request the device's
         * permissions explicitly before issuing block I/O.
         */
        read_only = bdrv_is_read_only(blk_bs(backends[i]));
        perm = BLK_PERM_CONSISTENT_READ |
               (read_only ? 0 : BLK_PERM_WRITE);
        if (blk_set_perm(backends[i], perm, BLK_PERM_ALL, errp) < 0) {
            return;
        }

        bank = &s->banks[s->bank_count++];
        bank->blk = backends[i];
        bank->name = names[i];
        bank->flags = read_only ? DEV_FLAG_READ_ONLY : 0;
        bank->page_size = s->page_size;
        bank->oob_size = s->oob_size;
        bank->erase_size = s->erase_size;
        bank->raw_size = length;

        if (bank->erase_size % bank->page_size != 0 ||
            bank->raw_size % (bank->page_size + bank->oob_size) != 0 ||
            bank->raw_size % ((uint64_t)(bank->page_size + bank->oob_size) *
                              (bank->erase_size / bank->page_size)) != 0) {
            error_setg(errp, "goldfish-nand: backend '%s' size %" PRId64
                       " is not aligned to raw page size %" PRIu64
                       " and raw erase size %" PRIu64,
                       names[i], length,
                       (uint64_t)bank->page_size + bank->oob_size,
                       ((uint64_t)bank->page_size + bank->oob_size) *
                       (bank->erase_size / bank->page_size));
            return;
        }
    }

    memory_region_init_io(&s->iomem, OBJECT(s), &goldfish_nand_ops, s,
                          TYPE_GOLDFISH_LEGACY_NAND, 0x1000);
    sysbus_init_mmio(SYS_BUS_DEVICE(dev), &s->iomem);
}

static const VMStateDescription vmstate_goldfish_nand = {
    .name = TYPE_GOLDFISH_LEGACY_NAND,
    .version_id = 1,
    .minimum_version_id = 1,
    .fields = (const VMStateField[]) {
        VMSTATE_UINT32(selected_bank, GoldfishLegacyNANDState),
        VMSTATE_UINT32(result, GoldfishLegacyNANDState),
        VMSTATE_UINT32(transfer_size, GoldfishLegacyNANDState),
        VMSTATE_UINT64(address, GoldfishLegacyNANDState),
        VMSTATE_UINT64(data_address, GoldfishLegacyNANDState),
        VMSTATE_END_OF_LIST()
    }
};

static Property goldfish_nand_properties[] = {
    DEFINE_PROP_DRIVE("system", GoldfishLegacyNANDState, system),
    DEFINE_PROP_DRIVE("userdata", GoldfishLegacyNANDState, userdata),
    DEFINE_PROP_DRIVE("cache", GoldfishLegacyNANDState, cache),
    DEFINE_PROP_UINT32("page-size", GoldfishLegacyNANDState, page_size,
                       NAND_PAGE_SIZE_DEFAULT),
    DEFINE_PROP_UINT32("oob-size", GoldfishLegacyNANDState, oob_size,
                       NAND_OOB_SIZE_DEFAULT),
    DEFINE_PROP_UINT32("erase-size", GoldfishLegacyNANDState, erase_size,
                       NAND_ERASE_SIZE_DEFAULT),
    DEFINE_PROP_END_OF_LIST(),
};

static void goldfish_nand_class_init(ObjectClass *oc, void *data)
{
    DeviceClass *dc = DEVICE_CLASS(oc);
    ResettableClass *rc = RESETTABLE_CLASS(oc);
    dc->realize = goldfish_nand_realize;
    rc->phases.enter = goldfish_nand_reset_enter;
    dc->vmsd = &vmstate_goldfish_nand;
    device_class_set_props(dc, goldfish_nand_properties);
}

static const TypeInfo goldfish_nand_info = {
    .name = TYPE_GOLDFISH_LEGACY_NAND,
    .parent = TYPE_SYS_BUS_DEVICE,
    .instance_size = sizeof(GoldfishLegacyNANDState),
    .instance_init = goldfish_nand_init,
    .class_init = goldfish_nand_class_init,
};

static void goldfish_nand_register_types(void)
{
    type_register_static(&goldfish_nand_info);
}
type_init(goldfish_nand_register_types)

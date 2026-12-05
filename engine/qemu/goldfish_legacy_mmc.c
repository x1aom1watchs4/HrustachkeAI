/* SPDX-License-Identifier: GPL-2.0-or-later
 *
 * Legacy Android Goldfish SD/MMC controller.
 *
 * Register and command behavior follows the historical Android emulator
 * goldfish_mmc implementation. This device is the removable SD-card path;
 * system/data/cache remain on the separate Goldfish NAND controller.
 */
#include "qemu/osdep.h"
#include "qapi/error.h"
#include "hw/sysbus.h"
#include "hw/irq.h"
#include "hw/qdev-properties-system.h"
#include "migration/vmstate.h"
#include "qemu/log.h"
#include "exec/address-spaces.h"
#include "sysemu/block-backend.h"
#include "block/block.h"
#include "hw/misc/goldfish_legacy_mmc.h"

enum {
    REG_INT_STATUS = 0x00,
    REG_INT_ENABLE = 0x04,
    REG_SET_BUFFER = 0x08,
    REG_COMMAND = 0x0c,
    REG_ARGUMENT = 0x10,
    REG_RESPONSE0 = 0x14,
    REG_RESPONSE1 = 0x18,
    REG_RESPONSE2 = 0x1c,
    REG_RESPONSE3 = 0x20,
    REG_BLOCK_LENGTH = 0x24,
    REG_BLOCK_COUNT = 0x28,
    REG_STATE = 0x2c,
};

enum {
    INT_END_OF_COMMAND = 1U << 0,
    INT_END_OF_DATA = 1U << 1,
    INT_STATE_CHANGE = 1U << 2,
    STATE_INSERTED = 1U << 0,
    STATE_READ_ONLY = 1U << 1,
    R1_READY_FOR_DATA = 1U << 8,
    R1_APP_CMD = 1U << 5,
    R1_STATE_TRAN = 4U << 9,
    R1_STATE_STBY = 3U << 9,
    R1_STATE_DATA = 5U << 9,
};

#define MMC_SECTOR_SIZE 512

static bool goldfish_mmc_copy(uint32_t guest_addr, void *buffer,
                              size_t length, bool to_guest)
{
    MemTxResult result;
    if (to_guest) {
        result = address_space_write(&address_space_memory, guest_addr,
                                     MEMTXATTRS_UNSPECIFIED, buffer, length);
    } else {
        result = address_space_read(&address_space_memory, guest_addr,
                                    MEMTXATTRS_UNSPECIFIED, buffer, length);
    }
    return result == MEMTX_OK;
}

static bool goldfish_mmc_transfer(GoldfishLegacyMMCState *s,
                                  uint64_t sector, uint32_t count,
                                  bool write_to_card)
{
    uint8_t buffer[MMC_SECTOR_SIZE];
    uint64_t sectors;
    if (!s->drive) {
        return false;
    }
    sectors = blk_getlength(s->drive) / MMC_SECTOR_SIZE;
    uint32_t i;

    if (!count || count > 65536 || sector > sectors ||
        count > sectors - sector ||
        (write_to_card && bdrv_is_read_only(blk_bs(s->drive)))) {
        return false;
    }

    for (i = 0; i < count; i++) {
        uint64_t guest = (uint64_t)s->buffer_address +
                         (uint64_t)i * MMC_SECTOR_SIZE;
        int ret;
        if (guest > UINT32_MAX ||
            guest + MMC_SECTOR_SIZE > (uint64_t)UINT32_MAX + 1) {
            return false;
        }
        if (write_to_card) {
            if (!goldfish_mmc_copy((uint32_t)guest, buffer,
                                   sizeof(buffer), false)) {
                return false;
            }
            ret = blk_pwrite(s->drive,
                             (sector + i) * MMC_SECTOR_SIZE,
                             sizeof(buffer), buffer, 0);
        } else {
            ret = blk_pread(s->drive,
                            (sector + i) * MMC_SECTOR_SIZE,
                            sizeof(buffer), buffer, 0);
            if (ret >= 0 &&
                !goldfish_mmc_copy((uint32_t)guest, buffer,
                                   sizeof(buffer), true)) {
                return false;
            }
        }
        if (ret < 0) {
            return false;
        }
    }
    return true;
}

static void goldfish_mmc_raise(GoldfishLegacyMMCState *s, uint32_t status)
{
    s->int_status |= status;
    qemu_set_irq(s->irq, !!(s->int_status & s->int_enable));
}

static void goldfish_mmc_command(GoldfishLegacyMMCState *s, uint32_t command)
{
    uint32_t opcode = command & 0x3f;
    uint32_t status = INT_END_OF_COMMAND;
    uint32_t arg = s->arg;
    uint64_t sectors = s->drive ?
                       blk_getlength(s->drive) / MMC_SECTOR_SIZE : 0;
    uint64_t capacity = sectors * MMC_SECTOR_SIZE;
    uint32_t transfer_count = s->block_count ? s->block_count : 1;
    uint64_t sector = arg;
    bool data_done = false;

    memset(s->response, 0, sizeof(s->response));

    switch (opcode) {
    case 0: /* GO_IDLE_STATE */
        s->is_sdhc = 0;
        s->block_length = MMC_SECTOR_SIZE;
        s->block_count = 1;
        break;
    case 2: /* ALL_SEND_CID */
        s->response[3] = 55788627;
        s->response[2] = 1429221959;
        s->response[1] = 0x80000f14;
        s->response[0] = 0xe6047a15;
        break;
    case 3: /* SEND_RELATIVE_ADDR */
        s->response[0] = 0x00010000;
        break;
    case 6: /* SWITCH_FUNC */
        if (arg == 0x00fffff1 || arg == 0x80fffff1) {
            uint8_t status_data[64] = { 0 };
            status_data[13] = 2;
            if (goldfish_mmc_copy(s->buffer_address, status_data,
                                  sizeof(status_data), true)) {
                data_done = true;
            }
        }
        s->response[0] = R1_STATE_TRAN | R1_READY_FOR_DATA;
        break;
    case 7: /* SELECT_CARD */
        s->response[0] = R1_STATE_TRAN | R1_READY_FOR_DATA;
        break;
    case 8: /* SEND_IF_COND */
        s->response[0] = arg & 0xfff;
        break;
    case 9: /* SEND_CSD */
        if (capacity > 2ULL * 1024 * 1024 * 1024) {
            uint32_t c_size = (uint32_t)(capacity / (512 * 1024) - 1);
            if (c_size > 0x3fffff) {
                s->response[0] = 0;
                break;
            }
            s->is_sdhc = 1;
            s->response[3] = 0x400e0032;
            s->response[2] = 0x5b590000 | (c_size >> 16);
            s->response[1] = 0x00007f80 | ((c_size & 0xffff) << 16);
            s->response[0] = 0x0a4040df;
        } else {
            uint64_t c = capacity >> 10;
            uint32_t exponent = 0;
            if (capacity < 9ULL * 1024 * 1024) {
                break;
            }
            while (c > 4096) {
                exponent++;
                c >>= 1;
            }
            if (exponent < 2 || exponent > 9) {
                break;
            }
            c--;
            s->is_sdhc = 0;
            s->response[3] = 0x00260032;
            s->response[2] = 0x5f5a8000 | (((uint32_t)c >> 2) & 0x3ff);
            s->response[1] = 0x3ef84fff | (((uint32_t)c & 3) << 30) |
                             ((exponent - 2) << 15);
            s->response[0] = 0x928040cb;
        }
        break;
    case 10: /* SEND_CID */
        s->response[3] = 55788627;
        s->response[2] = 1429221959;
        s->response[1] = 0x80000f14;
        s->response[0] = 0xe6047a15;
        break;
    case 12: /* STOP_TRANSMISSION */
        s->response[0] = R1_STATE_DATA | R1_READY_FOR_DATA;
        break;
    case 13: /* SEND_STATUS */
        s->response[0] = R1_STATE_TRAN | R1_READY_FOR_DATA;
        break;
    case 16: /* SET_BLOCKLEN */
        if (arg && arg <= 2048 && !(arg & (arg - 1))) {
            s->block_length = arg;
        }
        s->response[0] = R1_STATE_TRAN | R1_READY_FOR_DATA;
        break;
    case 17: /* READ_SINGLE_BLOCK */
        transfer_count = 1;
        /* fall through */
    case 18: /* READ_MULTIPLE_BLOCK */
        if (!s->is_sdhc) {
            if (!s->block_length || arg % s->block_length) {
                break;
            }
            sector = arg / s->block_length;
        }
        if (goldfish_mmc_transfer(s, sector, transfer_count, false)) {
            status |= INT_END_OF_DATA;
            s->response[0] = R1_STATE_TRAN | R1_READY_FOR_DATA;
        }
        break;
    case 23: /* SET_BLOCK_COUNT */
        if (arg && arg <= 65536) {
            s->block_count = arg;
        }
        s->response[0] = R1_STATE_TRAN | R1_READY_FOR_DATA;
        break;
    case 24: /* WRITE_BLOCK */
        transfer_count = 1;
        /* fall through */
    case 25: /* WRITE_MULTIPLE_BLOCK */
        if (!s->is_sdhc) {
            if (!s->block_length || arg % s->block_length) {
                break;
            }
            sector = arg / s->block_length;
        }
        if (goldfish_mmc_transfer(s, sector, transfer_count, true)) {
            status |= INT_END_OF_DATA;
            s->response[0] = R1_STATE_TRAN | R1_READY_FOR_DATA;
        }
        break;
    case 32: /* ERASE_WR_BLK_START */
    case 33: /* ERASE_WR_BLK_END */
        s->response[0] = R1_STATE_TRAN | R1_READY_FOR_DATA;
        break;
    case 38: /* ERASE */
        s->response[0] = R1_STATE_TRAN | R1_READY_FOR_DATA;
        break;
    case 41: /* APP_SEND_OP_COND */
        s->response[0] = 0x80ff8000;
        break;
    case 51: { /* APP_SEND_SCR */
        static const uint8_t scr[8] = { 0x02, 0x25, 0, 0, 0, 0, 0, 0 };
        if (goldfish_mmc_copy(s->buffer_address, (void *)scr,
                              sizeof(scr), true)) {
            status |= INT_END_OF_DATA;
            s->response[0] = R1_STATE_TRAN | R1_READY_FOR_DATA | R1_APP_CMD;
        }
        break;
    }
    case 55: /* APP_CMD */
        s->response[0] = R1_STATE_TRAN | R1_READY_FOR_DATA | R1_APP_CMD;
        break;
    default:
        qemu_log_mask(LOG_UNIMP, "goldfish-mmc: unsupported command %u arg=0x%x\n",
                      opcode, arg);
        break;
    }

    if (opcode == 5 || opcode == 52) {
        qemu_log_mask(LOG_GUEST_ERROR,
                      "goldfish-mmc: SDIO probe CMD%u arg=0x%x "
                      "response=0x%x card=%s status=0x%x\\n",
                      opcode, arg, s->response[0],
                      s->drive ? "inserted" : "absent", status);
    }

    if (data_done) {
        status |= INT_END_OF_DATA;
    }
    goldfish_mmc_raise(s, status);
}

static uint64_t goldfish_mmc_read(void *opaque, hwaddr offset, unsigned size)
{
    GoldfishLegacyMMCState *s = opaque;
    switch (offset) {
    case REG_INT_STATUS: return s->int_status & s->int_enable;
    case REG_RESPONSE0: return s->response[0];
    case REG_RESPONSE1: return s->response[1];
    case REG_RESPONSE2: return s->response[2];
    case REG_RESPONSE3: return s->response[3];
    case REG_STATE:
        return s->drive ? STATE_INSERTED |
               (bdrv_is_read_only(blk_bs(s->drive)) ? STATE_READ_ONLY : 0) : 0;
    default:
        qemu_log_mask(LOG_UNIMP, "goldfish-mmc: read at 0x%" HWADDR_PRIx "\n",
                      offset);
        return 0;
    }
}

static void goldfish_mmc_write(void *opaque, hwaddr offset,
                               uint64_t value, unsigned size)
{
    GoldfishLegacyMMCState *s = opaque;
    switch (offset) {
    case REG_INT_STATUS:
        s->int_status &= ~(uint32_t)value;
        qemu_set_irq(s->irq, !!(s->int_status & s->int_enable));
        break;
    case REG_INT_ENABLE:
        s->int_enable = value;
        s->int_status = 0;
        qemu_set_irq(s->irq, 0);
        break;
    case REG_SET_BUFFER:
        s->buffer_address = value;
        break;
    case REG_COMMAND:
        goldfish_mmc_command(s, value);
        break;
    case REG_ARGUMENT:
        s->arg = value;
        break;
    case REG_BLOCK_LENGTH:
        s->block_length = value + 1;
        break;
    case REG_BLOCK_COUNT:
        s->block_count = value + 1;
        break;
    default:
        qemu_log_mask(LOG_UNIMP, "goldfish-mmc: write at 0x%" HWADDR_PRIx "\n",
                      offset);
        break;
    }
}

static const MemoryRegionOps goldfish_mmc_ops = {
    .read = goldfish_mmc_read,
    .write = goldfish_mmc_write,
    .endianness = DEVICE_NATIVE_ENDIAN,
    .valid = { .min_access_size = 4, .max_access_size = 4 },
    .impl = { .min_access_size = 4, .max_access_size = 4 },
};

static void goldfish_mmc_reset_enter(Object *obj, ResetType type)
{
    GoldfishLegacyMMCState *s = GOLDFISH_LEGACY_MMC(obj);
    s->buffer_address = 0;
    s->int_status = 0;
    s->int_enable = 0;
    s->arg = 0;
    memset(s->response, 0, sizeof(s->response));
    s->block_length = MMC_SECTOR_SIZE;
    s->block_count = 1;
    s->is_sdhc = 0;
    qemu_set_irq(s->irq, 0);
}

static void goldfish_mmc_realize(DeviceState *dev, Error **errp)
{
    GoldfishLegacyMMCState *s = GOLDFISH_LEGACY_MMC(dev);
    int64_t length;
    uint64_t perm;
    /*
     * The classic board enumerates both MMC slots even when no card is
     * inserted. An absent optional backend is represented by STATE=0.
     */
    if (s->drive) {
        length = blk_getlength(s->drive);
        if (length < 9 * 1024 * 1024 || length % MMC_SECTOR_SIZE) {
            error_setg(errp, "goldfish-mmc: SD-card image must be at least 9 MiB "
                       "and aligned to 512-byte sectors");
            return;
        }
        perm = BLK_PERM_CONSISTENT_READ |
               (bdrv_is_read_only(blk_bs(s->drive)) ? 0 : BLK_PERM_WRITE);
        if (blk_set_perm(s->drive, perm, BLK_PERM_ALL, errp) < 0) {
            return;
        }
    }
    memory_region_init_io(&s->iomem, OBJECT(s), &goldfish_mmc_ops, s,
                          TYPE_GOLDFISH_LEGACY_MMC, 0x1000);
    sysbus_init_mmio(SYS_BUS_DEVICE(dev), &s->iomem);
}

static const VMStateDescription vmstate_goldfish_mmc = {
    .name = TYPE_GOLDFISH_LEGACY_MMC,
    .version_id = 1,
    .minimum_version_id = 1,
    .fields = (const VMStateField[]) {
        VMSTATE_UINT32(buffer_address, GoldfishLegacyMMCState),
        VMSTATE_UINT32(int_status, GoldfishLegacyMMCState),
        VMSTATE_UINT32(int_enable, GoldfishLegacyMMCState),
        VMSTATE_UINT32(arg, GoldfishLegacyMMCState),
        VMSTATE_UINT32_ARRAY(response, GoldfishLegacyMMCState, 4),
        VMSTATE_UINT32(block_length, GoldfishLegacyMMCState),
        VMSTATE_UINT32(block_count, GoldfishLegacyMMCState),
        VMSTATE_UINT32(is_sdhc, GoldfishLegacyMMCState),
        VMSTATE_END_OF_LIST()
    }
};

static Property goldfish_mmc_properties[] = {
    DEFINE_PROP_DRIVE("drive", GoldfishLegacyMMCState, drive),
    DEFINE_PROP_END_OF_LIST(),
};

static void goldfish_mmc_class_init(ObjectClass *oc, void *data)
{
    DeviceClass *dc = DEVICE_CLASS(oc);
    ResettableClass *rc = RESETTABLE_CLASS(oc);
    dc->realize = goldfish_mmc_realize;
    rc->phases.enter = goldfish_mmc_reset_enter;
    dc->vmsd = &vmstate_goldfish_mmc;
    device_class_set_props(dc, goldfish_mmc_properties);
}

static void goldfish_mmc_init(Object *obj)
{
    GoldfishLegacyMMCState *s = GOLDFISH_LEGACY_MMC(obj);
    sysbus_init_irq(SYS_BUS_DEVICE(obj), &s->irq);
}

static const TypeInfo goldfish_mmc_info = {
    .name = TYPE_GOLDFISH_LEGACY_MMC,
    .parent = TYPE_SYS_BUS_DEVICE,
    .instance_size = sizeof(GoldfishLegacyMMCState),
    .instance_init = goldfish_mmc_init,
    .class_init = goldfish_mmc_class_init,
};

static void goldfish_mmc_register_types(void)
{
    type_register_static(&goldfish_mmc_info);
}
type_init(goldfish_mmc_register_types)

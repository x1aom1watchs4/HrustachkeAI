/* SPDX-License-Identifier: GPL-2.0-or-later
 *
 * Legacy Goldfish platform-bus enumeration protocol.
 */
#include "qemu/osdep.h"
#include "hw/irq.h"
#include "hw/sysbus.h"
#include "hw/core/cpu.h"
#include "exec/address-spaces.h"
#include "sysemu/qtest.h"
#include "migration/vmstate.h"
#include "qemu/log.h"
#include "qemu/cutils.h"
#include "qemu/error-report.h"
#include "qemu/bitops.h"
#include "hw/misc/goldfish_legacy_bus.h"

enum {
    REG_OP = 0x00,
    REG_GET_NAME = 0x04,
    REG_NAME_LEN = 0x08,
    REG_ID = 0x0c,
    REG_IO_BASE = 0x10,
    REG_IO_SIZE = 0x14,
    REG_IRQ_BASE = 0x18,
    REG_IRQ_COUNT = 0x1c,
    REG_NAME_ADDR_HIGH = 0x20,
    OP_DONE = 0,
    OP_ADD_DEVICE = 8,
};

static void goldfish_legacy_bus_set_irq(GoldfishLegacyBusState *s, bool level)
{
    qemu_set_irq(s->irq, level);
}

static uint64_t goldfish_legacy_bus_read(void *opaque, hwaddr offset,
                                         unsigned size)
{
    GoldfishLegacyBusState *s = opaque;
    GoldfishLegacyBusEntry *entry;

    switch (offset) {
    case REG_OP:
        if (s->advance_pending) {
            s->current++;
            s->advance_pending = false;
        }
        if (s->current >= s->device_count) {
            goldfish_legacy_bus_set_irq(s, false);
            return OP_DONE;
        }
        s->advance_pending = true;
        return OP_ADD_DEVICE;
    case REG_NAME_LEN:
    case REG_ID:
    case REG_IO_BASE:
    case REG_IO_SIZE:
    case REG_IRQ_BASE:
    case REG_IRQ_COUNT:
        if (s->current >= s->device_count) {
            return 0;
        }
        entry = &s->devices[s->current];
        switch (offset) {
        case REG_NAME_LEN: return strlen(entry->name);
        case REG_ID: return entry->id;
        case REG_IO_BASE: return entry->base;
        case REG_IO_SIZE: return entry->size;
        case REG_IRQ_BASE: return entry->irq;
        case REG_IRQ_COUNT: return entry->irq_count;
        default: g_assert_not_reached();
        }
    default:
        qemu_log_mask(LOG_UNIMP, "goldfish-legacy-bus: read at 0x%" HWADDR_PRIx "\n",
                      offset);
        return 0;
    }
}

static void goldfish_legacy_bus_write(void *opaque, hwaddr offset,
                                      uint64_t value, unsigned size)
{
    GoldfishLegacyBusState *s = opaque;
    GoldfishLegacyBusEntry *entry;

    switch (offset) {
    case REG_OP:
        if (value == 0) {
            s->current = 0;
            s->advance_pending = false;
            goldfish_legacy_bus_set_irq(s, true);
        }
        break;
    case REG_NAME_ADDR_HIGH:
        s->name_address = deposit64(s->name_address, 32, 32, value);
        break;
    case REG_GET_NAME:
        if (s->current < s->device_count) {
            entry = &s->devices[s->current];
            s->name_address = deposit64(s->name_address, 0, 32, value);
            CPUState *cpu = first_cpu;
            MemTxResult result = MEMTX_ERROR;
            uint8_t verify[sizeof(s->devices[0].name)] = { 0 };
            size_t name_len = strlen(entry->name);

            /*
             * Keep the production path faithful to Goldfish: GET_NAME takes
             * a guest virtual pointer. In qtest mode the test supplies a
             * physical RAM address, so write through the same CPU address
             * space used by QTest and immediately verify the transaction.
             */
            if (!cpu) {
                error_report("goldfish-legacy-bus: GET_NAME has no first_cpu");
            } else if (qtest_enabled()) {
                result = address_space_write(cpu->as, s->name_address,
                                             MEMTXATTRS_UNSPECIFIED,
                                             (const uint8_t *)entry->name,
                                             name_len);
                if (result == MEMTX_OK) {
                    address_space_read(cpu->as, s->name_address,
                                       MEMTXATTRS_UNSPECIFIED, verify,
                                       name_len);
                }
                error_report("goldfish-legacy-bus: GET_NAME qtest=%d addr=0x%" PRIx64
                             " value=0x%" PRIx64 " cpu=%p as=%p result=%d"
                             " readback='%.*s'",
                             qtest_enabled(), s->name_address, value, cpu,
                             cpu->as, result, (int)name_len, verify);
            } else if (cpu_memory_rw_debug(cpu, s->name_address,
                                           entry->name, name_len, true) != 0) {
                error_report("goldfish-legacy-bus: guest virtual GET_NAME failed"
                             " addr=0x%" PRIx64, s->name_address);
            }
        }
        break;
    default:
        qemu_log_mask(LOG_UNIMP, "goldfish-legacy-bus: write at 0x%" HWADDR_PRIx "\n",
                      offset);
        break;
    }
}

static const MemoryRegionOps goldfish_legacy_bus_ops = {
    .read = goldfish_legacy_bus_read,
    .write = goldfish_legacy_bus_write,
    .endianness = DEVICE_NATIVE_ENDIAN,
    .valid = { .min_access_size = 4, .max_access_size = 4 },
    .impl = { .min_access_size = 4, .max_access_size = 4 },
};

void goldfish_legacy_bus_add_device(DeviceState *bus, const char *name,
                                    uint32_t id, uint32_t base, uint32_t size,
                                    uint32_t irq, uint32_t irq_count)
{
    GoldfishLegacyBusState *s = GOLDFISH_LEGACY_BUS(bus);
    GoldfishLegacyBusEntry *entry;

    if (s->device_count >= GOLDFISH_LEGACY_BUS_MAX_DEVICES ||
        name == NULL || strlen(name) >= sizeof(s->devices[0].name)) {
        error_report("goldfish-legacy-bus: invalid or excess device registration");
        return;
    }
    entry = &s->devices[s->device_count++];
    pstrcpy(entry->name, sizeof(entry->name), name);
    entry->id = id;
    entry->base = base;
    entry->size = size;
    entry->irq = irq;
    entry->irq_count = irq_count;
}

static void goldfish_legacy_bus_reset(DeviceState *dev)
{
    GoldfishLegacyBusState *s = GOLDFISH_LEGACY_BUS(dev);
    s->current = 0;
    s->advance_pending = false;
    s->name_address = 0;
    goldfish_legacy_bus_set_irq(s, false);
}

static const VMStateDescription vmstate_goldfish_legacy_bus = {
    .name = TYPE_GOLDFISH_LEGACY_BUS,
    .version_id = 1,
    .minimum_version_id = 1,
    .fields = (const VMStateField[]) {
        VMSTATE_UINT32(device_count, GoldfishLegacyBusState),
        VMSTATE_UINT32(current, GoldfishLegacyBusState),
        VMSTATE_BOOL(advance_pending, GoldfishLegacyBusState),
        VMSTATE_UINT64(name_address, GoldfishLegacyBusState),
        VMSTATE_END_OF_LIST()
    }
};

static void goldfish_legacy_bus_realize(DeviceState *dev, Error **errp)
{
    GoldfishLegacyBusState *s = GOLDFISH_LEGACY_BUS(dev);
    memory_region_init_io(&s->iomem, OBJECT(s), &goldfish_legacy_bus_ops, s,
                          TYPE_GOLDFISH_LEGACY_BUS, 0x1000);
}

static void goldfish_legacy_bus_init(Object *obj)
{
    GoldfishLegacyBusState *s = GOLDFISH_LEGACY_BUS(obj);
    SysBusDevice *sbd = SYS_BUS_DEVICE(obj);
    sysbus_init_mmio(sbd, &s->iomem);
    sysbus_init_irq(sbd, &s->irq);
}

static void goldfish_legacy_bus_class_init(ObjectClass *oc, void *data)
{
    DeviceClass *dc = DEVICE_CLASS(oc);
    dc->realize = goldfish_legacy_bus_realize;
    dc->vmsd = &vmstate_goldfish_legacy_bus;
    device_class_set_legacy_reset(dc, goldfish_legacy_bus_reset);
}

static const TypeInfo goldfish_legacy_bus_info = {
    .name = TYPE_GOLDFISH_LEGACY_BUS,
    .parent = TYPE_SYS_BUS_DEVICE,
    .instance_size = sizeof(GoldfishLegacyBusState),
    .instance_init = goldfish_legacy_bus_init,
    .class_init = goldfish_legacy_bus_class_init,
};

static void goldfish_legacy_bus_register_types(void)
{
    type_register_static(&goldfish_legacy_bus_info);
}
type_init(goldfish_legacy_bus_register_types)

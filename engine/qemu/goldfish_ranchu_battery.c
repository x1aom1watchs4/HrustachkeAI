/* SPDX-License-Identifier: GPL-2.0-or-later
 *
 * Minimal Goldfish battery register block used by the Ranchu board.
 *
 * The register layout follows the Android Goldfish battery driver ABI.
 * Values are deliberately static until a host battery service is connected.
 */
#include "qemu/osdep.h"
#include "hw/irq.h"
#include "hw/sysbus.h"
#include "migration/vmstate.h"
#include "qemu/log.h"
#include "hw/misc/goldfish_ranchu_battery.h"

enum {
    REG_INT_STATUS = 0x00,
    REG_INT_ENABLE = 0x04,
    REG_AC_ONLINE = 0x08,
    REG_STATUS = 0x0c,
    REG_HEALTH = 0x10,
    REG_PRESENT = 0x14,
    REG_CAPACITY = 0x18,
    REG_VOLTAGE = 0x1c,
    REG_TEMP = 0x20,
    REG_CHARGE_COUNTER = 0x24,
    REG_VOLTAGE_MAX = 0x28,
    REG_CURRENT_MAX = 0x2c,
    REG_CURRENT_NOW = 0x30,
    REG_CURRENT_AVG = 0x34,
    REG_CHARGE_FULL_UAH = 0x38,
    REG_CYCLE_COUNT = 0x40,

    INT_BATTERY_STATUS_CHANGED = 1U << 0,
    INT_AC_STATUS_CHANGED = 1U << 1,
    INT_VALID_MASK = INT_BATTERY_STATUS_CHANGED | INT_AC_STATUS_CHANGED,

    /* Linux power-supply ABI values used by the Goldfish battery driver. */
    POWER_SUPPLY_STATUS_CHARGING = 1,
    POWER_SUPPLY_HEALTH_GOOD = 1,
};

static void goldfish_ranchu_battery_update_irq(GoldfishRanchuBatteryState *s)
{
    qemu_set_irq(s->irq, (s->int_status & s->int_enable & INT_VALID_MASK) != 0);
}

static uint64_t goldfish_ranchu_battery_read(void *opaque, hwaddr offset,
                                              unsigned size)
{
    GoldfishRanchuBatteryState *s = opaque;
    uint32_t pending;

    (void)size;

    switch (offset) {
    case REG_INT_STATUS:
        pending = s->int_status & s->int_enable & INT_VALID_MASK;
        if (pending) {
            s->int_status &= ~pending;
            goldfish_ranchu_battery_update_irq(s);
        }
        return pending;
    case REG_INT_ENABLE:
        return s->int_enable;
    case REG_AC_ONLINE:
        return 1;
    case REG_STATUS:
        return POWER_SUPPLY_STATUS_CHARGING;
    case REG_HEALTH:
        return POWER_SUPPLY_HEALTH_GOOD;
    case REG_PRESENT:
        return 1;
    case REG_CAPACITY:
        return 100;
    case REG_VOLTAGE:
        return 5000000;
    case REG_TEMP:
        return 250;
    case REG_CHARGE_COUNTER:
        return 10000;
    case REG_VOLTAGE_MAX:
        return 5000000;
    case REG_CURRENT_MAX:
        return 0;
    case REG_CURRENT_NOW:
        return 0;
    case REG_CURRENT_AVG:
        return 0;
    case REG_CHARGE_FULL_UAH:
        return 3000000;
    case REG_CYCLE_COUNT:
        return 10;
    default:
        qemu_log_mask(LOG_UNIMP,
                      "goldfish-battery: read at 0x%08" HWADDR_PRIx "\n",
                      offset);
        return 0;
    }
}

static void goldfish_ranchu_battery_write(void *opaque, hwaddr offset,
                                           uint64_t value, unsigned size)
{
    GoldfishRanchuBatteryState *s = opaque;

    (void)size;
    switch (offset) {
    case REG_INT_ENABLE:
        s->int_enable = value & INT_VALID_MASK;
        goldfish_ranchu_battery_update_irq(s);
        break;
    default:
        qemu_log_mask(LOG_UNIMP,
                      "goldfish-battery: write at 0x%08" HWADDR_PRIx "\n",
                      offset);
        break;
    }
}

static const MemoryRegionOps goldfish_ranchu_battery_ops = {
    .read = goldfish_ranchu_battery_read,
    .write = goldfish_ranchu_battery_write,
    .endianness = DEVICE_LITTLE_ENDIAN,
    .valid = {
        .min_access_size = 4,
        .max_access_size = 4,
    },
    .impl = {
        .min_access_size = 4,
        .max_access_size = 4,
    },
};

static void goldfish_ranchu_battery_reset(DeviceState *dev)
{
    GoldfishRanchuBatteryState *s = GOLDFISH_RANCHU_BATTERY(dev);

    s->int_status = 0;
    s->int_enable = 0;
    goldfish_ranchu_battery_update_irq(s);
}

static void goldfish_ranchu_battery_realize(DeviceState *dev, Error **errp)
{
    GoldfishRanchuBatteryState *s = GOLDFISH_RANCHU_BATTERY(dev);

    (void)errp;
    memory_region_init_io(&s->iomem, OBJECT(s), &goldfish_ranchu_battery_ops,
                          s, TYPE_GOLDFISH_RANCHU_BATTERY, 0x1000);
    sysbus_init_mmio(SYS_BUS_DEVICE(dev), &s->iomem);
    sysbus_init_irq(SYS_BUS_DEVICE(dev), &s->irq);
}

static const VMStateDescription goldfish_ranchu_battery_vmstate = {
    .name = TYPE_GOLDFISH_RANCHU_BATTERY,
    .version_id = 1,
    .minimum_version_id = 1,
    .fields = (const VMStateField[]) {
        VMSTATE_UINT32(int_status, GoldfishRanchuBatteryState),
        VMSTATE_UINT32(int_enable, GoldfishRanchuBatteryState),
        VMSTATE_END_OF_LIST()
    },
};

static void goldfish_ranchu_battery_class_init(ObjectClass *klass, void *data)
{
    DeviceClass *dc = DEVICE_CLASS(klass);

    dc->realize = goldfish_ranchu_battery_realize;
    device_class_set_legacy_reset(dc, goldfish_ranchu_battery_reset);
    dc->vmsd = &goldfish_ranchu_battery_vmstate;
    dc->desc = "Goldfish battery MMIO device";
}

static const TypeInfo goldfish_ranchu_battery_type = {
    .name = TYPE_GOLDFISH_RANCHU_BATTERY,
    .parent = TYPE_SYS_BUS_DEVICE,
    .instance_size = sizeof(GoldfishRanchuBatteryState),
    .class_init = goldfish_ranchu_battery_class_init,
};

static void goldfish_ranchu_battery_register_types(void)
{
    type_register_static(&goldfish_ranchu_battery_type);
}

type_init(goldfish_ranchu_battery_register_types);

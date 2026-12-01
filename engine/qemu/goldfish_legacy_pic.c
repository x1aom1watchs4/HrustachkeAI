/* SPDX-License-Identifier: GPL-2.0-or-later
 *
 * Legacy Android Goldfish PIC protocol. This differs from QEMU's newer
 * goldfish_pic: register 0x04 returns an IRQ number, and DISABLE_ALL clears
 * asserted levels without changing enable bits.
 */
#include "qemu/osdep.h"
#include "hw/irq.h"
#include "hw/sysbus.h"
#include "migration/vmstate.h"
#include "qemu/log.h"
#include "hw/intc/goldfish_legacy_pic.h"

static uint32_t count_bits(uint32_t value)
{
    uint32_t count = 0;
    while (value) {
        count += value & 1;
        value >>= 1;
    }
    return count;
}

static uint32_t lowest_irq(uint32_t value)
{
    uint32_t irq = 0;
    while ((value & 1) == 0) {
        value >>= 1;
        irq++;
    }
    return irq;
}

enum {
    REG_STATUS = 0x00,
    REG_NUMBER = 0x04,
    REG_DISABLE_ALL = 0x08,
    REG_DISABLE = 0x0c,
    REG_ENABLE = 0x10,
};

static uint32_t goldfish_legacy_pic_pending(GoldfishLegacyPICState *s)
{
    return s->levels & s->enabled;
}

static void goldfish_legacy_pic_update(GoldfishLegacyPICState *s)
{
    qemu_set_irq(s->parent_irq, goldfish_legacy_pic_pending(s) != 0);
    /* The original ARM board exposes both CPU parent lines. The documented
     * Goldfish PIC register set only unmasks IRQ lines, so FIQ remains low. */
    qemu_set_irq(s->parent_fiq, 0);
}

static void goldfish_legacy_pic_set_irq(void *opaque, int irq, int level)
{
    GoldfishLegacyPICState *s = opaque;
    uint32_t mask = UINT32_C(1) << irq;

    if (level) {
        s->levels |= mask;
    } else {
        s->levels &= ~mask;
    }
    goldfish_legacy_pic_update(s);
}

static uint64_t goldfish_legacy_pic_read(void *opaque, hwaddr offset,
                                         unsigned size)
{
    GoldfishLegacyPICState *s = opaque;
    uint32_t pending = goldfish_legacy_pic_pending(s);

    switch (offset) {
    case REG_STATUS:
        return count_bits(pending);
    case REG_NUMBER:
        return pending == 0 ? 0 : lowest_irq(pending);
    default:
        qemu_log_mask(LOG_UNIMP, "goldfish-legacy-pic: read at 0x%" HWADDR_PRIx "\n",
                      offset);
        return 0;
    }
}

static void goldfish_legacy_pic_write(void *opaque, hwaddr offset,
                                      uint64_t value, unsigned size)
{
    GoldfishLegacyPICState *s = opaque;
    uint32_t irq;

    switch (offset) {
    case REG_DISABLE_ALL:
        s->levels = 0;
        break;
    case REG_DISABLE:
        irq = value;
        if (irq < 32) {
            s->enabled &= ~(UINT32_C(1) << irq);
        }
        break;
    case REG_ENABLE:
        irq = value;
        if (irq < 32) {
            s->enabled |= UINT32_C(1) << irq;
        }
        break;
    default:
        qemu_log_mask(LOG_UNIMP, "goldfish-legacy-pic: write at 0x%" HWADDR_PRIx "\n",
                      offset);
        break;
    }
    goldfish_legacy_pic_update(s);
}

static const MemoryRegionOps goldfish_legacy_pic_ops = {
    .read = goldfish_legacy_pic_read,
    .write = goldfish_legacy_pic_write,
    .endianness = DEVICE_NATIVE_ENDIAN,
    .valid = { .min_access_size = 4, .max_access_size = 4 },
    .impl = { .min_access_size = 4, .max_access_size = 4 },
};

static void goldfish_legacy_pic_reset(DeviceState *dev)
{
    GoldfishLegacyPICState *s = GOLDFISH_LEGACY_PIC(dev);
    s->levels = 0;
    s->enabled = 0;
    goldfish_legacy_pic_update(s);
}

static const VMStateDescription vmstate_goldfish_legacy_pic = {
    .name = TYPE_GOLDFISH_LEGACY_PIC,
    .version_id = 1,
    .minimum_version_id = 1,
    .fields = (const VMStateField[]) {
        VMSTATE_UINT32(levels, GoldfishLegacyPICState),
        VMSTATE_UINT32(enabled, GoldfishLegacyPICState),
        VMSTATE_END_OF_LIST()
    }
};

static void goldfish_legacy_pic_realize(DeviceState *dev, Error **errp)
{
    GoldfishLegacyPICState *s = GOLDFISH_LEGACY_PIC(dev);
    memory_region_init_io(&s->iomem, OBJECT(s), &goldfish_legacy_pic_ops, s,
                          TYPE_GOLDFISH_LEGACY_PIC, 0x1000);
}

static void goldfish_legacy_pic_init(Object *obj)
{
    GoldfishLegacyPICState *s = GOLDFISH_LEGACY_PIC(obj);
    SysBusDevice *sbd = SYS_BUS_DEVICE(obj);

    sysbus_init_mmio(sbd, &s->iomem);
    sysbus_init_irq(sbd, &s->parent_irq);
    sysbus_init_irq(sbd, &s->parent_fiq);
    qdev_init_gpio_in(DEVICE(obj), goldfish_legacy_pic_set_irq, 32);
}

static void goldfish_legacy_pic_class_init(ObjectClass *oc, const void *data)
{
    DeviceClass *dc = DEVICE_CLASS(oc);
    dc->realize = goldfish_legacy_pic_realize;
    dc->vmsd = &vmstate_goldfish_legacy_pic;
    device_class_set_legacy_reset(dc, goldfish_legacy_pic_reset);
}

static const TypeInfo goldfish_legacy_pic_info = {
    .name = TYPE_GOLDFISH_LEGACY_PIC,
    .parent = TYPE_SYS_BUS_DEVICE,
    .instance_size = sizeof(GoldfishLegacyPICState),
    .instance_init = goldfish_legacy_pic_init,
    .class_init = goldfish_legacy_pic_class_init,
};

static void goldfish_legacy_pic_register_types(void)
{
    type_register_static(&goldfish_legacy_pic_info);
}
type_init(goldfish_legacy_pic_register_types)

/* SPDX-License-Identifier: GPL-2.0-or-later
 *
 * Legacy Android Goldfish timer. Time is QEMU virtual-clock nanoseconds,
 * so it stops while the emulated machine is paused.
 */
#include "qemu/osdep.h"
#include "hw/irq.h"
#include "hw/sysbus.h"
#include "migration/vmstate.h"
#include "qemu/log.h"
#include "qemu/bitops.h"
#include "qemu/timer.h"
#include "hw/timer/goldfish_legacy_timer.h"

enum {
    REG_TIME_LOW = 0x00,
    REG_TIME_HIGH = 0x04,
    REG_ALARM_LOW = 0x08,
    REG_ALARM_HIGH = 0x0c,
    REG_CLEAR_INTERRUPT = 0x10,
    REG_CLEAR_ALARM = 0x14,
};

static void goldfish_legacy_timer_alarm(void *opaque)
{
    GoldfishLegacyTimerState *s = opaque;
    s->alarm_armed = false;
    qemu_set_irq(s->irq, 1);
}

static uint64_t goldfish_legacy_timer_read(void *opaque, hwaddr offset,
                                           unsigned size)
{
    GoldfishLegacyTimerState *s = opaque;

    switch (offset) {
    case REG_TIME_LOW:
        s->latched_time = qemu_clock_get_ns(QEMU_CLOCK_VIRTUAL);
        return (uint32_t)s->latched_time;
    case REG_TIME_HIGH:
        return (uint32_t)(s->latched_time >> 32);
    default:
        qemu_log_mask(LOG_UNIMP, "goldfish-legacy-timer: read at 0x%" HWADDR_PRIx "\n",
                      offset);
        return 0;
    }
}

static void goldfish_legacy_timer_write(void *opaque, hwaddr offset,
                                        uint64_t value, unsigned size)
{
    GoldfishLegacyTimerState *s = opaque;

    switch (offset) {
    case REG_ALARM_HIGH:
        s->alarm_time = deposit64(s->alarm_time, 32, 32, value);
        break;
    case REG_ALARM_LOW:
        s->alarm_time = deposit64(s->alarm_time, 0, 32, value);
        timer_del(s->alarm_timer);
        if (s->alarm_time <= qemu_clock_get_ns(QEMU_CLOCK_VIRTUAL)) {
            s->alarm_armed = false;
            qemu_set_irq(s->irq, 1);
        } else {
            s->alarm_armed = true;
            timer_mod(s->alarm_timer, s->alarm_time);
        }
        break;
    case REG_CLEAR_INTERRUPT:
        qemu_set_irq(s->irq, 0);
        break;
    case REG_CLEAR_ALARM:
        timer_del(s->alarm_timer);
        s->alarm_armed = false;
        break;
    default:
        qemu_log_mask(LOG_UNIMP, "goldfish-legacy-timer: write at 0x%" HWADDR_PRIx "\n",
                      offset);
        break;
    }
}

static const MemoryRegionOps goldfish_legacy_timer_ops = {
    .read = goldfish_legacy_timer_read,
    .write = goldfish_legacy_timer_write,
    .endianness = DEVICE_NATIVE_ENDIAN,
    .valid = { .min_access_size = 4, .max_access_size = 4 },
    .impl = { .min_access_size = 4, .max_access_size = 4 },
};

static void goldfish_legacy_timer_reset(DeviceState *dev)
{
    GoldfishLegacyTimerState *s = GOLDFISH_LEGACY_TIMER(dev);
    timer_del(s->alarm_timer);
    s->latched_time = 0;
    s->alarm_time = 0;
    s->alarm_armed = false;
    qemu_set_irq(s->irq, 0);
}

static int goldfish_legacy_timer_post_load(void *opaque, int version_id)
{
    GoldfishLegacyTimerState *s = opaque;
    if (s->alarm_armed) {
        timer_mod(s->alarm_timer, s->alarm_time);
    }
    return 0;
}

static const VMStateDescription vmstate_goldfish_legacy_timer = {
    .name = TYPE_GOLDFISH_LEGACY_TIMER,
    .version_id = 1,
    .minimum_version_id = 1,
    .post_load = goldfish_legacy_timer_post_load,
    .fields = (const VMStateField[]) {
        VMSTATE_UINT64(latched_time, GoldfishLegacyTimerState),
        VMSTATE_UINT64(alarm_time, GoldfishLegacyTimerState),
        VMSTATE_BOOL(alarm_armed, GoldfishLegacyTimerState),
        VMSTATE_END_OF_LIST()
    }
};

static void goldfish_legacy_timer_realize(DeviceState *dev, Error **errp)
{
    GoldfishLegacyTimerState *s = GOLDFISH_LEGACY_TIMER(dev);
    memory_region_init_io(&s->iomem, OBJECT(s), &goldfish_legacy_timer_ops, s,
                          TYPE_GOLDFISH_LEGACY_TIMER, 0x1000);
    s->alarm_timer = timer_new_ns(QEMU_CLOCK_VIRTUAL,
                                  goldfish_legacy_timer_alarm, s);
}

static void goldfish_legacy_timer_init(Object *obj)
{
    GoldfishLegacyTimerState *s = GOLDFISH_LEGACY_TIMER(obj);
    SysBusDevice *sbd = SYS_BUS_DEVICE(obj);
    sysbus_init_mmio(sbd, &s->iomem);
    sysbus_init_irq(sbd, &s->irq);
}

static void goldfish_legacy_timer_class_init(ObjectClass *oc, const void *data)
{
    DeviceClass *dc = DEVICE_CLASS(oc);
    dc->realize = goldfish_legacy_timer_realize;
    dc->vmsd = &vmstate_goldfish_legacy_timer;
    device_class_set_legacy_reset(dc, goldfish_legacy_timer_reset);
}

static const TypeInfo goldfish_legacy_timer_info = {
    .name = TYPE_GOLDFISH_LEGACY_TIMER,
    .parent = TYPE_SYS_BUS_DEVICE,
    .instance_size = sizeof(GoldfishLegacyTimerState),
    .instance_init = goldfish_legacy_timer_init,
    .class_init = goldfish_legacy_timer_class_init,
};

static void goldfish_legacy_timer_register_types(void)
{
    type_register_static(&goldfish_legacy_timer_info);
}
type_init(goldfish_legacy_timer_register_types)

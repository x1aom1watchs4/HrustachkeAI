/* SPDX-License-Identifier: GPL-2.0-or-later
 *
 * Legacy Android Goldfish real-time clock.
 * Reports host wall-clock time in nanoseconds, rounded down to whole seconds.
 * Alarm registers are accepted for compatibility but do not schedule alarms.
 */
#include "qemu/osdep.h"
#include "hw/irq.h"
#include "hw/sysbus.h"
#include "migration/vmstate.h"
#include "qemu/log.h"
#include "qemu/timer.h"
#include "hw/timer/goldfish_legacy_rtc.h"

enum {
    REG_TIME_LOW = 0x00,
    REG_TIME_HIGH = 0x04,
    REG_ALARM_LOW = 0x08,
    REG_ALARM_HIGH = 0x0c,
    REG_CLEAR_INTERRUPT = 0x10,
};

static uint64_t goldfish_legacy_rtc_read(void *opaque, hwaddr offset,
                                         unsigned size)
{
    GoldfishLegacyRTCState *s = opaque;
    switch (offset) {
    case REG_TIME_LOW:
        /*
         * QEMU_CLOCK_REALTIME is an elapsed-time clock, not Unix time.
         * Goldfish RTC exposes wall-clock nanoseconds, so use HOST.
         */
        s->latched_time =
            (qemu_clock_get_ns(QEMU_CLOCK_HOST) / NANOSECONDS_PER_SECOND) *
            NANOSECONDS_PER_SECOND;
        return (uint32_t)s->latched_time;
    case REG_TIME_HIGH:
        return (uint32_t)(s->latched_time >> 32);
    default:
        qemu_log_mask(LOG_UNIMP,
                      "goldfish-legacy-rtc: read at 0x%" HWADDR_PRIx "\n",
                      offset);
        return 0;
    }
}

static void goldfish_legacy_rtc_write(void *opaque, hwaddr offset,
                                      uint64_t value, unsigned size)
{
    GoldfishLegacyRTCState *s = opaque;
    switch (offset) {
    case REG_ALARM_LOW:
    case REG_ALARM_HIGH:
        /* Legacy Goldfish RTC alarms are intentionally non-functional. */
        break;
    case REG_CLEAR_INTERRUPT:
        qemu_set_irq(s->irq, 0);
        break;
    default:
        qemu_log_mask(LOG_UNIMP,
                      "goldfish-legacy-rtc: write at 0x%" HWADDR_PRIx "\n",
                      offset);
        break;
    }
}

static const MemoryRegionOps goldfish_legacy_rtc_ops = {
    .read = goldfish_legacy_rtc_read,
    .write = goldfish_legacy_rtc_write,
    .endianness = DEVICE_NATIVE_ENDIAN,
    .valid = { .min_access_size = 4, .max_access_size = 4 },
    .impl = { .min_access_size = 4, .max_access_size = 4 },
};

static void goldfish_legacy_rtc_reset(DeviceState *dev)
{
    GoldfishLegacyRTCState *s = GOLDFISH_LEGACY_RTC(dev);
    s->latched_time = 0;
    qemu_set_irq(s->irq, 0);
}

static const VMStateDescription vmstate_goldfish_legacy_rtc = {
    .name = TYPE_GOLDFISH_LEGACY_RTC,
    .version_id = 1,
    .minimum_version_id = 1,
    .fields = (const VMStateField[]) {
        VMSTATE_UINT64(latched_time, GoldfishLegacyRTCState),
        VMSTATE_END_OF_LIST()
    }
};

static void goldfish_legacy_rtc_realize(DeviceState *dev, Error **errp)
{
    GoldfishLegacyRTCState *s = GOLDFISH_LEGACY_RTC(dev);
    memory_region_init_io(&s->iomem, OBJECT(s), &goldfish_legacy_rtc_ops, s,
                          TYPE_GOLDFISH_LEGACY_RTC, 0x1000);
}

static void goldfish_legacy_rtc_init(Object *obj)
{
    GoldfishLegacyRTCState *s = GOLDFISH_LEGACY_RTC(obj);
    SysBusDevice *sbd = SYS_BUS_DEVICE(obj);
    sysbus_init_mmio(sbd, &s->iomem);
    sysbus_init_irq(sbd, &s->irq);
}

static void goldfish_legacy_rtc_class_init(ObjectClass *oc, void *data)
{
    DeviceClass *dc = DEVICE_CLASS(oc);
    dc->realize = goldfish_legacy_rtc_realize;
    dc->vmsd = &vmstate_goldfish_legacy_rtc;
    device_class_set_legacy_reset(dc, goldfish_legacy_rtc_reset);
}

static const TypeInfo goldfish_legacy_rtc_info = {
    .name = TYPE_GOLDFISH_LEGACY_RTC,
    .parent = TYPE_SYS_BUS_DEVICE,
    .instance_size = sizeof(GoldfishLegacyRTCState),
    .instance_init = goldfish_legacy_rtc_init,
    .class_init = goldfish_legacy_rtc_class_init,
};

static void goldfish_legacy_rtc_register_types(void)
{
    type_register_static(&goldfish_legacy_rtc_info);
}
type_init(goldfish_legacy_rtc_register_types)

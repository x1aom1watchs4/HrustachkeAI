/* SPDX-License-Identifier: GPL-2.0-or-later
 *
 * Legacy Android ARM Goldfish machine bring-up.
 * The platform bus advertises the bus, serial console, timer/RTC, RGB565
 * framebuffer, legacy battery and evdev input, optional NAND and SD/MMC,
 * qemu_pipe, and limited qemud sensors/boot-properties services; guest boot remains unverified.
 */
#include "qemu/osdep.h"
#include "qemu/units.h"
#include "qapi/error.h"
#include "qemu/error-report.h"
#include "qemu/log.h"
#include "hw/arm/boot.h"
#include "hw/boards.h"
#include "hw/char/goldfish_tty.h"
#include "hw/display/goldfish_legacy_fb.h"
#include "hw/input/goldfish_legacy_events.h"
#include "hw/misc/goldfish_legacy_bus.h"
#include "hw/qdev-properties-system.h"
#include "exec/address-spaces.h"
#include "hw/irq.h"
#include "hw/sysbus.h"
#include "sysemu/sysemu.h"
#include "target/arm/cpu-qom.h"
#include "hw/intc/goldfish_legacy_pic.h"
#include "hw/timer/goldfish_legacy_timer.h"
#include "hw/timer/goldfish_legacy_rtc.h"
#include "hw/misc/goldfish_legacy_nand.h"
#include "hw/misc/goldfish_legacy_mmc.h"
#include "hw/misc/goldfish_legacy_pipe.h"
#include "sysemu/block-backend.h"

typedef struct GoldfishWearMachineState {
    MachineState parent;
    struct arm_boot_info bootinfo;
    MemoryRegion battery_mmio;
    qemu_irq battery_irq;
    uint32_t battery_int_status;
    uint32_t battery_int_enable;
} GoldfishWearMachineState;

enum {
    BATTERY_INT_STATUS = 0x00,
    BATTERY_INT_ENABLE = 0x04,
    BATTERY_AC_ONLINE = 0x08,
    BATTERY_STATUS = 0x0c,
    BATTERY_HEALTH = 0x10,
    BATTERY_PRESENT = 0x14,
    BATTERY_CAPACITY = 0x18,
    BATTERY_STATUS_CHANGED = 1U << 0,
    AC_STATUS_CHANGED = 1U << 1,
};

static uint64_t goldfish_wear_battery_read(void *opaque, hwaddr offset,
                                            unsigned size)
{
    GoldfishWearMachineState *s = opaque;
    uint32_t status;

    (void)size;
    switch (offset) {
    case BATTERY_INT_STATUS:
        status = s->battery_int_status & s->battery_int_enable;
        if (status) {
            s->battery_int_status = 0;
            qemu_set_irq(s->battery_irq, 0);
        }
        return status;
    case BATTERY_INT_ENABLE: return s->battery_int_enable;
    case BATTERY_AC_ONLINE: return 1; /* connected to charger */
    case BATTERY_STATUS: return 1;    /* POWER_SUPPLY_STATUS_CHARGING */
    case BATTERY_HEALTH: return 1;    /* POWER_SUPPLY_HEALTH_GOOD */
    case BATTERY_PRESENT: return 1;
    case BATTERY_CAPACITY: return 50;
    default:
        qemu_log_mask(LOG_UNIMP, "goldfish-battery: read at 0x%" HWADDR_PRIx "\\n",
                      offset);
        return 0;
    }
}

static void goldfish_wear_battery_write(void *opaque, hwaddr offset,
                                         uint64_t value, unsigned size)
{
    GoldfishWearMachineState *s = opaque;

    (void)size;
    if (offset == BATTERY_INT_ENABLE) {
        s->battery_int_enable = value;
    } else {
        qemu_log_mask(LOG_UNIMP,
                      "goldfish-battery: write at 0x%" HWADDR_PRIx "\\n",
                      offset);
    }
}

static const MemoryRegionOps goldfish_wear_battery_ops = {
    .read = goldfish_wear_battery_read,
    .write = goldfish_wear_battery_write,
    .endianness = DEVICE_NATIVE_ENDIAN,
    .valid = { .min_access_size = 4, .max_access_size = 4 },
    .impl = { .min_access_size = 4, .max_access_size = 4 },
};

static void goldfish_wear_init(MachineState *machine)
{
    GoldfishWearMachineState *s = (GoldfishWearMachineState *)machine;
    MemoryRegion *sysmem = get_system_memory();
    Object *cpuobj;
    ARMCPU *cpu;
    DeviceState *pic;
    DeviceState *timer;
    DeviceState *rtc;
    DeviceState *tty;
    DeviceState *tty1;
    DeviceState *bus;
    DeviceState *fb;
    DeviceState *events;
    DeviceState *nand;
    DeviceState *mmc;
    DeviceState *pipe;
    Chardev *serial1;
    BlockBackend *nand_system;
    BlockBackend *nand_userdata;
    BlockBackend *nand_cache;
    BlockBackend *sdcard;
    bool has_sdcard;
    bool has_tty1;
    uint32_t next_base = 0xff010000;
    uint32_t next_irq = 10;
    uint32_t rtc_base, rtc_irq;
    uint32_t tty1_base = 0, tty1_irq = 0;
    uint32_t fb_base, fb_irq;
    uint32_t mmc_irq = 0;
    uint32_t battery_base, battery_irq;
    uint32_t events_base, events_irq;
    uint32_t nand_base = 0;
    uint32_t pipe_base, pipe_irq;

    if (machine->smp.cpus != 1 || machine->smp.max_cpus != 1) {
        error_report("goldfish-wear supports exactly one ARM CPU");
        exit(1);
    }
    if (machine->ram_size == 0 || machine->ram_size > 0x20000000) {
        error_report("goldfish-wear RAM must be between 1 byte and 512 MiB");
        exit(1);
    }

    cpuobj = object_new(machine->cpu_type);
    qdev_realize(DEVICE(cpuobj), NULL, &error_fatal);
    cpu = ARM_CPU(cpuobj);
    memory_region_add_subregion(sysmem, 0, machine->ram);

    pic = qdev_new(TYPE_GOLDFISH_LEGACY_PIC);
    sysbus_realize_and_unref(SYS_BUS_DEVICE(pic), &error_fatal);
    sysbus_mmio_map(SYS_BUS_DEVICE(pic), 0, 0xff000000);
    sysbus_connect_irq(SYS_BUS_DEVICE(pic), 0,
                       qdev_get_gpio_in(DEVICE(cpu), ARM_CPU_IRQ));
    sysbus_connect_irq(SYS_BUS_DEVICE(pic), 1,
                       qdev_get_gpio_in(DEVICE(cpu), ARM_CPU_FIQ));

    nand_system = blk_by_name("wear-system");
    nand_userdata = blk_by_name("wear-data");
    nand_cache = blk_by_name("wear-cache");
    sdcard = blk_by_name("wear-sdcard");
    has_sdcard = sdcard != NULL;
    serial1 = serial_hd(1);
    has_tty1 = serial1 != NULL;

    if ((nand_userdata || nand_cache) && !nand_system) {
        error_report("goldfish-wear NAND banks must be supplied in system, userdata, cache order");
        exit(1);
    }
    if (nand_cache && !nand_userdata) {
        error_report("goldfish-wear cache NAND requires the userdata bank");
        exit(1);
    }

    /*
     * Reproduce the classic goldfish_device allocator for the devices this
     * board implements. RTC is the first dynamic device. A second serial port
     * (ttyGF1, used by legacy qemud command lines) consumes the next slot when
     * the caller provides serial_hd(1). Optional NIC/audio devices are not
     * modeled here and therefore do not consume slots/IRQs.
     */
    rtc_base = next_base;
    rtc_irq = next_irq++;
    next_base += 0x1000;

    if (has_tty1) {
        tty1_base = next_base;
        tty1_irq = next_irq++;
        next_base += 0x1000;
    }

    fb_base = next_base;
    fb_irq = next_irq++;
    next_base += 0x1000;

    if (has_sdcard) {
        mmc_irq = next_irq++;
    }

    battery_base = next_base;
    battery_irq = next_irq++;
    next_base += 0x1000;

    events_base = next_base;
    events_irq = next_irq++;
    next_base += 0x1000;

    if (nand_system) {
        nand_base = next_base;
        next_base += 0x1000;
    }

    pipe_base = next_base;
    pipe_irq = next_irq++;

    bus = qdev_new(TYPE_GOLDFISH_LEGACY_BUS);
    goldfish_legacy_bus_add_device(bus, "goldfish_device_bus", UINT32_MAX,
                                   0xff001000, 0x1000, 1, 1);
    goldfish_legacy_bus_add_device(bus, "goldfish_timer", UINT32_MAX,
                                   0xff003000, 0x1000, 3, 1);

    rtc = qdev_new(TYPE_GOLDFISH_LEGACY_RTC);
    sysbus_realize_and_unref(SYS_BUS_DEVICE(rtc), &error_fatal);
    sysbus_mmio_map(SYS_BUS_DEVICE(rtc), 0, rtc_base);
    sysbus_connect_irq(SYS_BUS_DEVICE(rtc), 0,
                       qdev_get_gpio_in(pic, rtc_irq));
    goldfish_legacy_bus_add_device(bus, "goldfish_rtc", UINT32_MAX,
                                   rtc_base, 0x1000, rtc_irq, 1);

    goldfish_legacy_bus_add_device(bus, "goldfish_tty", 0,
                                   0xff002000, 0x1000, 4, 1);

    if (has_tty1) {
        tty1 = qdev_new(TYPE_GOLDFISH_TTY);
        qdev_prop_set_chr(tty1, "chardev", serial1);
        sysbus_realize_and_unref(SYS_BUS_DEVICE(tty1), &error_fatal);
        sysbus_mmio_map(SYS_BUS_DEVICE(tty1), 0, tty1_base);
        sysbus_connect_irq(SYS_BUS_DEVICE(tty1), 0,
                           qdev_get_gpio_in(pic, tty1_irq));
        goldfish_legacy_bus_add_device(bus, "goldfish_tty", 1,
                                       tty1_base, 0x1000, tty1_irq, 1);
    }

    fb = qdev_new(TYPE_GOLDFISH_LEGACY_FB);
    object_property_set_link(OBJECT(fb), "framebuffer-memory",
                             OBJECT(sysmem), &error_fatal);
    sysbus_realize_and_unref(SYS_BUS_DEVICE(fb), &error_fatal);
    sysbus_mmio_map(SYS_BUS_DEVICE(fb), 0, fb_base);
    sysbus_connect_irq(SYS_BUS_DEVICE(fb), 0,
                       qdev_get_gpio_in(pic, fb_irq));
    goldfish_legacy_bus_add_device(bus, "goldfish_fb", 0,
                                   fb_base, 0x1000, fb_irq, 1);

    if (sdcard) {
        mmc = qdev_new(TYPE_GOLDFISH_LEGACY_MMC);
        qdev_prop_set_drive(mmc, "drive", sdcard);
        sysbus_realize_and_unref(SYS_BUS_DEVICE(mmc), &error_fatal);
        sysbus_mmio_map(SYS_BUS_DEVICE(mmc), 0, 0xff005000);
        sysbus_connect_irq(SYS_BUS_DEVICE(mmc), 0,
                           qdev_get_gpio_in(pic, mmc_irq));
        goldfish_legacy_bus_add_device(bus, "goldfish_mmc", 0,
                                       0xff005000, 0x1000, mmc_irq, 1);
    }

    /* Minimal classic battery registers; values model a present, charging watch. */
    s->battery_irq = qdev_get_gpio_in(pic, battery_irq);
    memory_region_init_io(&s->battery_mmio, OBJECT(machine),
                          &goldfish_wear_battery_ops, s,
                          "goldfish-battery", 0x1000);
    memory_region_add_subregion(sysmem, battery_base, &s->battery_mmio);
    goldfish_legacy_bus_add_device(bus, "goldfish-battery", 0,
                                   battery_base, 0x1000, battery_irq, 1);

    events = qdev_new(TYPE_GOLDFISH_LEGACY_EVENTS);
    sysbus_realize_and_unref(SYS_BUS_DEVICE(events), &error_fatal);
    sysbus_mmio_map(SYS_BUS_DEVICE(events), 0, events_base);
    sysbus_connect_irq(SYS_BUS_DEVICE(events), 0,
                       qdev_get_gpio_in(pic, events_irq));
    goldfish_legacy_bus_add_device(bus, "goldfish_events", 0,
                                   events_base, 0x1000, events_irq, 1);

    if (nand_system || nand_userdata || nand_cache) {
        nand = qdev_new(TYPE_GOLDFISH_LEGACY_NAND);
        if (nand_system) {
            qdev_prop_set_drive(nand, "system", nand_system);
        }
        if (nand_userdata) {
            qdev_prop_set_drive(nand, "userdata", nand_userdata);
        }
        if (nand_cache) {
            qdev_prop_set_drive(nand, "cache", nand_cache);
        }
        sysbus_realize_and_unref(SYS_BUS_DEVICE(nand), &error_fatal);
        sysbus_mmio_map(SYS_BUS_DEVICE(nand), 0, nand_base);
        goldfish_legacy_bus_add_device(bus, "goldfish_nand", 0,
                                       nand_base, 0x1000, 0, 0);
    }

    pipe = qdev_new(TYPE_GOLDFISH_LEGACY_PIPE);
    sysbus_realize_and_unref(SYS_BUS_DEVICE(pipe), &error_fatal);
    sysbus_mmio_map(SYS_BUS_DEVICE(pipe), 0, pipe_base);
    sysbus_connect_irq(SYS_BUS_DEVICE(pipe), 0,
                       qdev_get_gpio_in(pic, pipe_irq));
    goldfish_legacy_bus_add_device(bus, "qemu_pipe", UINT32_MAX,
                                   pipe_base, 0x2000, pipe_irq, 1);

    sysbus_realize_and_unref(SYS_BUS_DEVICE(bus), &error_fatal);
    sysbus_mmio_map(SYS_BUS_DEVICE(bus), 0, 0xff001000);
    sysbus_connect_irq(SYS_BUS_DEVICE(bus), 0,
                       qdev_get_gpio_in(pic, 1));

    tty = qdev_new(TYPE_GOLDFISH_TTY);
    qdev_prop_set_chr(tty, "chardev", serial_hd(0));
    sysbus_realize_and_unref(SYS_BUS_DEVICE(tty), &error_fatal);
    sysbus_mmio_map(SYS_BUS_DEVICE(tty), 0, 0xff002000);
    sysbus_connect_irq(SYS_BUS_DEVICE(tty), 0,
                       qdev_get_gpio_in(pic, 4));

    timer = qdev_new(TYPE_GOLDFISH_LEGACY_TIMER);
    sysbus_realize_and_unref(SYS_BUS_DEVICE(timer), &error_fatal);
    sysbus_mmio_map(SYS_BUS_DEVICE(timer), 0, 0xff003000);
    sysbus_connect_irq(SYS_BUS_DEVICE(timer), 0,
                       qdev_get_gpio_in(pic, 3));

    s->bootinfo.ram_size = machine->ram_size;
    s->bootinfo.board_id = 1441;
    arm_load_kernel(cpu, machine, &s->bootinfo);
}

static void goldfish_wear_machine_class_init(ObjectClass *oc, void *data)
{
    MachineClass *mc = MACHINE_CLASS(oc);
    mc->desc = "Legacy Android ARM Goldfish board (WearCore bring-up)";
    mc->init = goldfish_wear_init;
    mc->default_cpu_type = ARM_CPU_TYPE_NAME("arm926");
    /* Wear API 20 device RAM is not yet confirmed; 512 MiB is a provisional
     * ceiling/default suitable for bringing up the historical ARM guest. */
    mc->default_ram_size = 512 * MiB;
    mc->default_ram_id = "goldfish-wear.ram";
}

static const TypeInfo goldfish_wear_machine_type = {
    .name = MACHINE_TYPE_NAME("goldfish-wear"),
    .parent = TYPE_MACHINE,
    .instance_size = sizeof(GoldfishWearMachineState),
    .class_init = goldfish_wear_machine_class_init,
};

static void goldfish_wear_machine_register_types(void)
{
    type_register_static(&goldfish_wear_machine_type);
}
type_init(goldfish_wear_machine_register_types)

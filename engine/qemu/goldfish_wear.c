/* SPDX-License-Identifier: GPL-2.0-or-later
 *
 * Legacy Android ARM Goldfish machine bring-up.
 * The platform bus advertises the bus, serial console, timer, RGB565
 * framebuffer, legacy evdev input, optional experimental NAND and optional
 * SD/MMC, qemu_pipe, a static battery-register test device, and limited qemud
 * sensors/boot-properties services; guest boot remains unverified.
 */
#include "qemu/osdep.h"
#include "qemu/units.h"
#include "qapi/error.h"
#include "qemu/error-report.h"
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
#include "hw/misc/goldfish_ranchu_battery.h"
#include "sysemu/block-backend.h"

typedef struct GoldfishWearMachineState {
    MachineState parent;
    struct arm_boot_info bootinfo;
} GoldfishWearMachineState;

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
    DeviceState *bus;
    DeviceState *fb;
    DeviceState *events;
    DeviceState *nand;
    DeviceState *mmc0;
    DeviceState *mmc1;
    DeviceState *pipe;
    DeviceState *battery;
    BlockBackend *nand_system;
    BlockBackend *nand_userdata;
    BlockBackend *nand_cache;
    BlockBackend *sdcard0;
    BlockBackend *sdcard1;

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

    /*
     * Reproduce the classic Android ARM board's registration order. The
     * historical allocator starts at 0xff010000 / IRQ 10:
     * RTC, framebuffer, MMC slot 0, MMC slot 1, events, NAND, qemu_pipe,
     * then the experimental static battery register model for qtest.
     * Fixed-address devices (bus, timer, TTY, MMC) keep their specified bases.
     */
    bus = qdev_new(TYPE_GOLDFISH_LEGACY_BUS);
    goldfish_legacy_bus_add_device(bus, "goldfish_device_bus", UINT32_MAX,
                                   0xff001000, 0x1000, 1, 1);

    timer = qdev_new(TYPE_GOLDFISH_LEGACY_TIMER);
    sysbus_realize_and_unref(SYS_BUS_DEVICE(timer), &error_fatal);
    sysbus_mmio_map(SYS_BUS_DEVICE(timer), 0, 0xff003000);
    sysbus_connect_irq(SYS_BUS_DEVICE(timer), 0,
                       qdev_get_gpio_in(pic, 3));
    goldfish_legacy_bus_add_device(bus, "goldfish_timer", UINT32_MAX,
                                   0xff003000, 0x1000, 3, 1);

    /* RTC is the first dynamically allocated legacy Goldfish device. */
    rtc = qdev_new(TYPE_GOLDFISH_LEGACY_RTC);
    sysbus_realize_and_unref(SYS_BUS_DEVICE(rtc), &error_fatal);
    sysbus_mmio_map(SYS_BUS_DEVICE(rtc), 0, 0xff010000);
    sysbus_connect_irq(SYS_BUS_DEVICE(rtc), 0,
                       qdev_get_gpio_in(pic, 10));
    goldfish_legacy_bus_add_device(bus, "goldfish_rtc", UINT32_MAX,
                                   0xff010000, 0x1000, 10, 1);

    tty = qdev_new(TYPE_GOLDFISH_TTY);
    qdev_prop_set_chr(tty, "chardev", serial_hd(0));
    sysbus_realize_and_unref(SYS_BUS_DEVICE(tty), &error_fatal);
    sysbus_mmio_map(SYS_BUS_DEVICE(tty), 0, 0xff002000);
    sysbus_connect_irq(SYS_BUS_DEVICE(tty), 0,
                       qdev_get_gpio_in(pic, 4));
    goldfish_legacy_bus_add_device(bus, "goldfish_tty", 0,
                                   0xff002000, 0x1000, 4, 1);

    fb = qdev_new(TYPE_GOLDFISH_LEGACY_FB);
    object_property_set_link(OBJECT(fb), "framebuffer-memory",
                             OBJECT(sysmem), &error_fatal);
    sysbus_realize_and_unref(SYS_BUS_DEVICE(fb), &error_fatal);
    sysbus_mmio_map(SYS_BUS_DEVICE(fb), 0, 0xff011000);
    sysbus_connect_irq(SYS_BUS_DEVICE(fb), 0,
                       qdev_get_gpio_in(pic, 11));
    goldfish_legacy_bus_add_device(bus, "goldfish_fb", 0,
                                   0xff011000, 0x1000, 11, 1);

    /*
     * Classic Goldfish exposes two fixed SD/MMC slot windows. Their IRQs are
     * assigned in init order by the legacy allocator: 12, then 13.
     */
    sdcard0 = blk_by_name("wear-sdcard");
    sdcard1 = blk_by_name("wear-sdcard2");

    mmc0 = qdev_new(TYPE_GOLDFISH_LEGACY_MMC);
    if (sdcard0) {
        qdev_prop_set_drive(mmc0, "drive", sdcard0);
    }
    sysbus_realize_and_unref(SYS_BUS_DEVICE(mmc0), &error_fatal);
    sysbus_mmio_map(SYS_BUS_DEVICE(mmc0), 0, 0xff005000);
    sysbus_connect_irq(SYS_BUS_DEVICE(mmc0), 0,
                       qdev_get_gpio_in(pic, 12));
    goldfish_legacy_bus_add_device(bus, "goldfish_mmc", 0,
                                   0xff005000, 0x1000, 12, 1);

    mmc1 = qdev_new(TYPE_GOLDFISH_LEGACY_MMC);
    if (sdcard1) {
        qdev_prop_set_drive(mmc1, "drive", sdcard1);
    }
    sysbus_realize_and_unref(SYS_BUS_DEVICE(mmc1), &error_fatal);
    sysbus_mmio_map(SYS_BUS_DEVICE(mmc1), 0, 0xff007000);
    sysbus_connect_irq(SYS_BUS_DEVICE(mmc1), 0,
                       qdev_get_gpio_in(pic, 13));
    goldfish_legacy_bus_add_device(bus, "goldfish_mmc", 1,
                                   0xff007000, 0x1000, 13, 1);

    events = qdev_new(TYPE_GOLDFISH_LEGACY_EVENTS);
    sysbus_realize_and_unref(SYS_BUS_DEVICE(events), &error_fatal);
    sysbus_mmio_map(SYS_BUS_DEVICE(events), 0, 0xff012000);
    sysbus_connect_irq(SYS_BUS_DEVICE(events), 0,
                       qdev_get_gpio_in(pic, 14));
    goldfish_legacy_bus_add_device(bus, "goldfish_events", 0,
                                   0xff012000, 0x1000, 14, 1);

    /*
     * The historical ARM board registers NAND with ID 0 and no IRQ line.
     * Its dynamic MMIO slot follows the events device at 0xff013000.
     */
    nand_system = blk_by_name("wear-system");
    nand_userdata = blk_by_name("wear-data");
    nand_cache = blk_by_name("wear-cache");
    if ((nand_system || nand_userdata || nand_cache) &&
        (!nand_system || !nand_userdata || !nand_cache)) {
        error_report("goldfish-wear API 20 NAND requires all three banks: "
                     "system, userdata, cache (in that order)");
        exit(1);
    }
    /* The NAND controller exists on the board even when no banks are attached. */
    nand = qdev_new(TYPE_GOLDFISH_LEGACY_NAND);
    if (nand_system) {
        qdev_prop_set_drive(nand, "system", nand_system);
        qdev_prop_set_drive(nand, "userdata", nand_userdata);
        qdev_prop_set_drive(nand, "cache", nand_cache);
    }
    sysbus_realize_and_unref(SYS_BUS_DEVICE(nand), &error_fatal);
    sysbus_mmio_map(SYS_BUS_DEVICE(nand), 0, 0xff013000);
    goldfish_legacy_bus_add_device(bus, "goldfish_nand", 0,
                                   0xff013000, 0x1000, 0, 0);

    /* qemu_pipe is a later classic-emulator device and follows NAND. */
    pipe = qdev_new(TYPE_GOLDFISH_LEGACY_PIPE);
    sysbus_realize_and_unref(SYS_BUS_DEVICE(pipe), &error_fatal);
    sysbus_mmio_map(SYS_BUS_DEVICE(pipe), 0, 0xff014000);
    sysbus_connect_irq(SYS_BUS_DEVICE(pipe), 0,
                       qdev_get_gpio_in(pic, 15));
    goldfish_legacy_bus_add_device(bus, "qemu_pipe", UINT32_MAX,
                                   0xff014000, 0x2000, 15, 1);

    /* Temporary legacy-board aperture for qtest; Ranchu uses 0x09020000/SPI 3. */
    battery = qdev_new(TYPE_GOLDFISH_RANCHU_BATTERY);
    sysbus_realize_and_unref(SYS_BUS_DEVICE(battery), &error_fatal);
    sysbus_mmio_map(SYS_BUS_DEVICE(battery), 0, 0xff015000);
    sysbus_connect_irq(SYS_BUS_DEVICE(battery), 0,
                       qdev_get_gpio_in(pic, 16));
    goldfish_legacy_bus_add_device(bus, "goldfish_battery", 0,
                                   0xff015000, 0x1000, 16, 1);

    sysbus_realize_and_unref(SYS_BUS_DEVICE(bus), &error_fatal);
    sysbus_mmio_map(SYS_BUS_DEVICE(bus), 0, 0xff001000);
    sysbus_connect_irq(SYS_BUS_DEVICE(bus), 0,
                       qdev_get_gpio_in(pic, 1));

    s->bootinfo.ram_size = machine->ram_size;
    s->bootinfo.board_id = 1441;
    arm_load_kernel(cpu, machine, &s->bootinfo);
}

static void goldfish_wear_machine_class_init(ObjectClass *oc, void *data)
{
    MachineClass *mc = MACHINE_CLASS(oc);
    mc->desc = "Legacy Android ARMv7 Goldfish board (WearCore bring-up)";
    mc->init = goldfish_wear_init;
    mc->default_cpu_type = ARM_CPU_TYPE_NAME("cortex-a8");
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

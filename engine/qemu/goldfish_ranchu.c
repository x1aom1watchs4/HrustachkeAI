/* SPDX-License-Identifier: GPL-2.0-or-later
 *
 * Android Ranchu AArch64 board for Wear OS 3 bring-up.
 *
 * This first board revision intentionally implements the core boot topology:
 * Cortex-A53, GICv2, PL011, Goldfish framebuffer/battery/events/pipe and the
 * 32 virtio-mmio transports. Audio and sync devices are not advertised until
 * their MMIO models exist. The board is a bring-up target, not a claim that
 * every Android Emulator service is already implemented.
 */
#include "qemu/osdep.h"
#include "qemu/bitops.h"
#include "qemu/units.h"
#include "qapi/error.h"
#include "qemu/error-report.h"
#include "hw/arm/boot.h"
#include "hw/arm/fdt.h"
#include "hw/boards.h"
#include "hw/char/pl011.h"
#include "hw/display/goldfish_legacy_fb.h"
#include "hw/input/goldfish_legacy_events.h"
#include "hw/intc/arm_gic.h"
#include "hw/irq.h"
#include "hw/misc/goldfish_legacy_pipe.h"
#include "hw/misc/goldfish_ranchu_battery.h"
#include "hw/sysbus.h"
#include "hw/qdev-properties.h"
#include "exec/address-spaces.h"
#include "system/device_tree.h"
#include "sysemu/sysemu.h"
#include "target/arm/cpu-qom.h"
#include "target/arm/cpu.h"
#include "target/arm/gtimer.h"

#define RANCHU_RAM_BASE       0x40000000ULL
#define RANCHU_GIC_DIST_BASE  0x08000000ULL
#define RANCHU_GIC_CPU_BASE   0x08010000ULL
#define RANCHU_GIC_SIZE       0x00010000ULL
#define RANCHU_UART_BASE      0x09000000ULL
#define RANCHU_FB_BASE        0x09010000ULL
#define RANCHU_BATTERY_BASE   0x09020000ULL
#define RANCHU_EVENTS_BASE    0x09040000ULL
#define RANCHU_VIRTIO_BASE    0x0A000000ULL
#define RANCHU_VIRTIO_STRIDE  0x00000200ULL
#define RANCHU_PIPE_BASE      0x0A010000ULL
#define RANCHU_VIRTIO_COUNT   32
#define RANCHU_GIC_NUM_IRQS   160

#define RANCHU_UART_IRQ       1
#define RANCHU_FB_IRQ         2
#define RANCHU_BATTERY_IRQ    3
#define RANCHU_EVENTS_IRQ     5
#define RANCHU_PIPE_IRQ       6
#define RANCHU_VIRTIO_IRQ     16

typedef struct GoldfishRanchuMachineState {
    MachineState parent;
    struct arm_boot_info bootinfo;
    void *fdt;
    int fdt_size;
} GoldfishRanchuMachineState;

static void ranchu_add_reg(void *fdt, const char *path,
                           uint64_t base, uint64_t size)
{
    qemu_fdt_setprop_sized_cells(fdt, path, "reg", 2, base, 2, size);
}

static void ranchu_create_fdt(GoldfishRanchuMachineState *s,
                              MachineState *machine, ARMCPU *cpu,
                              uint32_t gic_phandle)
{
    char *node;
    uint32_t clock_phandle = qemu_fdt_alloc_phandle(s->fdt);
    uint32_t ppi_flags = deposit32(GIC_FDT_IRQ_FLAGS_LEVEL_HI,
                                  GIC_FDT_IRQ_PPI_CPU_START,
                                  GIC_FDT_IRQ_PPI_CPU_WIDTH, 1);
    unsigned int i;

    qemu_fdt_setprop_string(s->fdt, "/", "compatible", "ranchu");
    qemu_fdt_setprop_string(s->fdt, "/", "model",
                            "Android Ranchu AArch64 virtual board");
    qemu_fdt_setprop_cell(s->fdt, "/", "#address-cells", 2);
    qemu_fdt_setprop_cell(s->fdt, "/", "#size-cells", 2);
    qemu_fdt_setprop_cell(s->fdt, "/", "interrupt-parent", gic_phandle);

    qemu_fdt_add_subnode(s->fdt, "/chosen");
    qemu_fdt_add_subnode(s->fdt, "/aliases");

    qemu_fdt_add_subnode(s->fdt, "/firmware");
    qemu_fdt_add_subnode(s->fdt, "/firmware/android");
    qemu_fdt_setprop_string(s->fdt, "/firmware/android",
                            "compatible", "android,firmware");
    qemu_fdt_setprop_string(s->fdt, "/firmware/android",
                            "hardware", "ranchu");

    qemu_fdt_add_subnode(s->fdt, "/memory@40000000");
    qemu_fdt_setprop_string(s->fdt, "/memory@40000000",
                            "device_type", "memory");
    ranchu_add_reg(s->fdt, "/memory@40000000",
                   RANCHU_RAM_BASE, machine->ram_size);

    qemu_fdt_add_subnode(s->fdt, "/cpus");
    qemu_fdt_setprop_cell(s->fdt, "/cpus", "#address-cells", 1);
    qemu_fdt_setprop_cell(s->fdt, "/cpus", "#size-cells", 0);
    qemu_fdt_add_subnode(s->fdt, "/cpus/cpu@0");
    qemu_fdt_setprop_string(s->fdt, "/cpus/cpu@0",
                            "device_type", "cpu");
    qemu_fdt_setprop_string(s->fdt, "/cpus/cpu@0", "compatible",
                            cpu->dtb_compatible ? cpu->dtb_compatible :
                                                  "arm,cortex-a53");
    qemu_fdt_setprop_cell(s->fdt, "/cpus/cpu@0", "reg", 0);

    qemu_fdt_add_subnode(s->fdt, "/apb-pclk");
    qemu_fdt_setprop_string(s->fdt, "/apb-pclk", "compatible", "fixed-clock");
    qemu_fdt_setprop_cell(s->fdt, "/apb-pclk", "#clock-cells", 0);
    qemu_fdt_setprop_cell(s->fdt, "/apb-pclk", "clock-frequency", 24000000);
    qemu_fdt_setprop_string(s->fdt, "/apb-pclk", "clock-output-names",
                            "clk24mhz");
    qemu_fdt_setprop_cell(s->fdt, "/apb-pclk", "phandle", clock_phandle);

    qemu_fdt_add_subnode(s->fdt, "/timer");
    qemu_fdt_setprop_string(s->fdt, "/timer", "compatible",
                            "arm,armv8-timer");
    qemu_fdt_setprop(s->fdt, "/timer", "always-on", NULL, 0);
    qemu_fdt_setprop_cells(s->fdt, "/timer", "interrupts",
                           GIC_FDT_IRQ_TYPE_PPI, 13, ppi_flags,
                           GIC_FDT_IRQ_TYPE_PPI, 14, ppi_flags,
                           GIC_FDT_IRQ_TYPE_PPI, 11, ppi_flags,
                           GIC_FDT_IRQ_TYPE_PPI, 10, ppi_flags);

    qemu_fdt_add_subnode(s->fdt, "/intc");
    {
        char gic_compat_0[] = "arm,cortex-a15-gic";
        char gic_compat_1[] = "arm,cortex-a9-gic";
        char *gic_compat[] = { gic_compat_0, gic_compat_1 };
        qemu_fdt_setprop_string_array(s->fdt, "/intc", "compatible",
                                      gic_compat, ARRAY_SIZE(gic_compat));
    }
    qemu_fdt_setprop(s->fdt, "/intc", "interrupt-controller", NULL, 0);
    qemu_fdt_setprop_cell(s->fdt, "/intc", "#interrupt-cells", 3);
    qemu_fdt_setprop_cell(s->fdt, "/intc", "#address-cells", 0);
    qemu_fdt_setprop_cell(s->fdt, "/intc", "phandle", gic_phandle);
    qemu_fdt_setprop_sized_cells(s->fdt, "/intc", "reg",
                                 2, RANCHU_GIC_DIST_BASE, 2, RANCHU_GIC_SIZE,
                                 2, RANCHU_GIC_CPU_BASE, 2, RANCHU_GIC_SIZE);

    qemu_fdt_add_subnode(s->fdt, "/pl011@9000000");
    {
        char uart_compat_0[] = "arm,pl011";
        char uart_compat_1[] = "arm,primecell";
        char clock_name_0[] = "uartclk";
        char clock_name_1[] = "apb_pclk";
        char *uart_compat[] = { uart_compat_0, uart_compat_1 };
        char *clock_names[] = { clock_name_0, clock_name_1 };
        qemu_fdt_setprop_string_array(s->fdt, "/pl011@9000000",
                                      "compatible", uart_compat,
                                      ARRAY_SIZE(uart_compat));
        qemu_fdt_setprop_string_array(s->fdt, "/pl011@9000000",
                                      "clock-names", clock_names,
                                      ARRAY_SIZE(clock_names));
    }
    ranchu_add_reg(s->fdt, "/pl011@9000000", RANCHU_UART_BASE, 0x1000);
    qemu_fdt_setprop_cells(s->fdt, "/pl011@9000000", "interrupts",
                           GIC_FDT_IRQ_TYPE_SPI, RANCHU_UART_IRQ,
                           GIC_FDT_IRQ_FLAGS_LEVEL_HI);
    qemu_fdt_setprop_cells(s->fdt, "/pl011@9000000", "clocks",
                           clock_phandle, clock_phandle);
    qemu_fdt_setprop_string(s->fdt, "/chosen", "stdout-path",
                            "/pl011@9000000");
    qemu_fdt_setprop_string(s->fdt, "/aliases", "serial0",
                            "/pl011@9000000");

    {
        char compat_0[] = "google,goldfish-fb";
        char compat_1[] = "generic,goldfish-fb";
        char *compat[] = { compat_0, compat_1 };
        qemu_fdt_add_subnode(s->fdt, "/goldfish_fb@9010000");
        qemu_fdt_setprop_string_array(s->fdt, "/goldfish_fb@9010000",
                                      "compatible", compat, ARRAY_SIZE(compat));
        ranchu_add_reg(s->fdt, "/goldfish_fb@9010000",
                       RANCHU_FB_BASE, 0x1000);
        qemu_fdt_setprop_cells(s->fdt, "/goldfish_fb@9010000", "interrupts",
                               GIC_FDT_IRQ_TYPE_SPI, RANCHU_FB_IRQ,
                               GIC_FDT_IRQ_FLAGS_LEVEL_HI);
    }
    {
        char compat_0[] = "google,goldfish-battery";
        char compat_1[] = "generic,goldfish-battery";
        char *compat[] = { compat_0, compat_1 };
        qemu_fdt_add_subnode(s->fdt, "/goldfish_battery@9020000");
        qemu_fdt_setprop_string_array(s->fdt, "/goldfish_battery@9020000",
                                      "compatible", compat, ARRAY_SIZE(compat));
        ranchu_add_reg(s->fdt, "/goldfish_battery@9020000",
                       RANCHU_BATTERY_BASE, 0x1000);
        qemu_fdt_setprop_cells(s->fdt, "/goldfish_battery@9020000",
                               "interrupts", GIC_FDT_IRQ_TYPE_SPI,
                               RANCHU_BATTERY_IRQ,
                               GIC_FDT_IRQ_FLAGS_LEVEL_HI);
    }
    {
        char compat_0[] = "google,goldfish-events-keypad";
        char compat_1[] = "generic,goldfish-events-keypad";
        char *compat[] = { compat_0, compat_1 };
        qemu_fdt_add_subnode(s->fdt, "/goldfish_events@9040000");
        qemu_fdt_setprop_string_array(s->fdt, "/goldfish_events@9040000",
                                      "compatible", compat, ARRAY_SIZE(compat));
        ranchu_add_reg(s->fdt, "/goldfish_events@9040000",
                       RANCHU_EVENTS_BASE, 0x1000);
        qemu_fdt_setprop_cells(s->fdt, "/goldfish_events@9040000",
                               "interrupts", GIC_FDT_IRQ_TYPE_SPI,
                               RANCHU_EVENTS_IRQ,
                               GIC_FDT_IRQ_FLAGS_LEVEL_HI);
    }
    {
        char compat_0[] = "google,android-pipe";
        char compat_1[] = "generic,android-pipe";
        char *compat[] = { compat_0, compat_1 };
        qemu_fdt_add_subnode(s->fdt, "/goldfish_pipe@a010000");
        qemu_fdt_setprop_string_array(s->fdt, "/goldfish_pipe@a010000",
                                      "compatible", compat, ARRAY_SIZE(compat));
        ranchu_add_reg(s->fdt, "/goldfish_pipe@a010000",
                       RANCHU_PIPE_BASE, 0x2000);
        qemu_fdt_setprop_cells(s->fdt, "/goldfish_pipe@a010000", "interrupts",
                               GIC_FDT_IRQ_TYPE_SPI, RANCHU_PIPE_IRQ,
                               GIC_FDT_IRQ_FLAGS_LEVEL_HI);
    }

    /*
     * Match AOSP Ranchu's FDT construction: the transports themselves are
     * instantiated in ascending address order in ranchu_init(), while their
     * DT nodes are emitted in reverse order so the final tree presents the
     * lowest MMIO address first.
     */
    for (i = RANCHU_VIRTIO_COUNT; i > 0; i--) {
        unsigned int slot = i - 1;
        uint64_t base = RANCHU_VIRTIO_BASE +
                        (uint64_t)slot * RANCHU_VIRTIO_STRIDE;
        unsigned int irq = RANCHU_VIRTIO_IRQ + slot;
        node = g_strdup_printf("/virtio_mmio@%" PRIx64, base);
        qemu_fdt_add_subnode(s->fdt, node);
        qemu_fdt_setprop_string(s->fdt, node, "compatible", "virtio,mmio");
        ranchu_add_reg(s->fdt, node, base, RANCHU_VIRTIO_STRIDE);
        qemu_fdt_setprop_cells(s->fdt, node, "interrupts",
                               GIC_FDT_IRQ_TYPE_SPI, irq,
                               GIC_FDT_IRQ_FLAGS_EDGE_LO_HI);
        qemu_fdt_setprop(s->fdt, node, "dma-coherent", NULL, 0);
        g_free(node);
    }
}

static void *ranchu_get_dtb(const struct arm_boot_info *info, int *size)
{
    const GoldfishRanchuMachineState *s =
        container_of(info, GoldfishRanchuMachineState, bootinfo);
    void *copy = g_malloc(s->fdt_size);

    memcpy(copy, s->fdt, s->fdt_size);
    *size = s->fdt_size;
    return copy;
}

static void ranchu_init(MachineState *machine)
{
    GoldfishRanchuMachineState *s = (GoldfishRanchuMachineState *)machine;
    MemoryRegion *sysmem = get_system_memory();
    Object *cpuobj;
    ARMCPU *cpu;
    DeviceState *gic;
    DeviceState *uart;
    DeviceState *fb;
    DeviceState *battery;
    DeviceState *events;
    DeviceState *pipe;
    qemu_irq irq;
    uint32_t gic_phandle;
    unsigned int i;

    if (machine->smp.cpus != 1 || machine->smp.max_cpus != 1) {
        error_report("ranchu currently supports exactly one AArch64 CPU");
        exit(1);
    }
    if (machine->ram_size == 0 ||
        machine->ram_size > (2 * GiB)) {
        error_report("ranchu RAM must be between 1 byte and 2 GiB");
        exit(1);
    }

    memory_region_add_subregion(sysmem, RANCHU_RAM_BASE, machine->ram);

    cpuobj = object_new(machine->cpu_type);
    object_property_set_link(cpuobj, "memory", OBJECT(sysmem), &error_abort);
    CPU(cpuobj)->cpu_index = 0;
    qdev_realize(DEVICE(cpuobj), NULL, &error_fatal);
    cpu = ARM_CPU(cpuobj);

    gic = qdev_new(gic_class_name());
    qdev_prop_set_uint32(gic, "revision", 2);
    qdev_prop_set_uint32(gic, "num-cpu", 1);
    qdev_prop_set_uint32(gic, "num-irq", RANCHU_GIC_NUM_IRQS);
    sysbus_realize_and_unref(SYS_BUS_DEVICE(gic), &error_fatal);
    sysbus_mmio_map(SYS_BUS_DEVICE(gic), 0, RANCHU_GIC_DIST_BASE);
    sysbus_mmio_map(SYS_BUS_DEVICE(gic), 1, RANCHU_GIC_CPU_BASE);

    qdev_connect_gpio_out(DEVICE(cpu), GTIMER_PHYS,
                          qdev_get_gpio_in(gic, 128 + 30));
    qdev_connect_gpio_out(DEVICE(cpu), GTIMER_VIRT,
                          qdev_get_gpio_in(gic, 128 + 27));
    qdev_connect_gpio_out(DEVICE(cpu), GTIMER_HYP,
                          qdev_get_gpio_in(gic, 128 + 26));
    qdev_connect_gpio_out(DEVICE(cpu), GTIMER_SEC,
                          qdev_get_gpio_in(gic, 128 + 29));
    sysbus_connect_irq(SYS_BUS_DEVICE(gic), 0,
                       qdev_get_gpio_in(DEVICE(cpu), ARM_CPU_IRQ));
    sysbus_connect_irq(SYS_BUS_DEVICE(gic), 1,
                       qdev_get_gpio_in(DEVICE(cpu), ARM_CPU_FIQ));
    sysbus_connect_irq(SYS_BUS_DEVICE(gic), 2,
                       qdev_get_gpio_in(DEVICE(cpu), ARM_CPU_VIRQ));
    sysbus_connect_irq(SYS_BUS_DEVICE(gic), 3,
                       qdev_get_gpio_in(DEVICE(cpu), ARM_CPU_VFIQ));

    uart = qdev_new(TYPE_PL011);
    qdev_prop_set_chr(uart, "chardev", serial_hd(0));
    sysbus_realize_and_unref(SYS_BUS_DEVICE(uart), &error_fatal);
    sysbus_mmio_map(SYS_BUS_DEVICE(uart), 0, RANCHU_UART_BASE);
    sysbus_connect_irq(SYS_BUS_DEVICE(uart), 0,
                       qdev_get_gpio_in(gic, RANCHU_UART_IRQ));

    fb = qdev_new(TYPE_GOLDFISH_LEGACY_FB);
    object_property_set_link(OBJECT(fb), "framebuffer-memory",
                             OBJECT(sysmem), &error_fatal);
    sysbus_realize_and_unref(SYS_BUS_DEVICE(fb), &error_fatal);
    sysbus_mmio_map(SYS_BUS_DEVICE(fb), 0, RANCHU_FB_BASE);
    sysbus_connect_irq(SYS_BUS_DEVICE(fb), 0,
                       qdev_get_gpio_in(gic, RANCHU_FB_IRQ));

    battery = qdev_new(TYPE_GOLDFISH_RANCHU_BATTERY);
    sysbus_realize_and_unref(SYS_BUS_DEVICE(battery), &error_fatal);
    sysbus_mmio_map(SYS_BUS_DEVICE(battery), 0, RANCHU_BATTERY_BASE);
    sysbus_connect_irq(SYS_BUS_DEVICE(battery), 0,
                       qdev_get_gpio_in(gic, RANCHU_BATTERY_IRQ));

    events = qdev_new(TYPE_GOLDFISH_LEGACY_EVENTS);
    sysbus_realize_and_unref(SYS_BUS_DEVICE(events), &error_fatal);
    sysbus_mmio_map(SYS_BUS_DEVICE(events), 0, RANCHU_EVENTS_BASE);
    sysbus_connect_irq(SYS_BUS_DEVICE(events), 0,
                       qdev_get_gpio_in(gic, RANCHU_EVENTS_IRQ));

    pipe = qdev_new(TYPE_GOLDFISH_LEGACY_PIPE);
    sysbus_realize_and_unref(SYS_BUS_DEVICE(pipe), &error_fatal);
    sysbus_mmio_map(SYS_BUS_DEVICE(pipe), 0, RANCHU_PIPE_BASE);
    sysbus_connect_irq(SYS_BUS_DEVICE(pipe), 0,
                       qdev_get_gpio_in(gic, RANCHU_PIPE_IRQ));

    for (i = 0; i < RANCHU_VIRTIO_COUNT; i++) {
        irq = qdev_get_gpio_in(gic, RANCHU_VIRTIO_IRQ + i);
        sysbus_create_simple("virtio-mmio",
                             RANCHU_VIRTIO_BASE +
                             (uint64_t)i * RANCHU_VIRTIO_STRIDE, irq);
    }

    s->fdt = create_device_tree(&s->fdt_size);
    if (!s->fdt) {
        error_report("ranchu: unable to allocate device tree");
        exit(1);
    }
    gic_phandle = qemu_fdt_alloc_phandle(s->fdt);
    ranchu_create_fdt(s, machine, cpu, gic_phandle);

    s->bootinfo.ram_size = machine->ram_size;
    s->bootinfo.board_id = -1;
    s->bootinfo.loader_start = RANCHU_RAM_BASE;
    s->bootinfo.get_dtb = ranchu_get_dtb;
    arm_load_kernel(cpu, machine, &s->bootinfo);
}

static void ranchu_machine_class_init(ObjectClass *oc, void *data)
{
    MachineClass *mc = MACHINE_CLASS(oc);

    mc->desc = "Android AArch64 Ranchu board (Wear OS bring-up)";
    mc->init = ranchu_init;
    mc->default_cpu_type = ARM_CPU_TYPE_NAME("cortex-a53");
    mc->default_ram_size = 512 * MiB;
    mc->max_cpus = 1;
    mc->default_ram_id = "goldfish-ranchu.ram";
}

static const TypeInfo ranchu_machine_type = {
    .name = MACHINE_TYPE_NAME("ranchu"),
    .parent = TYPE_MACHINE,
    .instance_size = sizeof(GoldfishRanchuMachineState),
    .class_init = ranchu_machine_class_init,
};

static void ranchu_machine_register_types(void)
{
    type_register_static(&ranchu_machine_type);
}
type_init(ranchu_machine_register_types)

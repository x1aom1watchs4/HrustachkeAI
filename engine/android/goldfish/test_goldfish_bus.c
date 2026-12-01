#include "goldfish_bus.h"

#include <assert.h>
#include <stdio.h>
#include <string.h>

int main(void)
{
    gf_device_bus bus;
    gf_bus_device tty = {
        .name = "goldfish_tty", .id = 0u, .size = 0x1000u,
        .base = 0u, .irq = 4u, .irq_count = 1u
    };
    gf_bus_device fb = {
        .name = "goldfish_fb", .id = 0u, .size = 0x1000u,
        .base = 0u, .irq = 0u, .irq_count = 1u
    };
    gf_bus_device bad = {
        .name = "too_large", .id = 0u, .size = 0x800000u,
        .base = 0u, .irq = 0u, .irq_count = 1u
    };
    gf_bus_device collision = {
        .name = "collision", .id = 0u, .size = 0x100u,
        .base = 0xff010800u, .irq = 0u, .irq_count = 0u
    };
    gf_device_bus gap_bus;
    gf_bus_device reserved = {
        .name = "reserved", .id = 0u, .size = 0x1000u,
        .base = 0xff013000u, .irq = 0u, .irq_count = 0u
    };
    gf_bus_device spanning = {
        .name = "spanning", .id = 0u, .size = 0x4000u,
        .base = 0u, .irq = 0u, .irq_count = 0u
    };

    assert(gf_bus_init(&bus, 0xff010000u, 0x7f0000u, 10u, 32u));
    assert(gf_bus_add_device(&bus, &tty));
    assert(gf_bus_add_device(&bus, &fb));
    assert(tty.base == 0xff010000u);
    assert(fb.base == 0xff011000u);
    assert(fb.irq == 10u);
    assert(!gf_bus_add_device(&bus, &bad));
    assert(!gf_bus_add_device(&bus, &collision));

    gf_bus_write(&bus, GF_BUS_REG_OP, GF_BUS_OP_INIT);
    assert(bus.irq_asserted);
    assert(gf_bus_read(&bus, GF_BUS_REG_OP) == GF_BUS_OP_ADD_DEVICE);
    assert(strcmp(gf_bus_current_name(&bus), "goldfish_tty") == 0);
    assert(gf_bus_read(&bus, GF_BUS_REG_NAME_LEN) == strlen("goldfish_tty"));
    assert(gf_bus_read(&bus, GF_BUS_REG_ID) == 0u);
    assert(gf_bus_read(&bus, GF_BUS_REG_IO_BASE) == 0xff010000u);
    assert(gf_bus_read(&bus, GF_BUS_REG_IO_SIZE) == 0x1000u);
    assert(gf_bus_read(&bus, GF_BUS_REG_IRQ) == 4u);
    assert(gf_bus_read(&bus, GF_BUS_REG_IRQ_COUNT) == 1u);

    assert(gf_bus_read(&bus, GF_BUS_REG_OP) == GF_BUS_OP_ADD_DEVICE);
    assert(strcmp(gf_bus_current_name(&bus), "goldfish_fb") == 0);
    assert(gf_bus_read(&bus, GF_BUS_REG_IO_BASE) == 0xff011000u);
    assert(gf_bus_read(&bus, GF_BUS_REG_IRQ) == 10u);

    assert(gf_bus_read(&bus, GF_BUS_REG_OP) == GF_BUS_OP_DONE);
    assert(!bus.irq_asserted);
    assert(gf_bus_current_name(&bus) == NULL);

    gf_bus_write(&bus, GF_BUS_REG_NAME_ADDR_HIGH, 0x12345678u);
    assert(gf_bus_name_address_high(&bus) == 0x1234567800000000ULL);
    gf_bus_write(&bus, GF_BUS_REG_GET_NAME, 0x9abcdef0u);
    assert(gf_bus_name_copy_address(&bus) == 0x123456789abcdef0ULL);

    gf_bus_write(&bus, GF_BUS_REG_OP, GF_BUS_OP_INIT);
    assert(gf_bus_read(&bus, GF_BUS_REG_OP) == GF_BUS_OP_ADD_DEVICE);
    assert(strcmp(gf_bus_current_name(&bus), "goldfish_tty") == 0);

    assert(gf_bus_init(&gap_bus, 0xff010000u, 0x7f0000u, 10u, 32u));
    assert(gf_bus_add_device(&gap_bus, &reserved));
    assert(gf_bus_add_device(&gap_bus, &spanning));
    assert(spanning.base == 0xff014000u);

    puts("PASS: Goldfish device bus enumeration and MMIO allocation tests");
    return 0;
}

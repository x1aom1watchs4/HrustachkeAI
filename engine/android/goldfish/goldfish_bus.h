#ifndef WEARCORE_GOLDFISH_BUS_H
#define WEARCORE_GOLDFISH_BUS_H

#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>

enum {
    GF_BUS_REG_OP = 0x00,
    GF_BUS_REG_GET_NAME = 0x04,
    GF_BUS_REG_NAME_LEN = 0x08,
    GF_BUS_REG_ID = 0x0c,
    GF_BUS_REG_IO_BASE = 0x10,
    GF_BUS_REG_IO_SIZE = 0x14,
    GF_BUS_REG_IRQ = 0x18,
    GF_BUS_REG_IRQ_COUNT = 0x1c,
    GF_BUS_REG_NAME_ADDR_HIGH = 0x20
};

enum {
    GF_BUS_OP_INIT = 0,
    GF_BUS_OP_DONE = 0,
    GF_BUS_OP_REMOVE_DEVICE = 4,
    GF_BUS_OP_ADD_DEVICE = 8,
    GF_BUS_MAX_DEVICES = 32
};

typedef struct gf_bus_device {
    const char *name;
    uint32_t id;
    uint32_t base;
    uint32_t size;
    uint32_t irq;
    uint32_t irq_count;
    bool reported;
} gf_bus_device;

typedef struct gf_device_bus {
    gf_bus_device *devices[GF_BUS_MAX_DEVICES];
    size_t device_count;
    size_t current_index;
    uint32_t next_base;
    uint32_t end_base;
    uint32_t next_irq;
    uint32_t irq_limit;
    uint64_t name_address_high;
    uint64_t name_copy_address;
    bool irq_asserted;
} gf_device_bus;

bool gf_bus_init(gf_device_bus *bus, uint32_t device_base,
                 uint32_t device_size, uint32_t first_irq,
                 uint32_t irq_limit);
bool gf_bus_add_device(gf_device_bus *bus, gf_bus_device *device);
uint32_t gf_bus_read(gf_device_bus *bus, uint32_t offset);
void gf_bus_write(gf_device_bus *bus, uint32_t offset, uint32_t value);
const char *gf_bus_current_name(const gf_device_bus *bus);
uint64_t gf_bus_name_address_high(const gf_device_bus *bus);
uint64_t gf_bus_name_copy_address(const gf_device_bus *bus);

#endif

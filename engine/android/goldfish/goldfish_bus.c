#include "goldfish_bus.h"

#include <string.h>

static bool gf_bus_ranges_overlap(uint32_t a_base, uint32_t a_size,
                                  uint32_t b_base, uint32_t b_size)
{
    const uint64_t a_end = (uint64_t)a_base + a_size;
    const uint64_t b_end = (uint64_t)b_base + b_size;

    return (uint64_t)a_base < b_end && (uint64_t)b_base < a_end;
}

static bool gf_bus_find_free_base(const gf_device_bus *bus,
                                  uint32_t size, uint32_t *base_out)
{
    uint64_t candidate = bus->next_base;

    while (candidate + size <= bus->end_base) {
        size_t i;
        bool moved = false;

        for (i = 0u; i < bus->device_count; i++) {
            const gf_bus_device *existing = bus->devices[i];
            if (gf_bus_ranges_overlap((uint32_t)candidate, size,
                                      existing->base, existing->size)) {
                candidate = (uint64_t)existing->base + existing->size;
                moved = true;
                break;
            }
        }
        if (!moved) {
            *base_out = (uint32_t)candidate;
            return true;
        }
    }

    return false;
}

bool gf_bus_init(gf_device_bus *bus, uint32_t device_base,
                 uint32_t device_size, uint32_t first_irq,
                 uint32_t irq_limit)
{
    if (bus == NULL || device_size == 0u || first_irq >= irq_limit) {
        return false;
    }

    memset(bus, 0, sizeof(*bus));
    bus->next_base = device_base;
    if (device_size > UINT32_MAX - device_base) {
        return false;
    }
    bus->end_base = device_base + device_size;
    bus->next_irq = first_irq;
    bus->irq_limit = irq_limit;
    bus->current_index = SIZE_MAX;
    return true;
}

bool gf_bus_add_device(gf_device_bus *bus, gf_bus_device *device)
{
    uint32_t base;
    uint32_t irq;
    size_t i;

    if (bus == NULL || device == NULL || device->name == NULL ||
        device->size == 0u || bus->device_count >= GF_BUS_MAX_DEVICES) {
        return false;
    }

    base = device->base;
    if (base == 0u) {
        if (!gf_bus_find_free_base(bus, device->size, &base)) {
            return false;
        }
    }
    if (base < bus->next_base || base > bus->end_base ||
        device->size > bus->end_base - base) {
        return false;
    }
    for (i = 0u; i < bus->device_count; i++) {
        const gf_bus_device *existing = bus->devices[i];
        if (gf_bus_ranges_overlap(base, device->size,
                                  existing->base, existing->size)) {
            return false;
        }
    }

    irq = device->irq;
    if (irq == 0u && device->irq_count > 0u) {
        if (bus->next_irq > bus->irq_limit ||
            device->irq_count > bus->irq_limit - bus->next_irq) {
            return false;
        }
        irq = bus->next_irq;
    }
    if (device->irq_count > 0u &&
        (irq >= bus->irq_limit ||
         device->irq_count > bus->irq_limit - irq)) {
        return false;
    }

    device->base = base;
    device->irq = irq;
    device->reported = false;
    bus->devices[bus->device_count++] = device;

    if (base == bus->next_base) {
        bus->next_base += device->size;
    }
    if (device->irq_count > 0u && irq == bus->next_irq) {
        bus->next_irq += device->irq_count;
    }
    return true;
}

static gf_bus_device *gf_bus_current(gf_device_bus *bus)
{
    if (bus == NULL || bus->current_index >= bus->device_count) {
        return NULL;
    }
    return bus->devices[bus->current_index];
}

uint32_t gf_bus_read(gf_device_bus *bus, uint32_t offset)
{
    gf_bus_device *device;

    if (bus == NULL) {
        return 0u;
    }

    if (offset == GF_BUS_REG_OP) {
        device = gf_bus_current(bus);
        if (device != NULL) {
            device->reported = true;
            bus->current_index++;
        } else {
            bus->current_index = 0u;
        }
        while (bus->current_index < bus->device_count &&
               bus->devices[bus->current_index]->reported) {
            bus->current_index++;
        }
        if (bus->current_index < bus->device_count) {
            return GF_BUS_OP_ADD_DEVICE;
        }
        bus->irq_asserted = false;
        return GF_BUS_OP_DONE;
    }

    device = gf_bus_current(bus);
    if (device == NULL) {
        return 0u;
    }

    switch (offset) {
    case GF_BUS_REG_NAME_LEN:
        return (uint32_t)strlen(device->name);
    case GF_BUS_REG_ID:
        return device->id;
    case GF_BUS_REG_IO_BASE:
        return device->base;
    case GF_BUS_REG_IO_SIZE:
        return device->size;
    case GF_BUS_REG_IRQ:
        return device->irq;
    case GF_BUS_REG_IRQ_COUNT:
        return device->irq_count;
    default:
        return 0u;
    }
}

void gf_bus_write(gf_device_bus *bus, uint32_t offset, uint32_t value)
{
    size_t i;

    if (bus == NULL) {
        return;
    }

    switch (offset) {
    case GF_BUS_REG_OP:
        if (value == GF_BUS_OP_INIT) {
            for (i = 0u; i < bus->device_count; i++) {
                bus->devices[i]->reported = false;
            }
            bus->current_index = SIZE_MAX;
            bus->irq_asserted = bus->device_count > 0u;
        }
        break;
    case GF_BUS_REG_NAME_ADDR_HIGH:
        bus->name_address_high = (uint64_t)value << 32;
        break;
    case GF_BUS_REG_GET_NAME:
        bus->name_copy_address = bus->name_address_high | value;
        break;
    default:
        break;
    }
}

const char *gf_bus_current_name(const gf_device_bus *bus)
{
    if (bus == NULL || bus->current_index >= bus->device_count) {
        return NULL;
    }
    return bus->devices[bus->current_index]->name;
}

uint64_t gf_bus_name_address_high(const gf_device_bus *bus)
{
    return bus == NULL ? 0u : bus->name_address_high;
}

uint64_t gf_bus_name_copy_address(const gf_device_bus *bus)
{
    return bus == NULL ? 0u : bus->name_copy_address;
}

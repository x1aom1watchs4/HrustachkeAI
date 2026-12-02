/* SPDX-License-Identifier: GPL-2.0-or-later
 *
 * Legacy Android Goldfish RGB565 framebuffer.
 */
#include "qemu/osdep.h"
#include "hw/irq.h"
#include "hw/sysbus.h"
#include "hw/qdev-properties.h"
#include "exec/address-spaces.h"
#include "migration/vmstate.h"
#include "qemu/timer.h"
#include "qemu/log.h"
#include "ui/console.h"
#include "ui/pixel_ops.h"
#include "hw/display/goldfish_legacy_fb.h"
#include "wearcore_framebuffer.h"
#include <fcntl.h>
#include <sys/mman.h>
#include <sys/stat.h>
#include <unistd.h>

#define GF_FB_WIDTH 320
#define GF_FB_HEIGHT 320
#define GF_FB_PHYS_WIDTH_MM 32
#define GF_FB_PHYS_HEIGHT_MM 32
#define GF_FB_REFRESH_NS (NANOSECONDS_PER_SECOND / 30)
#define GF_FB_MAX_BYTES (4 * 1024 * 1024)

enum {
    REG_GET_WIDTH = 0x00,
    REG_GET_HEIGHT = 0x04,
    REG_INT_STATUS = 0x08,
    REG_INT_ENABLE = 0x0c,
    REG_SET_BASE = 0x10,
    REG_SET_ROTATION = 0x14,
    REG_SET_BLANK = 0x18,
    REG_GET_PHYS_WIDTH = 0x1c,
    REG_GET_PHYS_HEIGHT = 0x20,
    REG_GET_FORMAT = 0x24,
    INT_VSYNC = 1,
    INT_BASE_FLUSHED = 2,
};

struct GoldfishLegacyFBState {
    SysBusDevice parent_obj;
    MemoryRegion iomem;
    MemoryRegion *fbmem;
    QemuConsole *con;
    QEMUTimer *refresh_timer;
    qemu_irq irq;
    uint32_t width;
    uint32_t height;
    uint32_t physical_width_mm;
    uint32_t physical_height_mm;
    uint32_t framebuffer_base;
    uint32_t rotation;
    uint32_t interrupt_status;
    uint32_t interrupt_enable;
    bool blank;
    bool base_pending;
    bool invalidate;
};

/* Shared-memory display handoff to the parent iOS application. */
static int wearcore_fb_shared_fd = -1;
static WCFBSharedHeader *wearcore_fb_shared;
static size_t wearcore_fb_shared_size;
static bool wearcore_fb_shared_attempted;

static bool goldfish_fb_open_shared(void)
{
    const char *path = getenv("WEARCORE_FB_PATH");
    struct stat file_info;
    void *mapping;

    if (wearcore_fb_shared_attempted) {
        return wearcore_fb_shared != NULL;
    }
    wearcore_fb_shared_attempted = true;

    if (!path || !path[0]) {
        return false;
    }
    wearcore_fb_shared_fd = open(path, O_RDWR);
    if (wearcore_fb_shared_fd < 0) {
        qemu_log_mask(LOG_GUEST_ERROR,
                      "goldfish-fb: cannot open shared framebuffer file %s: %s\n",
                      path, strerror(errno));
        return false;
    }
    if (fstat(wearcore_fb_shared_fd, &file_info) != 0 ||
        file_info.st_size < (off_t)(WEARCORE_FB_HEADER_SIZE + WEARCORE_FB_CAPACITY)) {
        qemu_log_mask(LOG_GUEST_ERROR,
                      "goldfish-fb: shared framebuffer file has an invalid size\n");
        close(wearcore_fb_shared_fd);
        wearcore_fb_shared_fd = -1;
        return false;
    }

    wearcore_fb_shared_size = (size_t)file_info.st_size;
    mapping = mmap(NULL, wearcore_fb_shared_size, PROT_READ | PROT_WRITE,
                   MAP_SHARED, wearcore_fb_shared_fd, 0);
    if (mapping == MAP_FAILED) {
        qemu_log_mask(LOG_GUEST_ERROR,
                      "goldfish-fb: cannot map shared framebuffer: %s\n",
                      strerror(errno));
        close(wearcore_fb_shared_fd);
        wearcore_fb_shared_fd = -1;
        return false;
    }

    wearcore_fb_shared = mapping;
    return true;
}

static void goldfish_fb_publish_shared(DisplaySurface *surface,
                                       uint32_t width,
                                       uint32_t height)
{
    uint32_t stride;
    uint64_t byte_count;
    uint64_t sequence;

    if (!goldfish_fb_open_shared() || !surface || !wearcore_fb_shared) {
        return;
    }

    stride = surface_stride(surface);
    byte_count = (uint64_t)stride * height;
    if (stride < width * 4U || byte_count > WEARCORE_FB_CAPACITY ||
        byte_count > wearcore_fb_shared_size - WEARCORE_FB_HEADER_SIZE) {
        qemu_log_mask(LOG_GUEST_ERROR,
                      "goldfish-fb: shared framebuffer dimensions exceed capacity\n");
        return;
    }

    sequence = __atomic_load_n(&wearcore_fb_shared->sequence, __ATOMIC_RELAXED);
    if (sequence & 1U) {
        sequence++;
    }
    __atomic_store_n(&wearcore_fb_shared->sequence, sequence + 1U, __ATOMIC_RELEASE);

    wearcore_fb_shared->magic = WEARCORE_FB_MAGIC;
    wearcore_fb_shared->width = width;
    wearcore_fb_shared->height = height;
    wearcore_fb_shared->stride = stride;
    wearcore_fb_shared->pixel_format = WEARCORE_FB_PIXEL_FORMAT_BGRA8888;
    wearcore_fb_shared->reserved = 0;
    memcpy((uint8_t *)wearcore_fb_shared + WEARCORE_FB_HEADER_SIZE,
           surface_data(surface), (size_t)byte_count);

    __atomic_thread_fence(__ATOMIC_RELEASE);
    __atomic_store_n(&wearcore_fb_shared->sequence, sequence + 2U, __ATOMIC_RELEASE);
}

static void goldfish_fb_update_irq(GoldfishLegacyFBState *s)
{
    qemu_set_irq(s->irq,
                 (s->interrupt_status & s->interrupt_enable) != 0);
}

static uint64_t goldfish_fb_read(void *opaque, hwaddr offset, unsigned size)
{
    GoldfishLegacyFBState *s = opaque;

    switch (offset) {
    case REG_GET_WIDTH:
        return s->width;
    case REG_GET_HEIGHT:
        return s->height;
    case REG_INT_STATUS: {
        uint32_t status = s->interrupt_status;
        s->interrupt_status = 0;
        goldfish_fb_update_irq(s);
        return status;
    }
    case REG_INT_ENABLE:
        return s->interrupt_enable;
    case REG_SET_BASE:
        return s->framebuffer_base;
    case REG_SET_ROTATION:
        return s->rotation;
    case REG_SET_BLANK:
        return s->blank;
    case REG_GET_PHYS_WIDTH:
        return s->physical_width_mm;
    case REG_GET_PHYS_HEIGHT:
        return s->physical_height_mm;
    case REG_GET_FORMAT:
        return 0x04; /* HAL_PIXEL_FORMAT_RGB_565 */
    default:
        qemu_log_mask(LOG_GUEST_ERROR,
                      "goldfish-fb: bad read at 0x%" HWADDR_PRIx "\n",
                      offset);
        return 0;
    }
}

static void goldfish_fb_write(void *opaque, hwaddr offset,
                              uint64_t value, unsigned size)
{
    GoldfishLegacyFBState *s = opaque;

    switch (offset) {
    case REG_INT_ENABLE:
        s->interrupt_enable = value & (INT_VSYNC | INT_BASE_FLUSHED);
        goldfish_fb_update_irq(s);
        break;
    case REG_SET_BASE:
        s->framebuffer_base = value;
        s->base_pending = true;
        s->invalidate = true;
        break;
    case REG_SET_ROTATION:
        s->rotation = value & 3;
        s->invalidate = true;
        break;
    case REG_SET_BLANK:
        s->blank = value != 0;
        s->invalidate = true;
        break;
    default:
        qemu_log_mask(LOG_GUEST_ERROR,
                      "goldfish-fb: bad write at 0x%" HWADDR_PRIx "\n",
                      offset);
        break;
    }
}

static const MemoryRegionOps goldfish_fb_ops = {
    .read = goldfish_fb_read,
    .write = goldfish_fb_write,
    .endianness = DEVICE_NATIVE_ENDIAN,
    .valid = { .min_access_size = 4, .max_access_size = 4 },
    .impl = { .min_access_size = 4, .max_access_size = 4 },
};

static void goldfish_fb_gfx_update(void *opaque)
{
    GoldfishLegacyFBState *s = opaque;
    DisplaySurface *surface;
    uint8_t *source;
    uint8_t *dest;
    size_t bytes;
    uint32_t x, y;
    uint32_t out_width, out_height;
    int stride;

    if (s->blank || s->framebuffer_base == 0) {
        return;
    }
    if (s->width == 0 || s->height == 0 ||
        s->width > 2048 || s->height > 2048) {
        return;
    }
    if ((size_t)s->width > SIZE_MAX / (size_t)s->height / 2) {
        return;
    }
    bytes = (size_t)s->width * (size_t)s->height * 2;
    if (bytes > GF_FB_MAX_BYTES) {
        qemu_log_mask(LOG_GUEST_ERROR,
                      "goldfish-fb: framebuffer exceeds 4 MiB limit\n");
        return;
    }

    source = g_malloc(bytes);
    if (address_space_read(&address_space_memory, s->framebuffer_base,
                           MEMTXATTRS_UNSPECIFIED, source, bytes) != MEMTX_OK) {
        g_free(source);
        qemu_log_mask(LOG_GUEST_ERROR,
                      "goldfish-fb: cannot read guest framebuffer at 0x%08x\n",
                      s->framebuffer_base);
        return;
    }

    out_width = (s->rotation & 1) ? s->height : s->width;
    out_height = (s->rotation & 1) ? s->width : s->height;
    if (surface_width(qemu_console_surface(s->con)) != out_width ||
        surface_height(qemu_console_surface(s->con)) != out_height ||
        s->invalidate) {
        qemu_console_resize(s->con, out_width, out_height);
    }
    surface = qemu_console_surface(s->con);
    dest = surface_data(surface);
    stride = surface_stride(surface);

    for (y = 0; y < s->height; y++) {
        for (x = 0; x < s->width; x++) {
            uint16_t pixel = lduw_le_p((uint16_t *)(source +
                                      ((size_t)y * s->width + x) * 2));
            unsigned int red = ((pixel >> 11) & 0x1f) * 255 / 31;
            unsigned int green = ((pixel >> 5) & 0x3f) * 255 / 63;
            unsigned int blue = (pixel & 0x1f) * 255 / 31;
            /* Export opaque BGRA8888 for the Swift/CoreGraphics consumer. */
            uint32_t color = rgb_to_pixel32(red, green, blue) | 0xff000000U;
            uint32_t dx, dy;

            switch (s->rotation) {
            case 1:
                dx = s->height - 1 - y;
                dy = x;
                break;
            case 2:
                dx = s->width - 1 - x;
                dy = s->height - 1 - y;
                break;
            case 3:
                dx = y;
                dy = s->width - 1 - x;
                break;
            default:
                dx = x;
                dy = y;
                break;
            }
            memcpy(dest + (size_t)dy * stride + (size_t)dx * 4,
                   &color, sizeof(color));
        }
    }

    dpy_gfx_update(s->con, 0, 0, out_width, out_height);
    goldfish_fb_publish_shared(surface, out_width, out_height);
    g_free(source);

    if (s->base_pending) {
        s->interrupt_status |= INT_BASE_FLUSHED;
        s->base_pending = false;
    }
    goldfish_fb_update_irq(s);
    s->invalidate = false;
}

static void goldfish_fb_invalidate(void *opaque)
{
    GoldfishLegacyFBState *s = opaque;
    s->invalidate = true;
}

static const GraphicHwOps goldfish_fb_gfx_ops = {
    .invalidate = goldfish_fb_invalidate,
    .gfx_update = goldfish_fb_gfx_update,
};

static void goldfish_fb_refresh(void *opaque)
{
    GoldfishLegacyFBState *s = opaque;

    graphic_hw_update(s->con);
    s->interrupt_status |= INT_VSYNC;
    goldfish_fb_update_irq(s);
    timer_mod(s->refresh_timer,
              qemu_clock_get_ns(QEMU_CLOCK_VIRTUAL) + GF_FB_REFRESH_NS);
}

static void goldfish_fb_reset(DeviceState *dev)
{
    GoldfishLegacyFBState *s = GOLDFISH_LEGACY_FB(dev);

    s->framebuffer_base = 0;
    s->rotation = 0;
    s->interrupt_status = 0;
    s->interrupt_enable = 0;
    s->blank = false;
    s->base_pending = false;
    s->invalidate = true;
    goldfish_fb_update_irq(s);
}

static const VMStateDescription vmstate_goldfish_fb = {
    .name = TYPE_GOLDFISH_LEGACY_FB,
    .version_id = 1,
    .minimum_version_id = 1,
    .fields = (const VMStateField[]) {
        VMSTATE_UINT32(framebuffer_base, GoldfishLegacyFBState),
        VMSTATE_UINT32(rotation, GoldfishLegacyFBState),
        VMSTATE_UINT32(interrupt_status, GoldfishLegacyFBState),
        VMSTATE_UINT32(interrupt_enable, GoldfishLegacyFBState),
        VMSTATE_BOOL(blank, GoldfishLegacyFBState),
        VMSTATE_BOOL(base_pending, GoldfishLegacyFBState),
        VMSTATE_END_OF_LIST()
    }
};

static Property goldfish_fb_properties[] = {
    DEFINE_PROP_LINK("framebuffer-memory", GoldfishLegacyFBState, fbmem,
                     TYPE_MEMORY_REGION, MemoryRegion *),
    DEFINE_PROP_END_OF_LIST(),
};

static void goldfish_fb_realize(DeviceState *dev, Error **errp)
{
    GoldfishLegacyFBState *s = GOLDFISH_LEGACY_FB(dev);
    SysBusDevice *sbd = SYS_BUS_DEVICE(dev);

    if (!s->fbmem) {
        error_setg(errp, "goldfish-fb requires framebuffer-memory");
        return;
    }

    memory_region_init_io(&s->iomem, OBJECT(s), &goldfish_fb_ops, s,
                          TYPE_GOLDFISH_LEGACY_FB, 0x1000);
    sysbus_init_mmio(sbd, &s->iomem);
    sysbus_init_irq(sbd, &s->irq);
    s->con = graphic_console_init(dev, 0, &goldfish_fb_gfx_ops, s);
    qemu_console_resize(s->con, s->width, s->height);
    s->refresh_timer = timer_new_ns(QEMU_CLOCK_VIRTUAL,
                                    goldfish_fb_refresh, s);
    timer_mod(s->refresh_timer,
              qemu_clock_get_ns(QEMU_CLOCK_VIRTUAL) + GF_FB_REFRESH_NS);
}

static void goldfish_fb_init(Object *obj)
{
    GoldfishLegacyFBState *s = GOLDFISH_LEGACY_FB(obj);

    s->width = GF_FB_WIDTH;
    s->height = GF_FB_HEIGHT;
    s->physical_width_mm = GF_FB_PHYS_WIDTH_MM;
    s->physical_height_mm = GF_FB_PHYS_HEIGHT_MM;
    s->invalidate = true;
}

static void goldfish_fb_class_init(ObjectClass *oc, void *data)
{
    DeviceClass *dc = DEVICE_CLASS(oc);

    dc->realize = goldfish_fb_realize;
    dc->vmsd = &vmstate_goldfish_fb;
    device_class_set_props(dc, goldfish_fb_properties);
    device_class_set_legacy_reset(dc, goldfish_fb_reset);
}

static const TypeInfo goldfish_fb_info = {
    .name = TYPE_GOLDFISH_LEGACY_FB,
    .parent = TYPE_SYS_BUS_DEVICE,
    .instance_size = sizeof(GoldfishLegacyFBState),
    .instance_init = goldfish_fb_init,
    .class_init = goldfish_fb_class_init,
};

static void goldfish_fb_register_types(void)
{
    type_register_static(&goldfish_fb_info);
}
type_init(goldfish_fb_register_types)

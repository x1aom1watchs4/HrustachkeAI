/* SPDX-License-Identifier: GPL-2.0-or-later
 *
 * Legacy Android Goldfish evdev input device.
 *
 * Register/page protocol and initialization handshake follow the historical
 * Android Emulator Goldfish events device. The queue contains Linux input
 * type/code/value triplets and raises a level IRQ while data remains.
 */
#include "qemu/osdep.h"
#include "hw/irq.h"
#include "hw/sysbus.h"
#include "hw/qdev-properties.h"
#include "migration/vmstate.h"
#include "qemu/log.h"
#include "ui/input.h"
#include "standard-headers/linux/input-event-codes.h"
#include "hw/input/goldfish_legacy_events.h"

#define GF_EVENTS_QUEUE_WORDS 1024
#define GF_EVENTS_QUEUE_MASK (GF_EVENTS_QUEUE_WORDS - 1)
#define GF_EVENTS_NAME "qwerty2"
#define GF_EVENTS_EV_MAX 0x1f
#define GF_EVENTS_KEY_BYTES DIV_ROUND_UP(KEY_MAX + 1, 8)
#define GF_EVENTS_ABS_BYTES (3 * 4 * sizeof(uint32_t))

enum {
    REG_READ = 0x00,
    REG_SET_PAGE = 0x00,
    REG_LEN = 0x04,
    REG_DATA = 0x08,
    PAGE_NAME = 0x00000,
    PAGE_EVBITS = 0x10000,
    PAGE_ABSDATA = 0x20000 | EV_ABS,
    STATE_INIT = 0,
    STATE_BUFFERED = 1,
    STATE_LIVE = 2,
};

struct GoldfishLegacyEventsState {
    SysBusDevice parent_obj;
    MemoryRegion iomem;
    qemu_irq irq;
    QemuInputHandlerState *input_handler;
    uint32_t events[GF_EVENTS_QUEUE_WORDS];
    uint32_t first;
    uint32_t last;
    uint32_t page;
    uint32_t state;
    uint8_t ev_bits[GF_EVENTS_EV_MAX + 1][GF_EVENTS_KEY_BYTES];
    uint8_t ev_bits_len[GF_EVENTS_EV_MAX + 1];
    uint32_t abs_info[12];
};

static bool gf_events_empty(const GoldfishLegacyEventsState *s)
{
    return s->first == s->last;
}

static void gf_events_update_irq(GoldfishLegacyEventsState *s)
{
    qemu_set_irq(s->irq, s->state == STATE_LIVE && !gf_events_empty(s));
}

static void gf_events_enqueue(GoldfishLegacyEventsState *s,
                              uint32_t type, uint32_t code, int32_t value)
{
    uint32_t used = (s->last - s->first) & GF_EVENTS_QUEUE_MASK;

    if (used > GF_EVENTS_QUEUE_WORDS - 4) {
        qemu_log_mask(LOG_GUEST_ERROR, "goldfish-events: input queue full; dropping event\n");
        return;
    }
    bool was_empty = gf_events_empty(s);

    s->events[s->last] = type;
    s->last = (s->last + 1) & GF_EVENTS_QUEUE_MASK;
    s->events[s->last] = code;
    s->last = (s->last + 1) & GF_EVENTS_QUEUE_MASK;
    s->events[s->last] = (uint32_t)value;
    s->last = (s->last + 1) & GF_EVENTS_QUEUE_MASK;
    if (was_empty && s->state != STATE_LIVE) {
        s->state = STATE_BUFFERED;
    }
    gf_events_update_irq(s);
}

static uint32_t gf_events_dequeue(GoldfishLegacyEventsState *s)
{
    uint32_t value;

    if (gf_events_empty(s)) {
        return 0;
    }
    value = s->events[s->first];
    s->first = (s->first + 1) & GF_EVENTS_QUEUE_MASK;
    gf_events_update_irq(s);
    return value;
}

static void gf_events_set_bit(GoldfishLegacyEventsState *s,
                              unsigned int type, unsigned int code)
{
    unsigned int byte;

    if (type > GF_EVENTS_EV_MAX || code > KEY_MAX) {
        return;
    }
    byte = code / 8;
    s->ev_bits[type][byte] |= 1U << (code & 7);
    s->ev_bits_len[type] = MAX(s->ev_bits_len[type], byte + 1);
}

static bool gf_events_has_key(const GoldfishLegacyEventsState *s,
                              unsigned int code)
{
    return code <= KEY_MAX &&
           (s->ev_bits[EV_KEY][code / 8] & (1U << (code & 7)));
}

static void gf_events_sync(DeviceState *dev)
{
    GoldfishLegacyEventsState *s = GOLDFISH_LEGACY_EVENTS(dev);
    gf_events_enqueue(s, EV_SYN, SYN_REPORT, 0);
}

static void gf_events_input(DeviceState *dev, QemuConsole *src,
                            InputEvent *evt)
{
    GoldfishLegacyEventsState *s = GOLDFISH_LEGACY_EVENTS(dev);

    switch (evt->type) {
    case INPUT_EVENT_KIND_KEY: {
        const InputKeyEvent *key = evt->u.key.data;
        int code = qemu_input_key_value_to_number(key->key);

        if (code >= 0 && code <= KEY_MAX && gf_events_has_key(s, code)) {
            gf_events_enqueue(s, EV_KEY, code, key->down ? 1 : 0);
        }
        break;
    }
    case INPUT_EVENT_KIND_ABS: {
        const InputMoveEvent *move = evt->u.abs.data;

        if (move->axis == INPUT_AXIS_X) {
            gf_events_enqueue(s, EV_ABS, ABS_X,
                              qemu_input_scale_axis(move->value,
                                  INPUT_EVENT_ABS_MIN, INPUT_EVENT_ABS_MAX,
                                  0, 0x7fff));
        } else if (move->axis == INPUT_AXIS_Y) {
            gf_events_enqueue(s, EV_ABS, ABS_Y,
                              qemu_input_scale_axis(move->value,
                                  INPUT_EVENT_ABS_MIN, INPUT_EVENT_ABS_MAX,
                                  0, 0x7fff));
        }
        break;
    }
    case INPUT_EVENT_KIND_BTN: {
        const InputBtnEvent *button = evt->u.btn.data;

        switch (button->button) {
        case INPUT_BUTTON_LEFT:
            gf_events_enqueue(s, EV_KEY, BTN_TOUCH, button->down ? 1 : 0);
            break;
        case INPUT_BUTTON_WHEEL_UP:
            if (button->down) {
                gf_events_enqueue(s, EV_REL, REL_WHEEL, 1);
            }
            break;
        case INPUT_BUTTON_WHEEL_DOWN:
            if (button->down) {
                gf_events_enqueue(s, EV_REL, REL_WHEEL, -1);
            }
            break;
        default:
            break;
        }
        break;
    }
    case INPUT_EVENT_KIND_REL: {
        const InputMoveEvent *move = evt->u.rel.data;

        if (move->axis == INPUT_AXIS_Z) {
            gf_events_enqueue(s, EV_REL, REL_WHEEL, move->value);
        }
        break;
    }
    default:
        break;
    }
}

static const QemuInputHandler gf_events_input_handler = {
    .name = "goldfish legacy touchscreen and key input",
    .mask = INPUT_EVENT_MASK_KEY | INPUT_EVENT_MASK_ABS | INPUT_EVENT_MASK_BTN | INPUT_EVENT_MASK_REL,
    .event = gf_events_input,
    .sync = gf_events_sync,
};

static uint32_t gf_events_page_len(const GoldfishLegacyEventsState *s)
{
    if (s->page == PAGE_NAME) {
        return strlen(GF_EVENTS_NAME);
    }
    if (s->page >= PAGE_EVBITS &&
        s->page <= PAGE_EVBITS + GF_EVENTS_EV_MAX) {
        return s->ev_bits_len[s->page - PAGE_EVBITS];
    }
    if (s->page == PAGE_ABSDATA) {
        return GF_EVENTS_ABS_BYTES;
    }
    return 0;
}

static uint8_t gf_events_page_byte(const GoldfishLegacyEventsState *s,
                                   uint32_t offset)
{
    if (offset >= gf_events_page_len(s)) {
        return 0;
    }
    if (s->page == PAGE_NAME) {
        return GF_EVENTS_NAME[offset];
    }
    if (s->page >= PAGE_EVBITS &&
        s->page <= PAGE_EVBITS + GF_EVENTS_EV_MAX) {
        return s->ev_bits[s->page - PAGE_EVBITS][offset];
    }
    if (s->page == PAGE_ABSDATA) {
        return ((const uint8_t *)s->abs_info)[offset];
    }
    return 0;
}

static uint64_t gf_events_read(void *opaque, hwaddr offset, unsigned size)
{
    GoldfishLegacyEventsState *s = opaque;

    if (offset == REG_LEN && s->page == PAGE_ABSDATA) {
        if (s->state == STATE_BUFFERED) {
            s->state = STATE_LIVE;
            gf_events_update_irq(s);
        } else {
            s->state = STATE_LIVE;
        }
    }

    switch (offset) {
    case REG_READ:
        return gf_events_dequeue(s);
    case REG_LEN:
        return gf_events_page_len(s);
    default:
        if (offset >= REG_DATA) {
            return gf_events_page_byte(s, offset - REG_DATA);
        }
        qemu_log_mask(LOG_GUEST_ERROR,
                      "goldfish-events: invalid read at 0x%" HWADDR_PRIx "\n",
                      offset);
        return 0;
    }
}

static void gf_events_write(void *opaque, hwaddr offset,
                            uint64_t value, unsigned size)
{
    GoldfishLegacyEventsState *s = opaque;

    if (offset == REG_SET_PAGE) {
        s->page = value;
    } else {
        qemu_log_mask(LOG_GUEST_ERROR,
                      "goldfish-events: invalid write at 0x%" HWADDR_PRIx "\n",
                      offset);
    }
}

static const MemoryRegionOps gf_events_ops = {
    .read = gf_events_read,
    .write = gf_events_write,
    .endianness = DEVICE_NATIVE_ENDIAN,
};

static void gf_events_reset(DeviceState *dev)
{
    GoldfishLegacyEventsState *s = GOLDFISH_LEGACY_EVENTS(dev);
    s->first = 0;
    s->last = 0;
    s->page = PAGE_NAME;
    s->state = STATE_INIT;
    gf_events_update_irq(s);
}

static const VMStateDescription vmstate_gf_events = {
    .name = TYPE_GOLDFISH_LEGACY_EVENTS,
    .version_id = 1,
    .minimum_version_id = 1,
    .fields = (const VMStateField[]) {
        VMSTATE_UINT32_ARRAY(events, GoldfishLegacyEventsState,
                             GF_EVENTS_QUEUE_WORDS),
        VMSTATE_UINT32(first, GoldfishLegacyEventsState),
        VMSTATE_UINT32(last, GoldfishLegacyEventsState),
        VMSTATE_UINT32(page, GoldfishLegacyEventsState),
        VMSTATE_UINT32(state, GoldfishLegacyEventsState),
        VMSTATE_END_OF_LIST()
    }
};

static void gf_events_realize(DeviceState *dev, Error **errp)
{
    GoldfishLegacyEventsState *s = GOLDFISH_LEGACY_EVENTS(dev);
    s->input_handler = qemu_input_handler_register(dev,
                                                    &gf_events_input_handler);
    qemu_input_handler_activate(s->input_handler);
}

static void gf_events_unrealize(DeviceState *dev)
{
    GoldfishLegacyEventsState *s = GOLDFISH_LEGACY_EVENTS(dev);
    if (s->input_handler) {
        qemu_input_handler_unregister(s->input_handler);
        s->input_handler = NULL;
    }
}

static void gf_events_init(Object *obj)
{
    GoldfishLegacyEventsState *s = GOLDFISH_LEGACY_EVENTS(obj);
    SysBusDevice *sbd = SYS_BUS_DEVICE(obj);

    memory_region_init_io(&s->iomem, obj, &gf_events_ops, s,
                          TYPE_GOLDFISH_LEGACY_EVENTS, 0x1000);
    sysbus_init_mmio(sbd, &s->iomem);
    sysbus_init_irq(sbd, &s->irq);

    /* PAGE_EVBITS + EV_SYN is the event-type bitmap. */
    s->ev_bits[EV_SYN][EV_KEY / 8] |= 1U << (EV_KEY & 7);
    s->ev_bits[EV_SYN][EV_REL / 8] |= 1U << (EV_REL & 7);
    s->ev_bits[EV_SYN][EV_ABS / 8] |= 1U << (EV_ABS & 7);
    s->ev_bits_len[EV_SYN] = 1;
    gf_events_set_bit(s, EV_KEY, KEY_HOME);
    gf_events_set_bit(s, EV_KEY, KEY_BACK);
    gf_events_set_bit(s, EV_KEY, KEY_POWER);
    gf_events_set_bit(s, EV_KEY, KEY_ENTER);
    gf_events_set_bit(s, EV_KEY, KEY_UP);
    gf_events_set_bit(s, EV_KEY, KEY_DOWN);
    gf_events_set_bit(s, EV_KEY, KEY_VOLUMEUP);
    gf_events_set_bit(s, EV_KEY, KEY_VOLUMEDOWN);
    gf_events_set_bit(s, EV_KEY, BTN_TOUCH);
    gf_events_set_bit(s, EV_ABS, ABS_X);
    gf_events_set_bit(s, EV_ABS, ABS_Y);
    gf_events_set_bit(s, EV_ABS, ABS_Z);
    gf_events_set_bit(s, EV_REL, REL_DIAL);
    gf_events_set_bit(s, EV_REL, REL_WHEEL);

    s->abs_info[1] = 0x7fff;
    s->abs_info[5] = 0x7fff;
    s->abs_info[9] = 1;
}

static void gf_events_class_init(ObjectClass *oc, void *data)
{
    DeviceClass *dc = DEVICE_CLASS(oc);
    dc->realize = gf_events_realize;
    dc->unrealize = gf_events_unrealize;
    dc->vmsd = &vmstate_gf_events;
    device_class_set_legacy_reset(dc, gf_events_reset);
}

static const TypeInfo gf_events_info = {
    .name = TYPE_GOLDFISH_LEGACY_EVENTS,
    .parent = TYPE_SYS_BUS_DEVICE,
    .instance_size = sizeof(GoldfishLegacyEventsState),
    .instance_init = gf_events_init,
    .class_init = gf_events_class_init,
};

static void gf_events_register_types(void)
{
    type_register_static(&gf_events_info);
}
type_init(gf_events_register_types)

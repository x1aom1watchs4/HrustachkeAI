/* SPDX-License-Identifier: GPL-2.0-or-later
 *
 * Legacy Android Goldfish pipe controller.
 *
 * MMIO protocol and command values follow the Android 4.4 external/qemu
 * hw/goldfish_pipe.c implementation. It includes a small QEMUD pipe
 * multiplexer for boot-properties, sensors (empty hardware mask), and
 * hw-control, plus zero/pingpong/echo protocol-test services.
 */
#include "qemu/osdep.h"
#include "hw/sysbus.h"
#include "hw/irq.h"
#include "hw/core/cpu.h"
#include "exec/cpu-common.h"
#include "migration/vmstate.h"
#include "qemu/log.h"
#include "qemu/module.h"
#include "hw/misc/goldfish_legacy_pipe.h"

#define PIPE_BUFFER_LIMIT (1024U * 1024U)
#define PIPE_CONNECTOR_LIMIT 128

enum {
    REG_COMMAND = 0x00,
    REG_STATUS = 0x04,
    REG_CHANNEL = 0x08,
    REG_SIZE = 0x0c,
    REG_ADDRESS = 0x10,
    REG_WAKES = 0x14,
    REG_PARAMS_ADDR_LOW = 0x18,
    REG_PARAMS_ADDR_HIGH = 0x1c,
    REG_ACCESS_PARAMS = 0x20,
    PIPE_CMD_OPEN = 1,
    PIPE_CMD_CLOSE = 2,
    PIPE_CMD_POLL = 3,
    PIPE_CMD_WRITE_BUFFER = 4,
    PIPE_CMD_WAKE_ON_WRITE = 5,
    PIPE_CMD_READ_BUFFER = 6,
    PIPE_CMD_WAKE_ON_READ = 7,
    PIPE_POLL_IN = 1,
    PIPE_POLL_OUT = 2,
    PIPE_POLL_HUP = 4,
    PIPE_ERROR_INVAL = -1,
    PIPE_ERROR_AGAIN = -2,
    PIPE_ERROR_IO = -4,
    PIPE_WAKE_CLOSED = 1,
    PIPE_WAKE_READ = 2,
    PIPE_WAKE_WRITE = 4,
    SERVICE_CONNECTOR = 0,
    SERVICE_ZERO = 1,
    SERVICE_PINGPONG = 2,
    SERVICE_QEMUD = 3,
};

typedef struct GoldfishPipeAccessParams {
    uint32_t channel;
    uint32_t size;
    uint32_t address;
    uint32_t cmd;
    uint32_t result;
    uint32_t flags;
} GoldfishPipeAccessParams;

struct GoldfishPipeChannel {
    GoldfishPipeChannel *next;
    GoldfishPipeChannel *next_waked;
    uint32_t channel;
    uint32_t wanted;
    uint32_t wake_flags;
    bool queued;
    bool closed;
    unsigned service;
    char connector[PIPE_CONNECTOR_LIMIT];
    size_t connector_len;
    GByteArray *buffer;
    GByteArray *qemud_input;
    GByteArray *qemud_output;
    char qemud_service[64];
};

static void pipe_update_irq(GoldfishLegacyPipeState *s)
{
    qemu_set_irq(s->irq, s->signaled_head != NULL);
}

static void pipe_wake(GoldfishLegacyPipeState *s, GoldfishPipeChannel *p,
                      uint32_t flags)
{
    uint32_t notify = flags & p->wanted;
    if (!notify || p->closed) {
        return;
    }
    p->wanted &= ~notify;
    p->wake_flags |= notify;
    if (!p->queued) {
        p->queued = true;
        p->next_waked = NULL;
        if (s->signaled_tail) {
            s->signaled_tail->next_waked = p;
        } else {
            s->signaled_head = p;
        }
        s->signaled_tail = p;
    }
    pipe_update_irq(s);
}

static void pipe_remove_waked(GoldfishLegacyPipeState *s,
                              GoldfishPipeChannel *p)
{
    GoldfishPipeChannel **link = &s->signaled_head;
    while (*link && *link != p) {
        link = &(*link)->next_waked;
    }
    if (*link) {
        *link = p->next_waked;
        if (s->signaled_tail == p) {
            GoldfishPipeChannel *tail = s->signaled_head;
            while (tail && tail->next_waked) {
                tail = tail->next_waked;
            }
            s->signaled_tail = tail;
        }
    }
    p->next_waked = NULL;
    p->queued = false;
    pipe_update_irq(s);
}

static bool pipe_guest_copy(uint32_t address, void *buffer, size_t length,
                            bool to_guest)
{
    CPUState *cpu = first_cpu;
    if (!cpu || length > PIPE_BUFFER_LIMIT ||
        (uint64_t)address + length > (uint64_t)UINT32_MAX + 1) {
        return false;
    }
    return cpu_memory_rw_debug(cpu, address, buffer, length, to_guest) == 0;
}

static void pipe_channel_free(GoldfishPipeChannel *p)
{
    if (p->buffer) {
        g_byte_array_unref(p->buffer);
    }
    if (p->qemud_input) {
        g_byte_array_unref(p->qemud_input);
    }
    if (p->qemud_output) {
        g_byte_array_unref(p->qemud_output);
    }
    g_free(p);
}

static int pipe_qemud_queue(GoldfishPipeChannel *p, const uint8_t *data,
                            size_t length)
{
    char header[5];
    if (length > 0xffff ||
        p->qemud_output->len + length + 4 > PIPE_BUFFER_LIMIT) {
        return PIPE_ERROR_AGAIN;
    }
    g_snprintf(header, sizeof(header), "%04x", (unsigned)length);
    g_byte_array_append(p->qemud_output, (const uint8_t *)header, 4);
    if (length) {
        g_byte_array_append(p->qemud_output, data, length);
    }
    return 0;
}

static int pipe_qemud_dispatch(GoldfishPipeChannel *p, const uint8_t *msg,
                               size_t length)
{
    static const uint8_t empty_list[] = { 0 };
    static const uint8_t no_sensors[] = "0";
    static const uint8_t wake[] = "wake";

    if (!strcmp(p->qemud_service, "boot-properties")) {
        if (length == 4 && !memcmp(msg, "list", 4)) {
            /* No host-injected boot properties are configured. The protocol
             * terminates the property list with a single NUL byte. */
            return pipe_qemud_queue(p, empty_list, sizeof(empty_list));
        }
        return 0;
    }
    if (!strcmp(p->qemud_service, "sensors")) {
        if (length == 12 && !memcmp(msg, "list-sensors", 12)) {
            /* This board has no connected sensor backend; advertise none. */
            return pipe_qemud_queue(p, no_sensors, sizeof(no_sensors) - 1);
        }
        if (length == 4 && !memcmp(msg, "wake", 4)) {
            return pipe_qemud_queue(p, wake, sizeof(wake) - 1);
        }
        /* set-delay/set requests are accepted, but no sensor data is
         * generated without an actual sensor device model. */
        return 0;
    }
    if (!strcmp(p->qemud_service, "hw-control")) {
        /* No backlight/vibrator hardware is wired to this experimental board.
         * Accept control requests without inventing a device response. */
        return 0;
    }
    return PIPE_ERROR_INVAL;
}

static int pipe_qemud_process(GoldfishPipeChannel *p)
{
    while (p->qemud_input->len >= 4) {
        unsigned length = 0;
        unsigned i;
        for (i = 0; i < 4; i++) {
            int digit = g_ascii_xdigit_value(p->qemud_input->data[i]);
            if (digit < 0) {
                return PIPE_ERROR_INVAL;
            }
            length = (length << 4) | (unsigned)digit;
        }
        if (length > 0xffff) {
            return PIPE_ERROR_INVAL;
        }
        if (p->qemud_input->len < length + 4) {
            return 0;
        }
        if (length) {
            int result = pipe_qemud_dispatch(p, p->qemud_input->data + 4,
                                             length);
            if (result < 0) {
                return result;
            }
        }
        g_byte_array_remove_range(p->qemud_input, 0, length + 4);
    }
    return 0;
}

static int pipe_connect(GoldfishPipeChannel *p)
{
    char *name;
    char *args;
    if (p->connector_len == 0 ||
        p->connector[p->connector_len - 1] != '\0') {
        return PIPE_ERROR_AGAIN;
    }
    if (!g_str_has_prefix(p->connector, "pipe:")) {
        return PIPE_ERROR_INVAL;
    }
    name = p->connector + 5;
    if (strcmp(name, "zero") == 0) {
        p->service = SERVICE_ZERO;
    } else if (strcmp(name, "pingpong") == 0 || strcmp(name, "echo") == 0) {
        p->service = SERVICE_PINGPONG;
        p->buffer = g_byte_array_new();
    } else if (g_str_has_prefix(name, "qemud:")) {
        args = name + strlen("qemud:");
        if (!*args || strlen(args) >= sizeof(p->qemud_service) ||
            strchr(args, ':')) {
            return PIPE_ERROR_INVAL;
        }
        if (strcmp(args, "boot-properties") &&
            strcmp(args, "sensors") && strcmp(args, "hw-control")) {
            qemu_log_mask(LOG_UNIMP,
                          "goldfish-pipe: unsupported qemud service '%s'\n",
                          args);
            return PIPE_ERROR_INVAL;
        }
        p->service = SERVICE_QEMUD;
        g_strlcpy(p->qemud_service, args, sizeof(p->qemud_service));
        p->qemud_input = g_byte_array_new();
        p->qemud_output = g_byte_array_new();
    } else {
        qemu_log_mask(LOG_UNIMP, "goldfish-pipe: unsupported service '%s'\n",
                      name);
        return PIPE_ERROR_INVAL;
    }
    return 0;
}

static int pipe_send(GoldfishLegacyPipeState *s, GoldfishPipeChannel *p,
                     const uint8_t *data, size_t length)
{
    if (p->service == SERVICE_CONNECTOR) {
        size_t available = sizeof(p->connector) - p->connector_len;
        size_t count = MIN(length, available);
        if (!count && length) {
            return PIPE_ERROR_INVAL;
        }
        memcpy(p->connector + p->connector_len, data, count);
        p->connector_len += count;
        if (memchr(p->connector, '\0', p->connector_len)) {
            int result = pipe_connect(p);
            if (result < 0) {
                return result;
            }
        }
        return count;
    }
    if (p->service == SERVICE_ZERO) {
        return length;
    }
    if (p->service == SERVICE_QEMUD) {
        int result;
        if (length > PIPE_BUFFER_LIMIT - p->qemud_input->len) {
            return PIPE_ERROR_AGAIN;
        }
        if (length) {
            g_byte_array_append(p->qemud_input, data, length);
        }
        result = pipe_qemud_process(p);
        if (result < 0) {
            return result;
        }
        if (p->qemud_output->len) {
            pipe_wake(s, p, PIPE_WAKE_READ);
        }
        return length;
    }
    if (p->service == SERVICE_PINGPONG) {
        size_t available = PIPE_BUFFER_LIMIT - p->buffer->len;
        size_t count = MIN(length, available);
        if (!count && length) {
            return PIPE_ERROR_AGAIN;
        }
        g_byte_array_append(p->buffer, data, count);
        if (count) {
            pipe_wake(s, p, PIPE_WAKE_READ);
        }
        return count;
    }
    return PIPE_ERROR_IO;
}

static int pipe_recv(GoldfishLegacyPipeState *s, GoldfishPipeChannel *p,
                     uint8_t *data, size_t length)
{
    if (p->service == SERVICE_ZERO) {
        memset(data, 0, length);
        return length;
    }
    if (p->service == SERVICE_QEMUD) {
        size_t count = MIN(length, p->qemud_output->len);
        if (!count) {
            return PIPE_ERROR_AGAIN;
        }
        memcpy(data, p->qemud_output->data, count);
        g_byte_array_remove_range(p->qemud_output, 0, count);
        pipe_wake(s, p, PIPE_WAKE_WRITE);
        return count;
    }
    if (p->service == SERVICE_PINGPONG) {
        size_t count = MIN(length, p->buffer->len);
        if (!count) {
            return PIPE_ERROR_AGAIN;
        }
        memcpy(data, p->buffer->data, count);
        g_byte_array_remove_range(p->buffer, 0, count);
        pipe_wake(s, p, PIPE_WAKE_WRITE);
        return count;
    }
    return PIPE_ERROR_AGAIN;
}

static uint32_t pipe_poll(GoldfishPipeChannel *p)
{
    if (p->closed) {
        return PIPE_POLL_HUP;
    }
    if (p->service == SERVICE_ZERO) {
        return PIPE_POLL_IN | PIPE_POLL_OUT;
    }
    if (p->service == SERVICE_QEMUD) {
        return PIPE_POLL_OUT |
               (p->qemud_output->len ? PIPE_POLL_IN : 0);
    }
    if (p->service == SERVICE_PINGPONG) {
        uint32_t result = PIPE_POLL_OUT;
        if (p->buffer->len) {
            result |= PIPE_POLL_IN;
        }
        return result;
    }
    return p->service == SERVICE_CONNECTOR ? PIPE_POLL_OUT : 0;
}

static void pipe_command(GoldfishLegacyPipeState *s, uint32_t command)
{
    GoldfishPipeChannel **link = &s->pipes;
    GoldfishPipeChannel *p;
    uint8_t *buffer;
    int result;

    while (*link && (*link)->channel != s->channel) {
        link = &(*link)->next;
    }
    p = *link;

    if (command != PIPE_CMD_OPEN && !p) {
        s->status = PIPE_ERROR_INVAL;
        return;
    }
    if (p && p->closed && command != PIPE_CMD_CLOSE) {
        s->status = PIPE_ERROR_IO;
        return;
    }

    switch (command) {
    case PIPE_CMD_OPEN:
        if (p) {
            s->status = PIPE_ERROR_INVAL;
            return;
        }
        p = g_new0(GoldfishPipeChannel, 1);
        p->channel = s->channel;
        p->service = SERVICE_CONNECTOR;
        p->next = s->pipes;
        s->pipes = p;
        s->status = 0;
        break;
    case PIPE_CMD_CLOSE:
        *link = p->next;
        pipe_remove_waked(s, p);
        pipe_channel_free(p);
        s->status = 0;
        break;
    case PIPE_CMD_POLL:
        s->status = pipe_poll(p);
        break;
    case PIPE_CMD_WRITE_BUFFER:
    case PIPE_CMD_READ_BUFFER:
        if (s->size > PIPE_BUFFER_LIMIT) {
            s->status = PIPE_ERROR_INVAL;
            break;
        }
        buffer = g_malloc(s->size ? s->size : 1);
        if (command == PIPE_CMD_WRITE_BUFFER) {
            if (!pipe_guest_copy(s->address, buffer, s->size, false)) {
                s->status = PIPE_ERROR_IO;
            } else {
                s->status = pipe_send(s, p, buffer, s->size);
            }
        } else {
            result = pipe_recv(s, p, buffer, s->size);
            if (result >= 0 && !pipe_guest_copy(s->address, buffer,
                                                result, true)) {
                s->status = PIPE_ERROR_IO;
            } else {
                s->status = result;
            }
        }
        g_free(buffer);
        break;
    case PIPE_CMD_WAKE_ON_READ:
        p->wanted |= PIPE_WAKE_READ;
        if (pipe_poll(p) & PIPE_POLL_IN) {
            pipe_wake(s, p, PIPE_WAKE_READ);
        }
        s->status = 0;
        break;
    case PIPE_CMD_WAKE_ON_WRITE:
        p->wanted |= PIPE_WAKE_WRITE;
        if (pipe_poll(p) & PIPE_POLL_OUT) {
            pipe_wake(s, p, PIPE_WAKE_WRITE);
        }
        s->status = 0;
        break;
    default:
        s->status = PIPE_ERROR_INVAL;
        qemu_log_mask(LOG_UNIMP, "goldfish-pipe: unsupported command %u\n",
                      command);
        break;
    }
}

static void pipe_access_params(GoldfishLegacyPipeState *s)
{
    GoldfishPipeAccessParams params;
    uint32_t old_channel = s->channel;
    uint32_t old_size = s->size;
    uint32_t old_address = s->address;

    if (!s->params_addr ||
        !pipe_guest_copy(s->params_addr, &params, sizeof(params), false)) {
        return;
    }
    s->channel = params.channel;
    s->size = params.size;
    s->address = params.address;
    if (params.cmd == PIPE_CMD_READ_BUFFER ||
        params.cmd == PIPE_CMD_WRITE_BUFFER) {
        pipe_command(s, params.cmd);
        params.result = s->status;
        pipe_guest_copy(s->params_addr + offsetof(GoldfishPipeAccessParams, result),
                        &params.result, sizeof(params.result), true);
    }
    s->channel = old_channel;
    s->size = old_size;
    s->address = old_address;
}

static uint64_t goldfish_pipe_read(void *opaque, hwaddr offset,
                                   unsigned size)
{
    GoldfishLegacyPipeState *s = opaque;
    switch (offset) {
    case REG_STATUS:
        return s->status;
    case REG_CHANNEL:
        if (s->signaled_head) {
            GoldfishPipeChannel *p = s->signaled_head;
            uint32_t channel = p->channel;
            s->wakes = p->wake_flags;
            p->wake_flags = 0;
            s->signaled_head = p->next_waked;
            if (!s->signaled_head) {
                s->signaled_tail = NULL;
            }
            p->next_waked = NULL;
            p->queued = false;
            pipe_update_irq(s);
            return channel;
        }
        return 0;
    case REG_WAKES:
        return s->wakes;
    case REG_PARAMS_ADDR_LOW:
        return s->params_addr;
    case REG_PARAMS_ADDR_HIGH:
        return 0;
    default:
        qemu_log_mask(LOG_UNIMP, "goldfish-pipe: read at 0x%" HWADDR_PRIx "\n",
                      offset);
        return 0;
    }
}

static void goldfish_pipe_write(void *opaque, hwaddr offset, uint64_t value,
                                unsigned size)
{
    GoldfishLegacyPipeState *s = opaque;
    switch (offset) {
    case REG_COMMAND:
        pipe_command(s, value);
        break;
    case REG_SIZE:
        s->size = value;
        break;
    case REG_ADDRESS:
        s->address = value;
        break;
    case REG_CHANNEL:
        s->channel = value;
        break;
    case REG_PARAMS_ADDR_LOW:
        s->params_addr = (s->params_addr & 0xffffffff00000000ULL) |
                         (uint32_t)value;
        break;
    case REG_PARAMS_ADDR_HIGH:
        s->params_addr = (s->params_addr & 0xffffffffULL) |
                         ((uint64_t)(uint32_t)value << 32);
        break;
    case REG_ACCESS_PARAMS:
        pipe_access_params(s);
        break;
    default:
        qemu_log_mask(LOG_UNIMP, "goldfish-pipe: write at 0x%" HWADDR_PRIx "\n",
                      offset);
        break;
    }
}

static const MemoryRegionOps goldfish_pipe_ops = {
    .read = goldfish_pipe_read,
    .write = goldfish_pipe_write,
    .endianness = DEVICE_NATIVE_ENDIAN,
    .valid = { .min_access_size = 4, .max_access_size = 4 },
    .impl = { .min_access_size = 4, .max_access_size = 4 },
};

static void goldfish_pipe_reset(DeviceState *dev)
{
    GoldfishLegacyPipeState *s = GOLDFISH_LEGACY_PIPE(dev);
    GoldfishPipeChannel *p = s->pipes;
    while (p) {
        GoldfishPipeChannel *next = p->next;
        pipe_channel_free(p);
        p = next;
    }
    s->pipes = NULL;
    s->signaled_head = NULL;
    s->signaled_tail = NULL;
    s->address = 0;
    s->size = 0;
    s->status = 0;
    s->channel = 0;
    s->wakes = 0;
    s->params_addr = 0;
    qemu_set_irq(s->irq, 0);
}

static void goldfish_pipe_realize(DeviceState *dev, Error **errp)
{
    GoldfishLegacyPipeState *s = GOLDFISH_LEGACY_PIPE(dev);
    memory_region_init_io(&s->iomem, OBJECT(s), &goldfish_pipe_ops, s,
                          TYPE_GOLDFISH_LEGACY_PIPE, 0x2000);
    sysbus_init_mmio(SYS_BUS_DEVICE(dev), &s->iomem);
}

static const VMStateDescription vmstate_goldfish_pipe = {
    .name = TYPE_GOLDFISH_LEGACY_PIPE,
    .version_id = 1,
    .minimum_version_id = 1,
    .fields = (const VMStateField[]) {
        VMSTATE_UINT32(address, GoldfishLegacyPipeState),
        VMSTATE_UINT32(size, GoldfishLegacyPipeState),
        VMSTATE_UINT32(status, GoldfishLegacyPipeState),
        VMSTATE_UINT32(channel, GoldfishLegacyPipeState),
        VMSTATE_UINT32(wakes, GoldfishLegacyPipeState),
        VMSTATE_UINT32(params_addr, GoldfishLegacyPipeState),
        VMSTATE_END_OF_LIST()
    }
};

static void goldfish_pipe_class_init(ObjectClass *oc, void *data)
{
    DeviceClass *dc = DEVICE_CLASS(oc);
    dc->realize = goldfish_pipe_realize;
    dc->vmsd = &vmstate_goldfish_pipe;
    device_class_set_legacy_reset(dc, goldfish_pipe_reset);
}

static void goldfish_pipe_init(Object *obj)
{
    GoldfishLegacyPipeState *s = GOLDFISH_LEGACY_PIPE(obj);
    sysbus_init_irq(SYS_BUS_DEVICE(obj), &s->irq);
}

static const TypeInfo goldfish_pipe_info = {
    .name = TYPE_GOLDFISH_LEGACY_PIPE,
    .parent = TYPE_SYS_BUS_DEVICE,
    .instance_size = sizeof(GoldfishLegacyPipeState),
    .instance_init = goldfish_pipe_init,
    .class_init = goldfish_pipe_class_init,
};

static void goldfish_pipe_register_types(void)
{
    type_register_static(&goldfish_pipe_info);
}
type_init(goldfish_pipe_register_types)

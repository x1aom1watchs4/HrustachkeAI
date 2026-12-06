/* SPDX-License-Identifier: GPL-2.0-or-later
 *
 * Android Goldfish pipe controller.
 *
 * The device retains the legacy v1 register path for older guests and adds
 * the Android 11 v2 version/shared-buffer command ABI. The host services remain
 * a limited set of built-in zero, pingpong, sensors, boot-properties and
 * hw-control endpoints. DMA mapping and deferred-I/O wake commands are not
 * implemented; this is not a complete Android Emulator host-service layer.
 */
#include "qemu/osdep.h"
#include <inttypes.h>
#include "hw/sysbus.h"
#include "hw/irq.h"
#include "hw/core/cpu.h"
#include "exec/cpu-common.h"
#include "migration/vmstate.h"
#include "qemu/log.h"
#include "qemu/module.h"
#include "qemu/timer.h"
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
    REG_VERSION = 0x24,
    REG_SIGNAL_BUFFER_HIGH = 0x04,
    REG_SIGNAL_BUFFER = 0x08,
    REG_SIGNAL_BUFFER_COUNT = 0x0c,
    REG_OPEN_BUFFER_HIGH = 0x14,
    REG_OPEN_BUFFER = 0x18,
    REG_GET_SIGNALLED = 0x30,
    PIPE_CMD_OPEN = 1,
    PIPE_CMD_CLOSE = 2,
    PIPE_CMD_POLL = 3,
    PIPE_CMD_WRITE_BUFFER = 4,
    PIPE_CMD_WAKE_ON_WRITE = 5,
    PIPE_CMD_READ_BUFFER = 6,
    PIPE_CMD_WAKE_ON_READ = 7,
    PIPE_CMD_WAKE_ON_DONE_IO = 8,
    PIPE_CMD_DMA_MAPHOST = 9,
    PIPE_CMD_DMA_UNMAPHOST = 10,
    PIPE_CMD_CALL = 11,
    PIPE_DEVICE_VERSION_V1 = 1,
    PIPE_DEVICE_VERSION_V2 = 2,
    PIPE_V2_MAX_BUFFERS = 336,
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
    SERVICE_SENSORS = 3,
    SERVICE_BOOT_PROPERTIES = 4,
    SERVICE_HW_CONTROL = 5,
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
    uint64_t channel;
    uint32_t wanted;
    uint32_t wake_flags;
    bool queued;
    bool closed;
    unsigned service;
    char connector[PIPE_CONNECTOR_LIMIT];
    size_t connector_len;
    GByteArray *buffer;
    GByteArray *input;
    bool acceleration_enabled;
    uint32_t sensor_delay_ms;
    uint64_t sensor_time_us;
    QEMUTimer *sensor_timer;
    GoldfishLegacyPipeState *owner;
    uint64_t v2_command_buffer;
    uint32_t v2_max_buffers;
    bool v2;
};

static void pipe_sensors_timer_cb(void *opaque);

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

static bool pipe_guest_copy(uint64_t address, void *buffer, size_t length,
                            bool to_guest)
{
    CPUState *cpu = first_cpu;
    if (!cpu || length > PIPE_BUFFER_LIMIT ||
        address > UINT64_MAX - length) {
        return false;
    }
    return cpu_memory_rw_debug(cpu, address, buffer, length, to_guest) == 0;
}

static void pipe_channel_free(GoldfishPipeChannel *p)
{
    if (p->sensor_timer) {
        timer_del(p->sensor_timer);
        timer_free(p->sensor_timer);
    }
    if (p->buffer) {
        g_byte_array_unref(p->buffer);
    }
    if (p->input) {
        g_byte_array_unref(p->input);
    }
    g_free(p);
}

static int pipe_connect(GoldfishPipeChannel *p)
{
    char *name;
    if (p->connector_len == 0 ||
        p->connector[p->connector_len - 1] != '\0') {
        return PIPE_ERROR_AGAIN;
    }
    /* The connector is one complete NUL-terminated string, not a prefix. */
    if (memchr(p->connector, '\0', p->connector_len) !=
        p->connector + p->connector_len - 1) {
        return PIPE_ERROR_INVAL;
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
    } else if (strcmp(name, "qemud:sensors") == 0) {
        p->service = SERVICE_SENSORS;
        p->buffer = g_byte_array_new();
        p->input = g_byte_array_new();
        p->sensor_delay_ms = 100;
        p->sensor_timer = timer_new_ns(QEMU_CLOCK_VIRTUAL,
                                       pipe_sensors_timer_cb, p);
    } else if (strcmp(name, "qemud:boot-properties") == 0) {
        p->service = SERVICE_BOOT_PROPERTIES;
        p->buffer = g_byte_array_new();
        p->input = g_byte_array_new();
    } else if (strcmp(name, "qemud:hw-control") == 0) {
        p->service = SERVICE_HW_CONTROL;
        p->buffer = g_byte_array_new();
        p->input = g_byte_array_new();
    } else {
        qemu_log_mask(LOG_GUEST_ERROR,
                      "goldfish-pipe: unsupported service '%s' on channel %" PRIu64 " "
                      "(connector length=%zu)\n",
                      name, p->channel, p->connector_len);
        return PIPE_ERROR_INVAL;
    }
    return 0;
}

static bool pipe_sensors_reply(GoldfishPipeChannel *p,
                                const uint8_t *payload, size_t length)
{
    char header[5];
    size_t framed_length;

    /* QEMUD uses a four-hex-digit payload length. Bound the queue too:
     * a guest that never drains sensor data must not grow host memory forever.
     */
    if (length > 0xffffU || length > PIPE_BUFFER_LIMIT - 4U) {
        return false;
    }
    framed_length = length + 4U;
    if (p->buffer->len > PIPE_BUFFER_LIMIT - framed_length) {
        return false;
    }
    g_snprintf(header, sizeof(header), "%04x", (unsigned)length);
    g_byte_array_append(p->buffer, (const uint8_t *)header, 4);
    if (length) {
        g_byte_array_append(p->buffer, payload, length);
    }
    return true;
}

static void pipe_sensors_emit(GoldfishPipeChannel *p)
{
    char acceleration[64];
    char sync[32];
    int acceleration_len;
    int sync_len;

    p->sensor_time_us = qemu_clock_get_ns(QEMU_CLOCK_VIRTUAL) / 1000;
    acceleration_len = g_snprintf(acceleration, sizeof(acceleration),
                                   "acceleration:0:0:9.81");
    sync_len = g_snprintf(sync, sizeof(sync), "sync:%" PRIu64,
                          p->sensor_time_us);
    /* Reserve space for both frames before appending either one. */
    if (p->buffer->len > PIPE_BUFFER_LIMIT -
        (size_t)acceleration_len - (size_t)sync_len - 8U) {
        return;
    }
    pipe_sensors_reply(p, (const uint8_t *)acceleration, acceleration_len);
    pipe_sensors_reply(p, (const uint8_t *)sync, sync_len);
    if (p->owner) {
        pipe_wake(p->owner, p, PIPE_WAKE_READ);
    }
}

static void pipe_sensors_timer_cb(void *opaque)
{
    GoldfishPipeChannel *p = opaque;
    uint64_t interval_ns;

    if (!p->acceleration_enabled || p->closed || !p->owner) {
        return;
    }
    pipe_sensors_emit(p);
    interval_ns = (uint64_t)MAX(p->sensor_delay_ms, 1) * 1000000ULL;
    timer_mod_ns(p->sensor_timer,
                 qemu_clock_get_ns(QEMU_CLOCK_VIRTUAL) + interval_ns);
}

static bool pipe_boot_properties_command(GoldfishPipeChannel *p,
                                         const uint8_t *message,
                                         size_t length)
{
    static const uint8_t density[] = "qemu.sf.lcd_density=240";
    static const uint8_t mainkeys[] = "qemu.hw.mainkeys=0";
    static const uint8_t terminator[] = "\0";

    if (length != 4 || memcmp(message, "list", 4) != 0) {
        return false;
    }

    /* Wear API 20's supplied AVD profile is hdpi; main keys are not exposed.
     * Reserve the complete response so a full queue never gets a partial list.
     */
    if (p->buffer->len > PIPE_BUFFER_LIMIT -
        (sizeof(density) - 1 + 4) -
        (sizeof(mainkeys) - 1 + 4) -
        (sizeof(terminator) - 1 + 4)) {
        return false;
    }
    pipe_sensors_reply(p, density, sizeof(density) - 1);
    pipe_sensors_reply(p, mainkeys, sizeof(mainkeys) - 1);
    pipe_sensors_reply(p, terminator, sizeof(terminator) - 1);
    return true;
}

static bool pipe_sensors_command(GoldfishPipeChannel *p,
                                 const uint8_t *message, size_t length)
{
    if (length == sizeof("list-sensors") - 1 &&
        memcmp(message, "list-sensors", length) == 0) {
        static const uint8_t mask[] = "1";
        return pipe_sensors_reply(p, mask, sizeof(mask) - 1);
    }
    if (length == sizeof("wake") - 1 &&
        memcmp(message, "wake", length) == 0) {
        static const uint8_t wake[] = "wake";
        return pipe_sensors_reply(p, wake, sizeof(wake) - 1);
    }
    if (length > sizeof("set-delay:") - 1 &&
        memcmp(message, "set-delay:", sizeof("set-delay:") - 1) == 0) {
        const uint8_t *digits = message + sizeof("set-delay:") - 1;
        size_t count = length - (sizeof("set-delay:") - 1);
        uint32_t delay = 0;
        size_t i;

        for (i = 0; i < count; ++i) {
            uint32_t digit;
            if (!g_ascii_isdigit(digits[i])) {
                return false;
            }
            digit = digits[i] - '0';
            if (delay > (60000U - digit) / 10U) {
                return false;
            }
            delay = delay * 10U + digit;
        }
        p->sensor_delay_ms = MAX(delay, 1U);
        if (p->acceleration_enabled && p->sensor_timer) {
            timer_mod_ns(p->sensor_timer,
                         qemu_clock_get_ns(QEMU_CLOCK_VIRTUAL) +
                         (uint64_t)p->sensor_delay_ms * 1000000ULL);
        }
        return true;
    }
    if (length == sizeof("set:acceleration:1") - 1 &&
        memcmp(message, "set:acceleration:1", length) == 0) {
        p->acceleration_enabled = true;
        pipe_sensors_emit(p);
        timer_mod_ns(p->sensor_timer,
                     qemu_clock_get_ns(QEMU_CLOCK_VIRTUAL) +
                     (uint64_t)MAX(p->sensor_delay_ms, 1U) * 1000000ULL);
        return true;
    }
    if (length == sizeof("set:acceleration:0") - 1 &&
        memcmp(message, "set:acceleration:0", length) == 0) {
        p->acceleration_enabled = false;
        timer_del(p->sensor_timer);
        return true;
    }
    return false;
}

static int pipe_sensors_send(GoldfishPipeChannel *p,
                             const uint8_t *data, size_t length)
{
    size_t offset = 0;

    if (length > PIPE_BUFFER_LIMIT - p->input->len) {
        return PIPE_ERROR_AGAIN;
    }
    g_byte_array_append(p->input, data, length);
    while (p->input->len - offset >= 4) {
        char header[5];
        char *end = NULL;
        unsigned long frame_length;
        size_t i;
        bool accepted;

        memcpy(header, p->input->data + offset, 4);
        header[4] = '\0';
        for (i = 0; i < 4; ++i) {
            if (!g_ascii_isxdigit(header[i])) {
                g_byte_array_set_size(p->input, 0);
                return PIPE_ERROR_INVAL;
            }
        }
        frame_length = g_ascii_strtoull(header, &end, 16);
        if (!end || *end != '\0' || frame_length > 65535) {
            g_byte_array_set_size(p->input, 0);
            return PIPE_ERROR_INVAL;
        }
        if (p->input->len - offset < 4 + frame_length) {
            break;
        }
        if (p->service == SERVICE_BOOT_PROPERTIES) {
            accepted = pipe_boot_properties_command(
                p, p->input->data + offset + 4, frame_length);
        } else if (p->service == SERVICE_SENSORS) {
            accepted = pipe_sensors_command(
                p, p->input->data + offset + 4, frame_length);
        } else if (p->service == SERVICE_HW_CONTROL) {
            /* Accept the API-era endpoint, but do not claim to control
             * backlight or vibration until those devices are modeled. */
            accepted = true;
        } else {
            accepted = false;
        }
        offset += 4 + frame_length;
        if (!accepted) {
            g_byte_array_remove_range(p->input, 0, offset);
            return PIPE_ERROR_INVAL;
        }
    }
    if (offset) {
        g_byte_array_remove_range(p->input, 0, offset);
    }
    return length;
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
    if (p->service == SERVICE_SENSORS ||
        p->service == SERVICE_BOOT_PROPERTIES ||
        p->service == SERVICE_HW_CONTROL) {
        int result = pipe_sensors_send(p, data, length);
        if (result > 0 && p->buffer->len) {
            pipe_wake(s, p, PIPE_WAKE_READ);
        }
        return result;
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
    if (p->service == SERVICE_SENSORS ||
        p->service == SERVICE_BOOT_PROPERTIES) {
        size_t count = MIN(length, p->buffer->len);
        if (!count) {
            return PIPE_ERROR_AGAIN;
        }
        memcpy(data, p->buffer->data, count);
        g_byte_array_remove_range(p->buffer, 0, count);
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
    if (p->service == SERVICE_SENSORS ||
        p->service == SERVICE_BOOT_PROPERTIES) {
        return PIPE_POLL_OUT | (p->buffer->len ? PIPE_POLL_IN : 0);
    }
    if (p->service == SERVICE_HW_CONTROL) {
        return PIPE_POLL_OUT;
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
        p->owner = s;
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
    uint64_t old_channel = s->channel;
    uint32_t old_size = s->size;
    uint64_t old_address = s->address;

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


/* Ranchu / Goldfish pipe v2 shared-buffer ABI. */
typedef struct GoldfishPipeV2OpenParams {
    uint64_t command_buffer_ptr;
    uint32_t rw_params_max_count;
    uint32_t reserved;
} GoldfishPipeV2OpenParams;

typedef struct GoldfishPipeV2CommandHeader {
    int32_t cmd;
    int32_t id;
    int32_t status;
    int32_t reserved;
    uint32_t buffers_count;
    int32_t consumed_size;
} GoldfishPipeV2CommandHeader;

typedef struct GoldfishPipeV2SignalledEntry {
    uint32_t id;
    uint32_t flags;
} GoldfishPipeV2SignalledEntry;

static GoldfishPipeChannel *pipe_v2_find(GoldfishLegacyPipeState *s,
                                         uint32_t id)
{
    GoldfishPipeChannel *p;

    for (p = s->pipes; p; p = p->next) {
        if (p->v2 && p->channel == id) {
            return p;
        }
    }
    return NULL;
}

static void pipe_v2_write_result(GoldfishPipeChannel *p, int32_t status,
                                 int32_t consumed_size)
{
    pipe_guest_copy(p->v2_command_buffer +
                    offsetof(GoldfishPipeV2CommandHeader, status),
                    &status, sizeof(status), true);
    pipe_guest_copy(p->v2_command_buffer +
                    offsetof(GoldfishPipeV2CommandHeader, consumed_size),
                    &consumed_size, sizeof(consumed_size), true);
}

static int pipe_v2_open(GoldfishLegacyPipeState *s, uint32_t id)
{
    GoldfishPipeV2OpenParams params = { 0 };
    GoldfishPipeV2CommandHeader header = { 0 };
    GoldfishPipeChannel *p;

    if (!s->open_buffer_addr ||
        !pipe_guest_copy(s->open_buffer_addr, &params, sizeof(params), false) ||
        !params.command_buffer_ptr ||
        params.rw_params_max_count == 0 ||
        params.rw_params_max_count > PIPE_V2_MAX_BUFFERS ||
        !pipe_guest_copy(params.command_buffer_ptr, &header, sizeof(header), false)) {
        return PIPE_ERROR_INVAL;
    }
    if (header.cmd != PIPE_CMD_OPEN || header.id != (int32_t)id) {
        int32_t error = PIPE_ERROR_INVAL;
        pipe_guest_copy(params.command_buffer_ptr +
                        offsetof(GoldfishPipeV2CommandHeader, status),
                        &error, sizeof(error), true);
        return error;
    }
    if (pipe_v2_find(s, id)) {
        int32_t error = PIPE_ERROR_INVAL;
        pipe_guest_copy(params.command_buffer_ptr +
                        offsetof(GoldfishPipeV2CommandHeader, status),
                        &error, sizeof(error), true);
        return error;
    }

    p = g_new0(GoldfishPipeChannel, 1);
    p->channel = id;
    p->owner = s;
    p->service = SERVICE_CONNECTOR;
    p->v2 = true;
    p->v2_command_buffer = params.command_buffer_ptr;
    p->v2_max_buffers = params.rw_params_max_count;
    p->next = s->pipes;
    s->pipes = p;

    pipe_v2_write_result(p, 0, 0);
    return 0;
}

static int pipe_v2_transfer_group(GoldfishLegacyPipeState *s,
                                  GoldfishPipeChannel *p,
                                  const uint64_t *addresses,
                                  const uint32_t *sizes,
                                  uint32_t first, uint32_t last,
                                  bool guest_to_pipe,
                                  uint32_t *consumed)
{
    uint32_t i;

    for (i = first; i < last; ++i) {
        uint8_t *buffer;
        int result;

        if (sizes[i] == 0 || sizes[i] > PIPE_BUFFER_LIMIT ||
            *consumed > PIPE_BUFFER_LIMIT - sizes[i]) {
            return PIPE_ERROR_INVAL;
        }
        buffer = g_malloc(sizes[i]);
        if (guest_to_pipe) {
            if (!pipe_guest_copy(addresses[i], buffer, sizes[i], false)) {
                g_free(buffer);
                return PIPE_ERROR_IO;
            }
            result = pipe_send(s, p, buffer, sizes[i]);
        } else {
            result = pipe_recv(s, p, buffer, sizes[i]);
            if (result > 0 &&
                !pipe_guest_copy(addresses[i], buffer, result, true)) {
                g_free(buffer);
                return PIPE_ERROR_IO;
            }
        }
        g_free(buffer);

        if (result < 0) {
            return result;
        }
        if ((uint32_t)result > sizes[i]) {
            return PIPE_ERROR_IO;
        }
        *consumed += result;
        if ((uint32_t)result < sizes[i]) {
            break;
        }
    }
    return 0;
}

static void pipe_v2_command(GoldfishLegacyPipeState *s, uint32_t id)
{
    GoldfishPipeChannel *p = pipe_v2_find(s, id);
    GoldfishPipeV2CommandHeader header = { 0 };
    uint64_t addresses[PIPE_V2_MAX_BUFFERS];
    uint32_t sizes[PIPE_V2_MAX_BUFFERS];
    uint64_t address_array;
    uint64_t size_array;
    uint64_t read_index_address;
    uint32_t read_index = 0;
    uint32_t consumed = 0;
    uint32_t i;
    int status = PIPE_ERROR_INVAL;

    if (!p || !pipe_guest_copy(p->v2_command_buffer, &header,
                               sizeof(header), false) ||
        header.id != (int32_t)id || header.cmd == PIPE_CMD_OPEN) {
        if (p) {
            pipe_v2_write_result(p, PIPE_ERROR_INVAL, 0);
        }
        return;
    }
    if (p->closed && header.cmd != PIPE_CMD_CLOSE) {
        pipe_v2_write_result(p, PIPE_ERROR_IO, 0);
        return;
    }

    switch (header.cmd) {
    case PIPE_CMD_CLOSE: {
        GoldfishPipeChannel **link = &s->pipes;
        while (*link && *link != p) {
            link = &(*link)->next;
        }
        if (*link == p) {
            *link = p->next;
        }
        pipe_remove_waked(s, p);
        pipe_v2_write_result(p, 0, 0);
        pipe_channel_free(p);
        return;
    }
    case PIPE_CMD_POLL:
        status = pipe_poll(p);
        pipe_v2_write_result(p, status, 0);
        return;
    case PIPE_CMD_WAKE_ON_READ:
        p->wanted |= PIPE_WAKE_READ;
        if (pipe_poll(p) & PIPE_POLL_IN) {
            pipe_wake(s, p, PIPE_WAKE_READ);
        }
        pipe_v2_write_result(p, 0, 0);
        return;
    case PIPE_CMD_WAKE_ON_WRITE:
        p->wanted |= PIPE_WAKE_WRITE;
        if (pipe_poll(p) & PIPE_POLL_OUT) {
            pipe_wake(s, p, PIPE_WAKE_WRITE);
        }
        pipe_v2_write_result(p, 0, 0);
        return;
    case PIPE_CMD_WAKE_ON_DONE_IO:
        pipe_v2_write_result(p, PIPE_ERROR_INVAL, 0);
        return;
    case PIPE_CMD_DMA_MAPHOST:
    case PIPE_CMD_DMA_UNMAPHOST:
        /* DMA pinning is deliberately not advertised as implemented. */
        pipe_v2_write_result(p, PIPE_ERROR_INVAL, 0);
        return;
    case PIPE_CMD_WRITE_BUFFER:
    case PIPE_CMD_READ_BUFFER:
    case PIPE_CMD_CALL:
        break;
    default:
        pipe_v2_write_result(p, PIPE_ERROR_INVAL, 0);
        return;
    }

    if (header.buffers_count == 0 ||
        header.buffers_count > p->v2_max_buffers ||
        header.buffers_count > PIPE_V2_MAX_BUFFERS) {
        pipe_v2_write_result(p, PIPE_ERROR_INVAL, 0);
        return;
    }

    address_array = p->v2_command_buffer +
                    sizeof(GoldfishPipeV2CommandHeader);
    size_array = address_array +
                 (uint64_t)p->v2_max_buffers * sizeof(uint64_t);
    read_index_address = size_array +
                         (uint64_t)p->v2_max_buffers * sizeof(uint32_t);
    if (!pipe_guest_copy(address_array, addresses,
                         header.buffers_count * sizeof(addresses[0]), false) ||
        !pipe_guest_copy(size_array, sizes,
                         header.buffers_count * sizeof(sizes[0]), false)) {
        pipe_v2_write_result(p, PIPE_ERROR_IO, 0);
        return;
    }
    for (i = 0; i < header.buffers_count; ++i) {
        if (!addresses[i] || sizes[i] == 0 ||
            sizes[i] > PIPE_BUFFER_LIMIT) {
            pipe_v2_write_result(p, PIPE_ERROR_INVAL, 0);
            return;
        }
    }

    if (header.cmd == PIPE_CMD_CALL) {
        if (!pipe_guest_copy(read_index_address, &read_index,
                             sizeof(read_index), false) ||
            read_index > header.buffers_count) {
            pipe_v2_write_result(p, PIPE_ERROR_INVAL, 0);
            return;
        }
        status = pipe_v2_transfer_group(s, p, addresses, sizes, 0,
                                        read_index, true, &consumed);
        if (status >= 0 && read_index < header.buffers_count) {
            status = pipe_v2_transfer_group(s, p, addresses, sizes,
                                            read_index,
                                            header.buffers_count,
                                            false, &consumed);
        }
        pipe_v2_write_result(p, consumed ? 0 : status, consumed);
        return;
    }

    if (header.cmd == PIPE_CMD_WRITE_BUFFER) {
        status = pipe_v2_transfer_group(s, p, addresses, sizes, 0,
                                        header.buffers_count, true,
                                        &consumed);
    } else {
        status = pipe_v2_transfer_group(s, p, addresses, sizes, 0,
                                        header.buffers_count, false,
                                        &consumed);
    }
    pipe_v2_write_result(p, status < 0 ? status : 0, consumed);
}

static int pipe_v2_get_signalled(GoldfishLegacyPipeState *s)
{
    GoldfishPipeV2SignalledEntry *entries;
    GoldfishPipeChannel *p;
    uint32_t count = 0;
    uint32_t i;

    if (!s->signalled_buffer_addr || !s->signalled_buffer_count) {
        return 0;
    }
    entries = g_new0(GoldfishPipeV2SignalledEntry,
                     s->signalled_buffer_count);
    for (p = s->signaled_head;
         p && count < s->signalled_buffer_count;
         p = p->next_waked) {
        entries[count].id = (uint32_t)p->channel;
        entries[count].flags = p->wake_flags;
        ++count;
    }
    if (count &&
        !pipe_guest_copy(s->signalled_buffer_addr, entries,
                         count * sizeof(entries[0]), true)) {
        g_free(entries);
        qemu_log_mask(LOG_GUEST_ERROR,
                      "goldfish-pipe: cannot write v2 signalled buffer\n");
        return 0;
    }
    g_free(entries);

    for (i = 0; i < count; ++i) {
        p = s->signaled_head;
        s->signaled_head = p->next_waked;
        p->next_waked = NULL;
        p->queued = false;
        p->wake_flags = 0;
    }
    if (!s->signaled_head) {
        s->signaled_tail = NULL;
    }
    pipe_update_irq(s);
    return count;
}

static void pipe_v2_clear_channels(GoldfishLegacyPipeState *s)
{
    GoldfishPipeChannel *p = s->pipes;
    while (p) {
        GoldfishPipeChannel *next = p->next;
        pipe_channel_free(p);
        p = next;
    }
    s->pipes = NULL;
    s->signaled_head = NULL;
    s->signaled_tail = NULL;
    s->status = 0;
    s->channel = 0;
    s->wakes = 0;
    qemu_set_irq(s->irq, 0);
}

static uint32_t pipe_v2_negotiate(GoldfishLegacyPipeState *s)
{
    pipe_v2_clear_channels(s);
    s->open_buffer_addr = 0;
    s->signalled_buffer_addr = 0;
    s->signalled_buffer_count = 0;
    s->device_version = s->driver_version_written &&
                        s->driver_version >= PIPE_DEVICE_VERSION_V2
                            ? PIPE_DEVICE_VERSION_V2
                            : PIPE_DEVICE_VERSION_V1;
    return s->device_version;
}

static void pipe_v2_write_register(GoldfishLegacyPipeState *s,
                                   hwaddr offset, uint64_t value)
{
    switch (offset) {
    case REG_VERSION:
        s->driver_version = value;
        s->driver_version_written = true;
        break;
    case REG_SIGNAL_BUFFER_HIGH:
        s->signalled_buffer_addr =
            (s->signalled_buffer_addr & UINT64_C(0xffffffff)) |
            ((uint64_t)(uint32_t)value << 32);
        break;
    case REG_SIGNAL_BUFFER:
        s->signalled_buffer_addr =
            (s->signalled_buffer_addr & UINT64_C(0xffffffff00000000)) |
            (uint32_t)value;
        break;
    case REG_SIGNAL_BUFFER_COUNT:
        s->signalled_buffer_count = MIN((uint32_t)value, 4096U);
        break;
    case REG_OPEN_BUFFER_HIGH:
        s->open_buffer_addr =
            (s->open_buffer_addr & UINT64_C(0xffffffff)) |
            ((uint64_t)(uint32_t)value << 32);
        break;
    case REG_OPEN_BUFFER:
        s->open_buffer_addr =
            (s->open_buffer_addr & UINT64_C(0xffffffff00000000)) |
            (uint32_t)value;
        break;
    case REG_COMMAND: {
        uint32_t id = value;
        if (pipe_v2_find(s, id)) {
            pipe_v2_command(s, id);
        } else {
            pipe_v2_open(s, id);
        }
        break;
    }
    default:
        qemu_log_mask(LOG_UNIMP,
                      "goldfish-pipe-v2: write at 0x%" HWADDR_PRIx "\n",
                      offset);
        break;
    }
}

static uint64_t goldfish_pipe_read(void *opaque, hwaddr offset,
                                   unsigned size)
{
    GoldfishLegacyPipeState *s = opaque;

    if (offset == REG_VERSION) {
        return pipe_v2_negotiate(s);
    }
    if (s->device_version == PIPE_DEVICE_VERSION_V2 &&
        offset == REG_GET_SIGNALLED) {
        return pipe_v2_get_signalled(s);
    }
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

    if (offset == REG_VERSION) {
        pipe_v2_write_register(s, offset, value);
        return;
    }
    if (s->device_version == PIPE_DEVICE_VERSION_V2) {
        pipe_v2_write_register(s, offset, value);
        return;
    }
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

    pipe_v2_clear_channels(s);
    s->address = 0;
    s->size = 0;
    s->status = 0;
    s->channel = 0;
    s->wakes = 0;
    s->params_addr = 0;
    s->open_buffer_addr = 0;
    s->signalled_buffer_addr = 0;
    s->signalled_buffer_count = 0;
    s->driver_version = 0;
    s->device_version = 0;
    s->driver_version_written = false;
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
        VMSTATE_UINT64(address, GoldfishLegacyPipeState),
        VMSTATE_UINT32(size, GoldfishLegacyPipeState),
        VMSTATE_UINT32(status, GoldfishLegacyPipeState),
        VMSTATE_UINT64(channel, GoldfishLegacyPipeState),
        VMSTATE_UINT32(wakes, GoldfishLegacyPipeState),
        VMSTATE_UINT64(params_addr, GoldfishLegacyPipeState),
        VMSTATE_UINT64(open_buffer_addr, GoldfishLegacyPipeState),
        VMSTATE_UINT64(signalled_buffer_addr, GoldfishLegacyPipeState),
        VMSTATE_UINT32(signalled_buffer_count, GoldfishLegacyPipeState),
        VMSTATE_UINT32(driver_version, GoldfishLegacyPipeState),
        VMSTATE_UINT32(device_version, GoldfishLegacyPipeState),
        VMSTATE_BOOL(driver_version_written, GoldfishLegacyPipeState),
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

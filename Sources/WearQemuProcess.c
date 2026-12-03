/*
 * In-process QEMU runner adapted from UTM's QEMULauncher/Bootstrap.c
 * at https://github.com/utmapp/UTM, commit
 * 3d4b8d8cb1ce93a8b1a9610695c12487685f0c15.
 *
 * Copyright © 2021 osy. Licensed under the Apache License, Version 2.0.
 */
#include "WearQemuProcess.h"

#include <dlfcn.h>
#include <errno.h>
#include <pthread.h>
#include <pthread/qos.h>
#include <stdarg.h>
#include <stdbool.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>

extern char **environ;

typedef int (*QemuInitFn)(int, const char *[], const char *[]);
typedef void (*QemuMainLoopFn)(void);
typedef void (*QemuCleanupFn)(void);

typedef struct {
    QemuInitFn init_fn;
    QemuMainLoopFn loop_fn;
    QemuCleanupFn cleanup_fn;
} WCQemuEntrypoints;

struct WCQemuProcess {
    pthread_mutex_t mutex;
    pthread_cond_t condition;
    pthread_t thread;
    bool thread_created;
    bool running;
    bool finished;
    int last_exit_status;
    void *dylib_handle;
    WCQemuEntrypoints entrypoints;
    int argc;
    char **argv;
    char *framebuffer_path;
};

static void set_error(char *buffer, size_t capacity, const char *format, ...)
{
    va_list args;

    if (!buffer || capacity == 0) {
        return;
    }
    va_start(args, format);
    (void)vsnprintf(buffer, capacity, format, args);
    va_end(args);
}

static void free_arguments(WCQemuProcess *process)
{
    int index;

    if (!process || !process->argv) {
        return;
    }
    for (index = 0; index < process->argc; index++) {
        free(process->argv[index]);
    }
    free(process->argv);
    process->argv = NULL;
    process->argc = 0;
}

static int copy_arguments(WCQemuProcess *process, int argc, const char *argv[])
{
    int index;

    process->argv = calloc((size_t)argc + 1u, sizeof(*process->argv));
    if (!process->argv) {
        return -1;
    }
    process->argc = argc;
    for (index = 0; index < argc; index++) {
        process->argv[index] = strdup(argv[index] ? argv[index] : "");
        if (!process->argv[index]) {
            free_arguments(process);
            return -1;
        }
    }
    return 0;
}

static int load_qemu(const char *path, void **handle, WCQemuEntrypoints *entrypoints,
                     char *error_message, size_t error_capacity)
{
    const char *loader_error;
    void *symbol;

    (void)dlerror();
    *handle = dlopen(path, RTLD_LOCAL | RTLD_LAZY | RTLD_FIRST);
    if (!*handle) {
        loader_error = dlerror();
        set_error(error_message, error_capacity, "Cannot load QEMU runtime: %s",
                  loader_error ? loader_error : "unknown dlopen error");
        return -1;
    }

    (void)dlerror();
    symbol = dlsym(*handle, "qemu_init");
    memcpy(&entrypoints->init_fn, &symbol, sizeof(entrypoints->init_fn));
    symbol = dlsym(*handle, "qemu_main_loop");
    memcpy(&entrypoints->loop_fn, &symbol, sizeof(entrypoints->loop_fn));
    symbol = dlsym(*handle, "qemu_cleanup");
    memcpy(&entrypoints->cleanup_fn, &symbol, sizeof(entrypoints->cleanup_fn));

    if (!entrypoints->init_fn || !entrypoints->loop_fn || !entrypoints->cleanup_fn) {
        loader_error = dlerror();
        set_error(error_message, error_capacity,
                  "QEMU runtime must export qemu_init, qemu_main_loop and qemu_cleanup: %s",
                  loader_error ? loader_error : "required symbol missing");
        (void)dlclose(*handle);
        *handle = NULL;
        return -1;
    }
    return 0;
}

static void *run_qemu_thread(void *opaque)
{
    WCQemuProcess *process = (WCQemuProcess *)opaque;
    int exit_status = 0;
    const char *previous_framebuffer;
    char *saved_framebuffer = NULL;
    bool had_previous_framebuffer = false;

    (void)pthread_set_qos_class_self_np(QOS_CLASS_USER_INTERACTIVE, 0);

    previous_framebuffer = getenv("WEARCORE_FB_PATH");
    if (previous_framebuffer) {
        saved_framebuffer = strdup(previous_framebuffer);
        had_previous_framebuffer = saved_framebuffer != NULL;
    }

    if (process->framebuffer_path && process->framebuffer_path[0]) {
        if (setenv("WEARCORE_FB_PATH", process->framebuffer_path, 1) != 0) {
            exit_status = errno ? errno : 1;
            goto finished;
        }
    } else {
        (void)unsetenv("WEARCORE_FB_PATH");
    }

    /*
     * UTM's in-process path uses this exact order. Unlike its process helper,
     * this runner never calls main(), exit(), fork(), waitpid(), or kill().
     * QMP is responsible for requesting a graceful QEMU main-loop shutdown.
     */
    exit_status = process->entrypoints.init_fn(
        process->argc,
        (const char **)process->argv,
        (const char **)environ
    );
    if (exit_status == 0) {
        process->entrypoints.loop_fn();
        process->entrypoints.cleanup_fn();
    }

finished:
    if (had_previous_framebuffer) {
        (void)setenv("WEARCORE_FB_PATH", saved_framebuffer, 1);
    } else {
        (void)unsetenv("WEARCORE_FB_PATH");
    }
    free(saved_framebuffer);

    (void)pthread_mutex_lock(&process->mutex);
    process->last_exit_status = exit_status;
    process->running = false;
    process->finished = true;
    (void)pthread_cond_broadcast(&process->condition);
    (void)pthread_mutex_unlock(&process->mutex);
    return NULL;
}

WCQemuProcess *wc_qemu_process_create(void)
{
    WCQemuProcess *process = calloc(1, sizeof(*process));
    int result;

    if (!process) {
        return NULL;
    }
    result = pthread_mutex_init(&process->mutex, NULL);
    if (result != 0) {
        free(process);
        errno = result;
        return NULL;
    }
    result = pthread_cond_init(&process->condition, NULL);
    if (result != 0) {
        (void)pthread_mutex_destroy(&process->mutex);
        free(process);
        errno = result;
        return NULL;
    }
    return process;
}

int wc_qemu_process_start(WCQemuProcess *process,
                          const char *dylib_path,
                          const char *framebuffer_path,
                          int argc,
                          const char *argv[],
                          char *error_message,
                          size_t error_capacity)
{
    void *dylib_handle = NULL;
    WCQemuEntrypoints entrypoints = { 0 };
    int result;

    if (!process || !dylib_path || !dylib_path[0] || argc < 1 || !argv || !argv[0]) {
        set_error(error_message, error_capacity, "Invalid QEMU in-process arguments");
        errno = EINVAL;
        return -1;
    }

    (void)pthread_mutex_lock(&process->mutex);
    if (process->running || process->thread_created || process->dylib_handle) {
        (void)pthread_mutex_unlock(&process->mutex);
        set_error(error_message, error_capacity, "QEMU runtime handle is already in use");
        errno = EBUSY;
        return -1;
    }
    (void)pthread_mutex_unlock(&process->mutex);

    if (load_qemu(dylib_path, &dylib_handle, &entrypoints,
                  error_message, error_capacity) != 0) {
        return -1;
    }

    if (copy_arguments(process, argc, argv) != 0) {
        set_error(error_message, error_capacity, "Cannot copy QEMU argument memory");
        (void)dlclose(dylib_handle);
        return -1;
    }

    if (framebuffer_path && framebuffer_path[0]) {
        process->framebuffer_path = strdup(framebuffer_path);
        if (!process->framebuffer_path) {
            set_error(error_message, error_capacity, "Cannot copy QEMU framebuffer path");
            free_arguments(process);
            (void)dlclose(dylib_handle);
            return -1;
        }
    }

    (void)pthread_mutex_lock(&process->mutex);
    process->dylib_handle = dylib_handle;
    process->entrypoints = entrypoints;
    process->last_exit_status = 0;
    process->finished = false;
    process->running = true;
    (void)pthread_mutex_unlock(&process->mutex);

    result = pthread_create(&process->thread, NULL, run_qemu_thread, process);
    if (result != 0) {
        (void)pthread_mutex_lock(&process->mutex);
        process->running = false;
        process->dylib_handle = NULL;
        memset(&process->entrypoints, 0, sizeof(process->entrypoints));
        (void)pthread_mutex_unlock(&process->mutex);
        free_arguments(process);
        free(process->framebuffer_path);
        process->framebuffer_path = NULL;
        (void)dlclose(dylib_handle);
        set_error(error_message, error_capacity, "Cannot create QEMU runner thread: %s",
                  strerror(result));
        errno = result;
        return -1;
    }

    (void)pthread_mutex_lock(&process->mutex);
    process->thread_created = true;
    (void)pthread_mutex_unlock(&process->mutex);
    return 0;
}

/* Called only after the QEMU thread reports completion. */
static int join_finished_thread(WCQemuProcess *process)
{
    pthread_t thread;
    bool should_join = false;
    int result;

    (void)pthread_mutex_lock(&process->mutex);
    if (process->thread_created && process->finished) {
        thread = process->thread;
        process->thread_created = false;
        should_join = true;
    }
    (void)pthread_mutex_unlock(&process->mutex);

    if (should_join) {
        result = pthread_join(thread, NULL);
        if (result != 0) {
            errno = result;
            return -1;
        }
        free_arguments(process);
        free(process->framebuffer_path);
        process->framebuffer_path = NULL;
    }
    return 0;
}

int wc_qemu_process_poll(WCQemuProcess *process, int *exit_status)
{
    bool running;
    int status;

    if (!process) {
        errno = EINVAL;
        return -1;
    }

    (void)pthread_mutex_lock(&process->mutex);
    running = process->running;
    status = process->last_exit_status;
    (void)pthread_mutex_unlock(&process->mutex);

    if (running) {
        return 1;
    }
    if (join_finished_thread(process) != 0) {
        return -1;
    }
    if (exit_status) {
        *exit_status = status;
    }
    return 0;
}

int wc_qemu_process_stop(WCQemuProcess *process)
{
    struct timespec deadline;
    int result = 0;
    if (!process) {
        errno = EINVAL;
        return -1;
    }

    if (clock_gettime(CLOCK_REALTIME, &deadline) != 0) {
        return -1;
    }
    deadline.tv_sec += 10;

    (void)pthread_mutex_lock(&process->mutex);
    while (process->running) {
        result = pthread_cond_timedwait(&process->condition, &process->mutex, &deadline);
        if (result == ETIMEDOUT) {
            (void)pthread_mutex_unlock(&process->mutex);
            errno = ETIMEDOUT;
            return -1;
        }
        if (result != 0) {
            (void)pthread_mutex_unlock(&process->mutex);
            errno = result;
            return -1;
        }
    }
    (void)pthread_mutex_unlock(&process->mutex);
    return join_finished_thread(process);
}

int wc_qemu_framebuffer_copy(const void *mapping,
                             size_t mapping_size,
                             uint32_t *width,
                             uint32_t *height,
                             uint32_t *stride,
                             uint32_t *pixel_format,
                             uint64_t *sequence,
                             void *pixel_output,
                             size_t output_capacity)
{
    const WCFBSharedHeader *header;
    uint64_t first_sequence;
    uint64_t second_sequence;
    uint64_t byte_count;

    if (!mapping || mapping_size < WEARCORE_FB_HEADER_SIZE ||
        !width || !height || !stride || !pixel_format || !sequence ||
        !pixel_output) {
        errno = EINVAL;
        return -1;
    }

    header = (const WCFBSharedHeader *)mapping;
    if (header->magic != WEARCORE_FB_MAGIC) {
        return 0;
    }

    first_sequence = __atomic_load_n(&header->sequence, __ATOMIC_ACQUIRE);
    if (first_sequence == 0 || (first_sequence & 1u)) {
        return 0;
    }

    if (header->width == 0 || header->height == 0 ||
        header->width > 2048 || header->height > 2048 ||
        header->stride < header->width * 4u ||
        header->pixel_format != WEARCORE_FB_PIXEL_FORMAT_BGRA8888) {
        return -1;
    }

    byte_count = (uint64_t)header->stride * header->height;
    if (byte_count > WEARCORE_FB_CAPACITY ||
        byte_count > mapping_size - WEARCORE_FB_HEADER_SIZE ||
        byte_count > output_capacity) {
        return -1;
    }

    memcpy(pixel_output,
           (const uint8_t *)mapping + WEARCORE_FB_HEADER_SIZE,
           (size_t)byte_count);
    __atomic_thread_fence(__ATOMIC_ACQUIRE);
    second_sequence = __atomic_load_n(&header->sequence, __ATOMIC_ACQUIRE);
    if (first_sequence != second_sequence || (second_sequence & 1u)) {
        return 0;
    }

    *width = header->width;
    *height = header->height;
    *stride = header->stride;
    *pixel_format = header->pixel_format;
    *sequence = second_sequence;
    return 1;
}


void wc_qemu_process_destroy(WCQemuProcess *process)
{
    if (!process) {
        return;
    }

    /*
     * Never unload a QEMU dylib while its main-loop thread may still be using
     * it. The caller must send QMP "quit" first; on timeout, retain the handle
     * rather than freeing live thread state.
     */
    (void)pthread_mutex_lock(&process->mutex);
    if (process->running) {
        (void)pthread_mutex_unlock(&process->mutex);
        return;
    }
    (void)pthread_mutex_unlock(&process->mutex);
    if (wc_qemu_process_stop(process) != 0) {
        return;
    }

    if (process->dylib_handle) {
        (void)dlclose(process->dylib_handle);
        process->dylib_handle = NULL;
    }
    free_arguments(process);
    free(process->framebuffer_path);
    (void)pthread_cond_destroy(&process->condition);
    (void)pthread_mutex_destroy(&process->mutex);
    free(process);
}

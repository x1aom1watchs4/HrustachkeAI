/*
 * QEMU process launcher derived from UTM's QEMULauncher/Bootstrap.c
 * at https://github.com/utmapp/UTM, commit
 * 3d4b8d8cb1ce93a8b1a9610695c12487685f0c15.
 *
 * Copyright © 2021 osy. Licensed under the Apache License, Version 2.0.
 * Local changes: parent-owned pipes, process polling, stop and cleanup API.
 */
#include "WearQemuProcess.h"

#include <dlfcn.h>
#include <errno.h>
#include <fcntl.h>
#include <pthread.h>
#include <pthread/qos.h>
#include <signal.h>
#include <stdarg.h>
#include <stdbool.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/event.h>
#include <sys/wait.h>
#include <time.h>
#include <unistd.h>

extern char **environ;

typedef int (*QemuMainFn)(int, const char *[]);
typedef int (*QemuInitFn)(int, const char *[], const char *[]);
typedef void (*QemuMainLoopFn)(void);
typedef void (*QemuCleanupFn)(void);

typedef struct {
    QemuMainFn main_fn;
    QemuInitFn init_fn;
    QemuMainLoopFn loop_fn;
    QemuCleanupFn cleanup_fn;
} WCQemuEntrypoints;

struct WCQemuProcess {
    pid_t pid;
    int stdin_fd;
    int stdout_fd;
    int stderr_fd;
    void *dylib_handle;
    bool running;
    int last_exit_status;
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

static void close_fd(int *fd)
{
    if (fd && *fd >= 0) {
        (void)close(*fd);
        *fd = -1;
    }
}

static int make_pipe(int descriptors[2], bool nonblocking_read)
{
    int flags;

    if (pipe(descriptors) != 0) {
        return -1;
    }
    (void)fcntl(descriptors[0], F_SETFD, FD_CLOEXEC);
    (void)fcntl(descriptors[1], F_SETFD, FD_CLOEXEC);

    if (nonblocking_read) {
        flags = fcntl(descriptors[0], F_GETFL, 0);
        if (flags < 0 || fcntl(descriptors[0], F_SETFL, flags | O_NONBLOCK) < 0) {
            int saved_errno = errno;
            (void)close(descriptors[0]);
            (void)close(descriptors[1]);
            errno = saved_errno;
            return -1;
        }
    }
    return 0;
}

static int load_qemu(const char *path, void **handle, WCQemuEntrypoints *entrypoints,
                     char *error_message, size_t error_capacity)
{
    const char *loader_error;

    (void)dlerror();
    *handle = dlopen(path, RTLD_LOCAL | RTLD_LAZY | RTLD_FIRST);
    if (!*handle) {
        loader_error = dlerror();
        set_error(error_message, error_capacity, "Cannot load QEMU runtime: %s",
                  loader_error ? loader_error : "unknown dlopen error");
        return -1;
    }

    (void)dlerror();
    {
        void *symbol = dlsym(*handle, "main");
        memcpy(&entrypoints->main_fn, &symbol, sizeof(entrypoints->main_fn));
        symbol = dlsym(*handle, "qemu_init");
        memcpy(&entrypoints->init_fn, &symbol, sizeof(entrypoints->init_fn));
        symbol = dlsym(*handle, "qemu_main_loop");
        memcpy(&entrypoints->loop_fn, &symbol, sizeof(entrypoints->loop_fn));
        symbol = dlsym(*handle, "qemu_cleanup");
        memcpy(&entrypoints->cleanup_fn, &symbol, sizeof(entrypoints->cleanup_fn));
    }

    if (!entrypoints->main_fn &&
        (!entrypoints->init_fn || !entrypoints->loop_fn || !entrypoints->cleanup_fn)) {
        loader_error = dlerror();
        set_error(error_message, error_capacity,
                  "QEMU runtime exports neither main nor the qemu_init/qemu_main_loop/qemu_cleanup API: %s",
                  loader_error ? loader_error : "required symbol missing");
        (void)dlclose(*handle);
        *handle = NULL;
        return -1;
    }
    return 0;
}

/* The child must not outlive the app process that owns its VM files and UI. */
static void *watch_parent_termination(void *unused)
{
    pid_t parent_pid = getppid();
    int queue_fd;
    struct kevent event;

    (void)unused;
    queue_fd = kqueue();
    if (queue_fd >= 0) {
        EV_SET(&event, (uintptr_t)parent_pid, EVFILT_PROC, EV_ADD, NOTE_EXIT, 0, NULL);
        if (kevent(queue_fd, &event, 1, &event, 1, NULL) > 0) {
            _exit(0);
        }
        (void)close(queue_fd);
    }

    for (;;) {
        struct timespec pause_time = { 0, 250000000 };
        if (getppid() != parent_pid) {
            _exit(0);
        }
        (void)nanosleep(&pause_time, NULL);
    }
}

static void run_qemu_child(const WCQemuEntrypoints *entrypoints,
                           int argc,
                           const char *argv[],
                           const char *framebuffer_path)
{
    pthread_t watcher;

    if (framebuffer_path && framebuffer_path[0]) {
        if (setenv("WEARCORE_FB_PATH", framebuffer_path, 1) != 0) {
            _exit(125);
        }
    } else {
        (void)unsetenv("WEARCORE_FB_PATH");
    }

    /*
     * Match UTM's QEMULauncher/Bootstrap.c startup order: set QoS, run
     * qemu_init when exported, install the parent watcher, then enter main()
     * or qemu_main_loop()/qemu_cleanup().
     */
    (void)pthread_set_qos_class_self_np(QOS_CLASS_USER_INTERACTIVE, 0);

    if (entrypoints->init_fn) {
        (void)entrypoints->init_fn(argc, argv, (const char **)environ);
    }

    if (pthread_create(&watcher, NULL, watch_parent_termination, NULL) == 0) {
        (void)pthread_detach(watcher);
    }

    if (entrypoints->main_fn) {
        exit(entrypoints->main_fn(argc, argv));
    }

    entrypoints->loop_fn();
    entrypoints->cleanup_fn();
    exit(0);
}

WCQemuProcess *wc_qemu_process_create(void)
{
    WCQemuProcess *process = calloc(1, sizeof(*process));

    if (!process) {
        return NULL;
    }
    process->pid = -1;
    process->stdin_fd = -1;
    process->stdout_fd = -1;
    process->stderr_fd = -1;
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
    int input_pipe[2] = { -1, -1 };
    int output_pipe[2] = { -1, -1 };
    int error_pipe[2] = { -1, -1 };
    WCQemuEntrypoints entrypoints = { 0 };
    void *dylib_handle = NULL;
    pid_t child_pid;

    if (!process || !dylib_path || !dylib_path[0] || argc < 1 || !argv || !argv[0]) {
        set_error(error_message, error_capacity, "Invalid QEMU process arguments");
        return -1;
    }
    if (process->running || process->dylib_handle) {
        set_error(error_message, error_capacity, "QEMU process handle is already in use");
        return -1;
    }

    if (load_qemu(dylib_path, &dylib_handle, &entrypoints,
                  error_message, error_capacity) != 0) {
        return -1;
    }
    if (make_pipe(input_pipe, false) != 0 ||
        make_pipe(output_pipe, true) != 0 ||
        make_pipe(error_pipe, true) != 0) {
        int saved_errno = errno;
        set_error(error_message, error_capacity, "Cannot create QEMU console pipes: %s",
                  strerror(saved_errno));
        close_fd(&input_pipe[0]);
        close_fd(&input_pipe[1]);
        close_fd(&output_pipe[0]);
        close_fd(&output_pipe[1]);
        close_fd(&error_pipe[0]);
        close_fd(&error_pipe[1]);
        (void)dlclose(dylib_handle);
        return -1;
    }

    child_pid = fork();
    if (child_pid < 0) {
        int saved_errno = errno;
        set_error(error_message, error_capacity, "Cannot fork QEMU process: %s",
                  strerror(saved_errno));
        close_fd(&input_pipe[0]);
        close_fd(&input_pipe[1]);
        close_fd(&output_pipe[0]);
        close_fd(&output_pipe[1]);
        close_fd(&error_pipe[0]);
        close_fd(&error_pipe[1]);
        (void)dlclose(dylib_handle);
        return -1;
    }

    if (child_pid == 0) {
        close_fd(&input_pipe[1]);
        close_fd(&output_pipe[0]);
        close_fd(&error_pipe[0]);

        if (dup2(input_pipe[0], STDIN_FILENO) < 0 ||
            dup2(output_pipe[1], STDOUT_FILENO) < 0 ||
            dup2(error_pipe[1], STDERR_FILENO) < 0) {
            _exit(126);
        }
        close_fd(&input_pipe[0]);
        close_fd(&output_pipe[1]);
        close_fd(&error_pipe[1]);

        run_qemu_child(&entrypoints, argc, argv, framebuffer_path);
    }

    close_fd(&input_pipe[0]);
    close_fd(&output_pipe[1]);
    close_fd(&error_pipe[1]);

    process->pid = child_pid;
    process->stdin_fd = input_pipe[1];
    process->stdout_fd = output_pipe[0];
    process->stderr_fd = error_pipe[0];
    process->dylib_handle = dylib_handle;
    process->running = true;
    process->last_exit_status = 0;
    return 0;
}

pid_t wc_qemu_process_pid(const WCQemuProcess *process)
{
    return process ? process->pid : -1;
}

int wc_qemu_process_stdout_fd(const WCQemuProcess *process)
{
    return process ? process->stdout_fd : -1;
}

int wc_qemu_process_stderr_fd(const WCQemuProcess *process)
{
    return process ? process->stderr_fd : -1;
}

int wc_qemu_process_stdin_fd(const WCQemuProcess *process)
{
    return process ? process->stdin_fd : -1;
}

int wc_qemu_process_poll(WCQemuProcess *process, int *exit_status)
{
    int status;
    pid_t result;

    if (!process) {
        errno = EINVAL;
        return -1;
    }
    if (!process->running) {
        if (exit_status) {
            *exit_status = process->last_exit_status;
        }
        return 0;
    }

    do {
        result = waitpid(process->pid, &status, WNOHANG);
    } while (result < 0 && errno == EINTR);

    if (result == 0) {
        return 1;
    }
    if (result < 0) {
        if (errno == ECHILD) {
            /* The child was reaped elsewhere; its real exit status is unknown. */
            process->running = false;
            process->last_exit_status = -1;
            if (exit_status) {
                *exit_status = -1;
            }
            return 0;
        }
        return -1;
    }

    process->running = false;
    process->last_exit_status = WIFEXITED(status) ? WEXITSTATUS(status)
                                                  : 128 + WTERMSIG(status);
    if (exit_status) {
        *exit_status = process->last_exit_status;
    }
    return 0;
}

int wc_qemu_process_stop(WCQemuProcess *process)
{
    struct timespec pause_time = { 0, 20000000 };
    int status = 0;
    int attempt;

    if (!process) {
        errno = EINVAL;
        return -1;
    }
    if (!process->running) {
        return 0;
    }

    if (kill(process->pid, SIGTERM) != 0 && errno != ESRCH) {
        return -1;
    }

    for (attempt = 0; attempt < 75; attempt++) {
        pid_t result = waitpid(process->pid, &status, WNOHANG);
        if (result == process->pid) {
            process->running = false;
            process->last_exit_status = WIFEXITED(status) ? WEXITSTATUS(status)
                                                          : 128 + SIGTERM;
            return 0;
        }
        if (result < 0 && errno == ECHILD) {
            /* The polling path already reaped the child; status is undefined. */
            process->running = false;
            process->last_exit_status = -1;
            return 0;
        }
        if (result < 0 && errno != EINTR) {
            return -1;
        }
        (void)nanosleep(&pause_time, NULL);
    }

    if (kill(process->pid, SIGKILL) != 0 && errno != ESRCH) {
        return -1;
    }

    {
        pid_t waited;
        do {
            waited = waitpid(process->pid, &status, 0);
        } while (waited < 0 && errno == EINTR);

        process->running = false;
        if (waited == process->pid) {
            process->last_exit_status = WIFEXITED(status) ? WEXITSTATUS(status)
                                                          : 128 + SIGKILL;
        } else if (waited < 0 && errno == ECHILD) {
            process->last_exit_status = -1;
        } else {
            return -1;
        }
    }
    return 0;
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
    (void)wc_qemu_process_stop(process);
    close_fd(&process->stdin_fd);
    close_fd(&process->stdout_fd);
    close_fd(&process->stderr_fd);
    if (process->dylib_handle) {
        (void)dlclose(process->dylib_handle);
        process->dylib_handle = NULL;
    }
    free(process);
}

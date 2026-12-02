#define _DARWIN_C_SOURCE 1
#include "WearQemuProcess.h"

#include <errno.h>
#include <signal.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>
#include <sys/wait.h>
#include <unistd.h>

static int read_until(WCQemuProcess *process, const char *needle,
                      char *output, size_t capacity, int timeout_ms)
{
    int fd = wc_qemu_process_stdout_fd(process);
    size_t used = strlen(output);
    int elapsed = 0;

    while (elapsed < timeout_ms && used + 1 < capacity) {
        char chunk[128];
        ssize_t count = read(fd, chunk, sizeof(chunk) - 1);
        if (count > 0) {
            chunk[count] = '\0';
            if ((size_t)count > capacity - used - 1) {
                count = (ssize_t)(capacity - used - 1);
                chunk[count] = '\0';
            }
            memcpy(output + used, chunk, (size_t)count);
            used += (size_t)count;
            output[used] = '\0';
            if (strstr(output, needle)) {
                return 1;
            }
        } else if (count == 0) {
            return 0;
        } else if (errno != EAGAIN && errno != EINTR) {
            return -1;
        }
        { const struct timespec delay = { 0, 10000000 }; (void)nanosleep(&delay, NULL); }
        elapsed += 10;
    }
    return 0;
}

static int drain_until_eof(WCQemuProcess *process, char *output, size_t capacity)
{
    int fd = wc_qemu_process_stdout_fd(process);
    size_t used = strlen(output);
    int elapsed = 0;

    while (elapsed < 5000 && used + 1 < capacity) {
        char chunk[128];
        ssize_t count = read(fd, chunk, sizeof(chunk) - 1);
        if (count > 0) {
            chunk[count] = '\0';
            if ((size_t)count > capacity - used - 1) {
                count = (ssize_t)(capacity - used - 1);
                chunk[count] = '\0';
            }
            memcpy(output + used, chunk, (size_t)count);
            used += (size_t)count;
            output[used] = '\0';
        } else if (count == 0) {
            return 1;
        } else if (errno != EAGAIN && errno != EINTR) {
            return -1;
        }
        { const struct timespec delay = { 0, 10000000 }; (void)nanosleep(&delay, NULL); }
        elapsed += 10;
    }
    return 0;
}

static int check_normal_exit(const char *library_path)
{
    WCQemuProcess *process = wc_qemu_process_create();
    const char *argv[] = { "qemu-system-arm", "-machine", "goldfish-wear" };
    char error[512] = { 0 };
    char output[1024] = { 0 };
    int exit_status = -1;
    int poll_result;
    int result = 1;

    if (!process) {
        fprintf(stderr, "cannot allocate process handle\n");
        return 1;
    }
    if (setenv("WC_QEMU_TEST_HANG", "0", 1) != 0 ||
        wc_qemu_process_start(process, library_path, NULL, 3, argv,
                              error, sizeof(error)) != 0) {
        fprintf(stderr, "normal launch failed: %s\n", error);
        goto done;
    }
    if (!drain_until_eof(process, output, sizeof(output))) {
        fprintf(stderr, "QEMU stub did not close its serial pipe\n");
        goto done;
    }
    poll_result = wc_qemu_process_poll(process, &exit_status);
    if (poll_result != 0 || exit_status != 0 ||
        !strstr(output, "qemu-init") ||
        !strstr(output, "guest-uart-ready") ||
        !strstr(output, "qemu-cleanup")) {
        fprintf(stderr, "normal run did not complete as expected (poll=%d, exit=%d): %s\n",
                poll_result, exit_status, output);
        goto done;
    }
    result = 0;

done:
    wc_qemu_process_destroy(process);
    return result;
}

static int check_stop(const char *library_path)
{
    WCQemuProcess *process = wc_qemu_process_create();
    const char *argv[] = { "qemu-system-arm", "-machine", "goldfish-wear" };
    char error[512] = { 0 };
    char output[1024] = { 0 };
    int result = 1;

    if (!process) {
        fprintf(stderr, "cannot allocate stop-test process handle\n");
        return 1;
    }
    if (setenv("WC_QEMU_TEST_HANG", "1", 1) != 0 ||
        wc_qemu_process_start(process, library_path, NULL, 3, argv,
                              error, sizeof(error)) != 0) {
        fprintf(stderr, "stop-test launch failed: %s\n", error);
        goto done;
    }
    if (!read_until(process, "guest-uart-ready", output, sizeof(output), 3000)) {
        fprintf(stderr, "QEMU stub did not reach its running state: %s\n", output);
        goto done;
    }
    if (wc_qemu_process_stop(process) != 0) {
        fprintf(stderr, "QEMU stop request failed\n");
        goto done;
    }
    result = 0;

done:
    wc_qemu_process_destroy(process);
    return result;
}


static int check_already_reaped_stop(const char *library_path)
{
    WCQemuProcess *process = wc_qemu_process_create();
    const char *argv[] = { "qemu-system-arm", "-machine", "goldfish-wear" };
    char error[512] = { 0 };
    char output[1024] = { 0 };
    int status = 0;
    pid_t pid;
    int result = 1;

    if (!process) {
        fprintf(stderr, "cannot allocate already-reaped test process handle\n");
        return 1;
    }
    if (setenv("WC_QEMU_TEST_HANG", "1", 1) != 0 ||
        wc_qemu_process_start(process, library_path, NULL, 3, argv,
                              error, sizeof(error)) != 0) {
        fprintf(stderr, "already-reaped launch failed: %s\n", error);
        goto done;
    }
    if (!read_until(process, "guest-uart-ready", output, sizeof(output), 3000)) {
        fprintf(stderr, "QEMU stub did not reach running state: %s\n", output);
        goto done;
    }

    pid = wc_qemu_process_pid(process);
    if (kill(pid, SIGTERM) != 0 || waitpid(pid, &status, 0) != pid) {
        fprintf(stderr, "could not externally reap QEMU test child\n");
        goto done;
    }
    if (wc_qemu_process_stop(process) != 0) {
        fprintf(stderr, "stop failed after child was already reaped\n");
        goto done;
    }
    result = 0;

done:
    wc_qemu_process_destroy(process);
    return result;
}



static int check_already_reaped_poll(const char *library_path)
{
    WCQemuProcess *process = wc_qemu_process_create();
    const char *argv[] = { "qemu-system-arm", "-machine", "goldfish-wear" };
    char error[512] = { 0 };
    char output[1024] = { 0 };
    int status = 0;
    int exit_status = 0;
    pid_t pid;
    int poll_result;
    int result = 1;

    if (!process) {
        fprintf(stderr, "cannot allocate already-reaped poll process handle\\n");
        return 1;
    }
    if (setenv("WC_QEMU_TEST_HANG", "1", 1) != 0 ||
        wc_qemu_process_start(process, library_path, NULL, 3, argv,
                              error, sizeof(error)) != 0) {
        fprintf(stderr, "already-reaped poll launch failed: %s\\n", error);
        goto done;
    }
    if (!read_until(process, "guest-uart-ready", output, sizeof(output), 3000)) {
        fprintf(stderr, "QEMU stub did not reach running state: %s\\n", output);
        goto done;
    }

    pid = wc_qemu_process_pid(process);
    if (kill(pid, SIGTERM) != 0 || waitpid(pid, &status, 0) != pid) {
        fprintf(stderr, "could not externally reap QEMU poll-test child\\n");
        goto done;
    }
    poll_result = wc_qemu_process_poll(process, &exit_status);
    if (poll_result != 0 || exit_status != -1) {
        fprintf(stderr, "poll did not report unknown reaped-child status (poll=%d, exit=%d)\\n",
                poll_result, exit_status);
        goto done;
    }
    result = 0;

done:
    wc_qemu_process_destroy(process);
    return result;
}

static int check_framebuffer_copy(void)
{
    size_t mapping_size = WEARCORE_FB_HEADER_SIZE + 64;
    _Alignas(WCFBSharedHeader) uint8_t mapping[WEARCORE_FB_HEADER_SIZE + 64] = { 0 };
    uint8_t output[64] = { 0 };
    WCFBSharedHeader *header = (WCFBSharedHeader *)mapping;
    uint32_t width = 0, height = 0, stride = 0, format = 0;
    uint64_t sequence = 0;
    const uint8_t expected[16] = {
        1, 2, 3, 4, 5, 6, 7, 8,
        9, 10, 11, 12, 13, 14, 15, 16
    };

    header->magic = WEARCORE_FB_MAGIC;
    header->width = 2;
    header->height = 2;
    header->stride = 8;
    header->pixel_format = WEARCORE_FB_PIXEL_FORMAT_BGRA8888;
    header->sequence = 2;
    memcpy(mapping + WEARCORE_FB_HEADER_SIZE, expected, sizeof(expected));

    if (wc_qemu_framebuffer_copy(mapping, mapping_size, &width, &height,
                                 &stride, &format, &sequence,
                                 output, sizeof(output)) != 1 ||
        width != 2 || height != 2 || stride != 8 ||
        format != WEARCORE_FB_PIXEL_FORMAT_BGRA8888 ||
        sequence != 2 || memcmp(output, expected, sizeof(expected)) != 0) {
        fprintf(stderr, "framebuffer reader did not copy a valid frame\n");
        return 1;
    }

    header->sequence = 3;
    if (wc_qemu_framebuffer_copy(mapping, mapping_size, &width, &height,
                                 &stride, &format, &sequence,
                                 output, sizeof(output)) != 0) {
        fprintf(stderr, "framebuffer reader accepted an in-progress frame\n");
        return 1;
    }

    header->sequence = 4;
    header->magic = 0;
    if (wc_qemu_framebuffer_copy(mapping, mapping_size, &width, &height,
                                 &stride, &format, &sequence,
                                 output, sizeof(output)) != 0) {
        fprintf(stderr, "framebuffer reader accepted an invalid magic value\n");
        return 1;
    }

    header->magic = WEARCORE_FB_MAGIC;
    header->width = 2049;
    if (wc_qemu_framebuffer_copy(mapping, mapping_size, &width, &height,
                                 &stride, &format, &sequence,
                                 output, sizeof(output)) != -1) {
        fprintf(stderr, "framebuffer reader accepted unsafe dimensions\n");
        return 1;
    }

    return 0;
}


static int check_main_entrypoint(const char *library_path)
{
    WCQemuProcess *process = wc_qemu_process_create();
    const char *argv[] = { "qemu-system-arm", "-machine", "goldfish-wear" };
    char error[512] = { 0 };
    char output[1024] = { 0 };
    int exit_status = -1;
    int poll_result;
    int result = 1;

    if (!process) {
        fprintf(stderr, "cannot allocate main-entrypoint process handle\n");
        return 1;
    }
    if (setenv("WC_QEMU_TEST_HANG", "0", 1) != 0 ||
        wc_qemu_process_start(process, library_path, NULL, 3, argv,
                              error, sizeof(error)) != 0) {
        fprintf(stderr, "main-entrypoint launch failed: %s\n", error);
        goto done;
    }
    if (!drain_until_eof(process, output, sizeof(output))) {
        fprintf(stderr, "main-entrypoint stub did not close its serial pipe\n");
        goto done;
    }
    poll_result = wc_qemu_process_poll(process, &exit_status);
    if (poll_result != 0 || exit_status != 0 ||
        !strstr(output, "qemu-init") ||
        !strstr(output, "qemu-main") ||
        strstr(output, "guest-uart-ready") ||
        strstr(output, "qemu-cleanup")) {
        fprintf(stderr, "UTM init/main entrypoint order was incorrect (poll=%d, exit=%d): %s\n",
                poll_result, exit_status, output);
        goto done;
    }
    result = 0;

done:
    wc_qemu_process_destroy(process);
    return result;
}

int main(int argc, char **argv)
{
    if (argc != 3) {
        fprintf(stderr, "usage: test-wear-qemu-process PATH_TO_INIT_DYLIB PATH_TO_MAIN_DYLIB\n");
        return 2;
    }
    if (check_framebuffer_copy() != 0 ||
        check_normal_exit(argv[1]) != 0 ||
        check_main_entrypoint(argv[2]) != 0 ||
        check_stop(argv[1]) != 0 ||
        check_already_reaped_stop(argv[1]) != 0 ||\n        check_already_reaped_poll(argv[1]) != 0) {
        return 1;
    }
    puts("PASS: QEMU init/main paths, process lifecycle, UART pipe, stop/reap edge cases, and framebuffer protocol.");
    return 0;
}

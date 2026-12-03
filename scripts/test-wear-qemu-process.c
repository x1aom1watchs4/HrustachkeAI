#define _DARWIN_C_SOURCE 1
#include "WearQemuProcess.h"

#include <errno.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>
#include <unistd.h>

static int make_log_path(char *path, size_t capacity)
{
    int fd;

    if (!path || capacity < 32) {
        return -1;
    }
    (void)snprintf(path, capacity, "/tmp/wearcore-qemu-test-XXXXXX");
    fd = mkstemp(path);
    if (fd < 0) {
        return -1;
    }
    (void)close(fd);
    return 0;
}

static int read_log(const char *path, char *buffer, size_t capacity)
{
    FILE *stream;
    size_t count;

    stream = fopen(path, "r");
    if (!stream) {
        return -1;
    }
    count = fread(buffer, 1, capacity - 1, stream);
    buffer[count] = '\0';
    (void)fclose(stream);
    return 0;
}

static int wait_for_exit(WCQemuProcess *process, int timeout_ms, int *exit_status)
{
    int elapsed = 0;

    while (elapsed <= timeout_ms) {
        int result = wc_qemu_process_poll(process, exit_status);
        if (result == 0) {
            return 1;
        }
        if (result < 0) {
            return -1;
        }
        {
            const struct timespec delay = { 0, 10000000 };
            (void)nanosleep(&delay, NULL);
        }
        elapsed += 10;
    }
    return 0;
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

static int check_normal_exit(const char *library_path)
{
    WCQemuProcess *process = wc_qemu_process_create();
    const char *argv[] = { "qemu-system-arm", "-machine", "goldfish-wear" };
    const char *framebuffer_path = "/tmp/wearcore-test-framebuffer.bin";
    char error[512] = { 0 };
    char log_path[64];
    char output[256] = { 0 };
    int exit_status = -1;
    int poll_result;
    int result = 1;

    if (!process || make_log_path(log_path, sizeof(log_path)) != 0) {
        fprintf(stderr, "cannot allocate process handle or event log\n");
        if (process) wc_qemu_process_destroy(process);
        return 1;
    }

    if (setenv("WC_QEMU_TEST_LOG", log_path, 1) != 0 ||
        setenv("WC_QEMU_TEST_DELAY_MS", "200", 1) != 0 ||
        setenv("WC_QEMU_EXPECT_FB_PATH", framebuffer_path, 1) != 0 ||
        setenv("WEARCORE_FB_PATH", "original-app-value", 1) != 0 ||
        wc_qemu_process_start(process, library_path, framebuffer_path, 3, argv,
                              error, sizeof(error)) != 0) {
        fprintf(stderr, "in-process launch failed: %s\n", error);
        goto done;
    }

    poll_result = wc_qemu_process_poll(process, &exit_status);
    if (poll_result != 1 && poll_result != 0) {
        fprintf(stderr, "QEMU poll returned an error during startup\n");
        goto done;
    }
    if (poll_result == 1) {
        poll_result = wait_for_exit(process, 3000, &exit_status);
    } else if (poll_result == 0) {
        poll_result = 1;
    }
    if (poll_result != 1 || exit_status != 0 ||
        read_log(log_path, output, sizeof(output)) != 0 ||
        strcmp(output, "init:fb-ok\nloop\ncleanup\n") != 0) {
        fprintf(stderr, "QEMU thread lifecycle or framebuffer environment failed (poll=%d, exit=%d): %s\n",
                poll_result, exit_status, output);
        goto done;
    }
    if (!getenv("WEARCORE_FB_PATH") ||
        strcmp(getenv("WEARCORE_FB_PATH"), "original-app-value") != 0) {
        fprintf(stderr, "runner did not restore the app framebuffer environment\n");
        goto done;
    }
    result = 0;

done:
    wc_qemu_process_destroy(process);
    (void)unlink(log_path);
    return result;
}

static int check_stop_waits_for_thread(const char *library_path)
{
    WCQemuProcess *process = wc_qemu_process_create();
    const char *argv[] = { "qemu-system-arm", "-machine", "goldfish-wear" };
    char error[512] = { 0 };
    char log_path[64];
    int status = -1;
    int result = 1;

    if (!process || make_log_path(log_path, sizeof(log_path)) != 0) {
        fprintf(stderr, "cannot allocate stop-test resources\n");
        if (process) wc_qemu_process_destroy(process);
        return 1;
    }
    if (setenv("WC_QEMU_TEST_LOG", log_path, 1) != 0 ||
        setenv("WC_QEMU_TEST_DELAY_MS", "250", 1) != 0 ||
        wc_qemu_process_start(process, library_path, NULL, 3, argv,
                              error, sizeof(error)) != 0) {
        fprintf(stderr, "stop-test launch failed: %s\n", error);
        goto done;
    }
    if (wc_qemu_process_stop(process) != 0 ||
        wc_qemu_process_poll(process, &status) != 0 || status != 0) {
        fprintf(stderr, "stop did not join the completed QEMU thread (errno=%d)\n", errno);
        goto done;
    }
    result = 0;

done:
    wc_qemu_process_destroy(process);
    (void)unlink(log_path);
    return result;
}

static int check_main_only_library_rejected(const char *library_path)
{
    WCQemuProcess *process = wc_qemu_process_create();
    const char *argv[] = { "qemu-system-arm" };
    char error[512] = { 0 };
    int result;

    if (!process) {
        fprintf(stderr, "cannot allocate main-only rejection test handle\n");
        return 1;
    }
    result = wc_qemu_process_start(process, library_path, NULL, 1, argv,
                                   error, sizeof(error));
    if (result == 0 || strstr(error, "qemu_init") == NULL) {
        fprintf(stderr, "runner did not reject unsafe main-only entrypoint: %s\n", error);
        wc_qemu_process_destroy(process);
        return 1;
    }
    wc_qemu_process_destroy(process);
    return 0;
}

static int check_destroy_while_running(const char *library_path)
{
    WCQemuProcess *process = wc_qemu_process_create();
    const char *argv[] = { "qemu-system-arm" };
    char error[512] = { 0 };
    char log_path[64];
    int status = -1;
    int waited;

    if (!process || make_log_path(log_path, sizeof(log_path)) != 0) {
        fprintf(stderr, "cannot allocate destroy test resources\n");
        if (process) wc_qemu_process_destroy(process);
        return 1;
    }
    if (setenv("WC_QEMU_TEST_LOG", log_path, 1) != 0 ||
        setenv("WC_QEMU_TEST_DELAY_MS", "750", 1) != 0 ||
        wc_qemu_process_start(process, library_path, NULL, 1, argv,
                              error, sizeof(error)) != 0) {
        fprintf(stderr, "destroy-test launch failed: %s\n", error);
        wc_qemu_process_destroy(process);
        (void)unlink(log_path);
        return 1;
    }

    /* Destroy must not free a live thread's state or unload its dylib. */
    wc_qemu_process_destroy(process);
    waited = wait_for_exit(process, 3000, &status);
    if (waited != 1 || status != 0) {
        fprintf(stderr, "QEMU thread did not finish after deferred destroy\n");
        (void)unlink(log_path);
        return 1;
    }
    wc_qemu_process_destroy(process);
    (void)unlink(log_path);
    return 0;
}

int main(int argc, char **argv)
{
    if (argc != 3) {
        fprintf(stderr, "usage: test-wear-qemu-process PATH_TO_INIT_DYLIB PATH_TO_MAIN_ONLY_DYLIB\n");
        return 2;
    }
    if (check_framebuffer_copy() != 0 ||
        check_normal_exit(argv[1]) != 0 ||
        check_stop_waits_for_thread(argv[1]) != 0 ||
        check_destroy_while_running(argv[1]) != 0 ||
        check_main_only_library_rejected(argv[2]) != 0) {
        return 1;
    }

    puts("PASS: QEMU in-process thread lifecycle, safe entrypoint validation, environment restoration, orderly cleanup, and framebuffer protocol.");
    return 0;
}

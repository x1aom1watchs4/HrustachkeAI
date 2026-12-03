#define _DARWIN_C_SOURCE 1
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>

#ifdef WEAR_QEMU_TEST_MAIN
/* This fixture deliberately exposes only main(). The iOS runner must reject it:
 * calling a library's main() can terminate the host application via exit(). */
int main(int argc, const char *argv[])
{
    (void)argc;
    (void)argv;
    return 0;
}
#else
static long loop_delay_ms;

static void record_event(const char *event)
{
    const char *path = getenv("WC_QEMU_TEST_LOG");
    FILE *stream;

    if (!path || !path[0]) {
        return;
    }
    stream = fopen(path, "a");
    if (!stream) {
        return;
    }
    (void)fprintf(stream, "%s\n", event);
    (void)fclose(stream);
}

int qemu_init(int argc, const char *argv[], const char *envp[])
{
    const char *delay;
    const char *expected_framebuffer;
    const char *actual_framebuffer;

    (void)argc;
    (void)argv;
    (void)envp;

    delay = getenv("WC_QEMU_TEST_DELAY_MS");
    loop_delay_ms = delay ? strtol(delay, NULL, 10) : 100;
    if (loop_delay_ms < 0 || loop_delay_ms > 5000) {
        loop_delay_ms = 100;
    }

    expected_framebuffer = getenv("WC_QEMU_EXPECT_FB_PATH");
    actual_framebuffer = getenv("WEARCORE_FB_PATH");
    record_event(expected_framebuffer && actual_framebuffer &&
                 strcmp(expected_framebuffer, actual_framebuffer) == 0
                     ? "init:fb-ok" : "init:fb-missing");
    return 0;
}

void qemu_main_loop(void)
{
    struct timespec delay;

    record_event("loop");
    delay.tv_sec = loop_delay_ms / 1000;
    delay.tv_nsec = (loop_delay_ms % 1000) * 1000000L;
    (void)nanosleep(&delay, NULL);
}

void qemu_cleanup(void)
{
    record_event("cleanup");
}
#endif

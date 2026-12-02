#include <stdlib.h>
#include <string.h>
#include <unistd.h>

static int should_hang;

int qemu_init(int argc, const char *argv[], const char *envp[])
{
    (void)argc;
    (void)argv;
    (void)envp;
    should_hang = getenv("WC_QEMU_TEST_HANG") != NULL &&
                  strcmp(getenv("WC_QEMU_TEST_HANG"), "1") == 0;
    (void)write(STDOUT_FILENO, "qemu-init\n", 10);
    return 0;
}

void qemu_main_loop(void)
{
    (void)write(STDOUT_FILENO, "guest-uart-ready\n", 17);
    while (should_hang) {
        (void)sleep(1);
    }
}

void qemu_cleanup(void)
{
    (void)write(STDOUT_FILENO, "qemu-cleanup\n", 13);
}

#ifdef WEAR_QEMU_TEST_MAIN
/* UTM's QEMU dylib can export both qemu_init and main. */
int main(int argc, const char *argv[])
{
    (void)argc;
    (void)argv;
    (void)write(STDOUT_FILENO, "qemu-main\\n", 10);
    return 0;
}
#endif

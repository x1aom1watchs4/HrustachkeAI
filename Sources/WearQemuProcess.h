#ifndef WEAR_QEMU_PROCESS_H
#define WEAR_QEMU_PROCESS_H

#include <stddef.h>
#include <sys/types.h>
#include "../engine/qemu/wearcore_framebuffer.h"

#ifdef __cplusplus
extern "C" {
#endif

typedef struct WCQemuProcess WCQemuProcess;

/* Create an empty process handle. The returned object is owned by the caller. */
WCQemuProcess *wc_qemu_process_create(void);

/*
 * Launch UTM's QEMU shared-library entry point in a child process.
 * argv[0] must be "qemu-system-arm"; argc must include argv[0].
 * stdout carries the guest serial console when QEMU uses "-serial stdio".
 */
int wc_qemu_process_start(WCQemuProcess *process,
                          const char *dylib_path,
                          const char *framebuffer_path,
                          int argc,
                          const char *const argv[],
                          char *error_message,
                          size_t error_capacity);

pid_t wc_qemu_process_pid(const WCQemuProcess *process);
int wc_qemu_process_stdout_fd(const WCQemuProcess *process);
int wc_qemu_process_stderr_fd(const WCQemuProcess *process);
int wc_qemu_process_stdin_fd(const WCQemuProcess *process);

/* Returns 1 while running, 0 after exit, and -1 on an error. */
int wc_qemu_process_poll(WCQemuProcess *process, int *exit_status);

/* Stops the child and waits for it. Safe to call after the child has exited. */
int wc_qemu_process_stop(WCQemuProcess *process);

/* Stops the child if needed, closes pipes and unloads the parent-side dylib handle. */
void wc_qemu_process_destroy(WCQemuProcess *process);

/* Copy one stable frame from the shared mmap buffer. Returns 1 for a new frame,
 * 0 when no complete frame is available, and -1 for an invalid buffer. */
int wc_qemu_framebuffer_copy(const void *mapping,
                             size_t mapping_size,
                             uint32_t *width,
                             uint32_t *height,
                             uint32_t *stride,
                             uint32_t *pixel_format,
                             uint64_t *sequence,
                             void *pixel_output,
                             size_t output_capacity);

#ifdef __cplusplus
}
#endif

#endif

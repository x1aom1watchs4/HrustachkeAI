#ifndef WEAR_QEMU_PROCESS_H
#define WEAR_QEMU_PROCESS_H

#include <stddef.h>
#include <stdint.h>
#include "../engine/qemu/wearcore_framebuffer.h"

#ifdef __cplusplus
extern "C" {
#endif

typedef struct WCQemuProcess WCQemuProcess;

/* Create an empty handle for one in-process QEMU instance. */
WCQemuProcess *wc_qemu_process_create(void);

/*
 * Start QEMU's qemu_init/qemu_main_loop/qemu_cleanup lifecycle on a dedicated
 * thread in this app process. argv[0] must match the loaded target: either
 * "qemu-system-arm" or "qemu-system-aarch64".
 * QEMU's main-loop shutdown must be requested through QMP (execute "quit")
 * before wc_qemu_process_stop() is called.
 */
int wc_qemu_process_start(WCQemuProcess *process,
                          const char *dylib_path,
                          const char *framebuffer_path,
                          int argc,
                          const char *argv[],
                          char *error_message,
                          size_t error_capacity);

/* Returns 1 while the QEMU thread is running, 0 after it has finished. */
int wc_qemu_process_poll(WCQemuProcess *process, int *exit_status);

/* Wait up to ten seconds for QEMU to exit after a QMP quit request. */
int wc_qemu_process_stop(WCQemuProcess *process);

/* Unload QEMU only after its thread has completed; otherwise retain it safely. */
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

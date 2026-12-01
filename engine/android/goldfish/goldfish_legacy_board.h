#ifndef WEARCORE_GOLDFISH_LEGACY_BOARD_H
#define WEARCORE_GOLDFISH_LEGACY_BOARD_H

#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>

/*
 * Reference contract for the classic 32-bit ARM Goldfish board.
 * This is a validated hardware-map descriptor, not a QEMU MachineState.
 */
enum {
    GF_LEGACY_LINUX_MACHINE_ID = 1441u,
    GF_LEGACY_IRQ_DYNAMIC_FIRST = 10u,
    GF_LEGACY_IRQ_DYNAMIC_COUNT = 22u
};

#define GF_LEGACY_IRQ_DYNAMIC UINT32_MAX

#define GF_LEGACY_PIC_BASE       UINT32_C(0xff000000)
#define GF_LEGACY_BUS_BASE       UINT32_C(0xff001000)
#define GF_LEGACY_TTY_BASE       UINT32_C(0xff002000)
#define GF_LEGACY_TIMER_BASE     UINT32_C(0xff003000)
#define GF_LEGACY_AUDIO_BASE     UINT32_C(0xff004000)
#define GF_LEGACY_MMC0_BASE      UINT32_C(0xff005000)
#define GF_LEGACY_MEMLOG_BASE    UINT32_C(0xff006000)
#define GF_LEGACY_MMC1_BASE      UINT32_C(0xff007000)
#define GF_LEGACY_DYNAMIC_BASE   UINT32_C(0xff010000)
#define GF_LEGACY_DYNAMIC_END    UINT32_C(0xff800000)
#define GF_LEGACY_MMIO_PAGE_SIZE UINT32_C(0x1000)

typedef enum gf_legacy_device_kind {
    GF_LEGACY_DEVICE_PIC = 0,
    GF_LEGACY_DEVICE_BUS,
    GF_LEGACY_DEVICE_TTY,
    GF_LEGACY_DEVICE_TIMER_RTC,
    GF_LEGACY_DEVICE_AUDIO,
    GF_LEGACY_DEVICE_MMC,
    GF_LEGACY_DEVICE_MEMLOG
} gf_legacy_device_kind;

typedef struct gf_legacy_device_desc {
    gf_legacy_device_kind kind;
    const char *name;
    uint32_t base;
    uint32_t size;
    uint32_t irq;
    uint32_t irq_count;
} gf_legacy_device_desc;

const gf_legacy_device_desc *gf_legacy_board_devices(size_t *count);
bool gf_legacy_board_validate(void);
uint32_t gf_legacy_board_machine_id(void);
const char *gf_legacy_board_default_cpu(void);
uint32_t gf_legacy_board_cpu_count(void);

#endif

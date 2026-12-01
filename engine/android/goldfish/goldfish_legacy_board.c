#include "goldfish_legacy_board.h"

static const gf_legacy_device_desc k_devices[] = {
    { GF_LEGACY_DEVICE_PIC, "goldfish_pic",
      GF_LEGACY_PIC_BASE, GF_LEGACY_MMIO_PAGE_SIZE, 0u, 0u },
    { GF_LEGACY_DEVICE_BUS, "goldfish_device_bus",
      GF_LEGACY_BUS_BASE, GF_LEGACY_MMIO_PAGE_SIZE, 1u, 1u },
    { GF_LEGACY_DEVICE_TTY, "goldfish_tty",
      GF_LEGACY_TTY_BASE, GF_LEGACY_MMIO_PAGE_SIZE, 4u, 1u },
    { GF_LEGACY_DEVICE_TIMER_RTC, "goldfish_timer",
      GF_LEGACY_TIMER_BASE, GF_LEGACY_MMIO_PAGE_SIZE, 3u, 1u },
    { GF_LEGACY_DEVICE_AUDIO, "goldfish_audio",
      GF_LEGACY_AUDIO_BASE, GF_LEGACY_MMIO_PAGE_SIZE, GF_LEGACY_IRQ_DYNAMIC, 1u },
    { GF_LEGACY_DEVICE_MMC, "goldfish_mmc",
      GF_LEGACY_MMC0_BASE, GF_LEGACY_MMIO_PAGE_SIZE, GF_LEGACY_IRQ_DYNAMIC, 1u },
    { GF_LEGACY_DEVICE_MEMLOG, "goldfish_memlog",
      GF_LEGACY_MEMLOG_BASE, GF_LEGACY_MMIO_PAGE_SIZE, 0u, 0u },
    { GF_LEGACY_DEVICE_MMC, "goldfish_mmc",
      GF_LEGACY_MMC1_BASE, GF_LEGACY_MMIO_PAGE_SIZE, GF_LEGACY_IRQ_DYNAMIC, 1u }
};

const gf_legacy_device_desc *gf_legacy_board_devices(size_t *count)
{
    if (count != NULL) {
        *count = sizeof(k_devices) / sizeof(k_devices[0]);
    }
    return k_devices;
}

bool gf_legacy_board_validate(void)
{
    const size_t count = sizeof(k_devices) / sizeof(k_devices[0]);
    size_t i;
    size_t j;

    if (GF_LEGACY_DYNAMIC_BASE >= GF_LEGACY_DYNAMIC_END ||
        GF_LEGACY_IRQ_DYNAMIC_FIRST + GF_LEGACY_IRQ_DYNAMIC_COUNT > 32u) {
        return false;
    }

    for (i = 0u; i < count; i++) {
        const gf_legacy_device_desc *a = &k_devices[i];
        const uint64_t a_end = (uint64_t)a->base + a->size;

        if (a->name == NULL || a->size == 0u ||
            a->base < GF_LEGACY_PIC_BASE ||
            a_end > GF_LEGACY_DYNAMIC_BASE) {
            return false;
        }
        for (j = i + 1u; j < count; j++) {
            const gf_legacy_device_desc *b = &k_devices[j];
            const uint64_t b_end = (uint64_t)b->base + b->size;

            if ((uint64_t)a->base < b_end && (uint64_t)b->base < a_end) {
                return false;
            }
        }
    }

    return k_devices[0].kind == GF_LEGACY_DEVICE_PIC &&
           k_devices[0].base == GF_LEGACY_PIC_BASE &&
           k_devices[1].kind == GF_LEGACY_DEVICE_BUS &&
           k_devices[1].base == GF_LEGACY_BUS_BASE &&
           k_devices[2].base == GF_LEGACY_TTY_BASE &&
           k_devices[3].base == GF_LEGACY_TIMER_BASE &&
           k_devices[4].base == GF_LEGACY_AUDIO_BASE &&
           k_devices[5].base == GF_LEGACY_MMC0_BASE &&
           k_devices[6].base == GF_LEGACY_MEMLOG_BASE &&
           k_devices[7].base == GF_LEGACY_MMC1_BASE;
}

uint32_t gf_legacy_board_machine_id(void)
{
    return GF_LEGACY_LINUX_MACHINE_ID;
}

const char *gf_legacy_board_default_cpu(void)
{
    return "arm926";
}

uint32_t gf_legacy_board_cpu_count(void)
{
    return 1u;
}

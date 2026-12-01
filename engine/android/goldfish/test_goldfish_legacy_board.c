#include "goldfish_legacy_board.h"

#include <assert.h>
#include <stdio.h>

int main(void)
{
    const gf_legacy_device_desc *devices;
    size_t count = 0u;

    assert(gf_legacy_board_validate());
    assert(gf_legacy_board_machine_id() == 1441u);
    devices = gf_legacy_board_devices(&count);
    assert(devices != NULL);
    assert(count == 6u);
    assert(devices[0].base == UINT32_C(0xff000000));
    assert(devices[1].irq == 1u);
    assert(devices[2].irq == 4u);
    assert(devices[3].irq == 3u);
    assert(GF_LEGACY_DYNAMIC_BASE == UINT32_C(0xff010000));
    assert(GF_LEGACY_DYNAMIC_END == UINT32_C(0xff800000));

    puts("PASS: legacy Goldfish ARM board contract tests");
    return 0;
}

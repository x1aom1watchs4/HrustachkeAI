# Goldfish pipe v2 bring-up

## Scope

This change extends the existing standalone Goldfish pipe device with the Android 11 v2 shared-buffer protocol while retaining the legacy v1 register path. It is an incremental device-model implementation and test harness, not a completed Android Emulator host-service implementation or a Ranchu guest-boot result.

The Android 11 common-kernel `android11-5.4` driver declares driver/device protocol version 2. At probe it writes `PIPE_DRIVER_VERSION=2` to MMIO offset `0x24`, reads the device version back, and rejects values below 2. It then maps a device-level open-params buffer and a signalled-pipe buffer, passing their guest physical addresses to the device.

Source: [AOSP common kernel Goldfish pipe driver, android11-5.4](https://github.com/aosp-mirror/kernel_common/blob/android11-5.4/drivers/platform/goldfish/goldfish_pipe.c).

## Version-policy caveat

The version policy is revision-sensitive. The inspected Android 11 common-kernel branch `android11-5.4` writes `PIPE_DRIVER_VERSION=2` and requires the device to report at least 2. However, the separately inspected AOSP QEMU source at commit `e111ba9b1d03f295d5a208242cf9698cfaa29c4e` declares `MAX_SUPPORTED_DRIVER_VERSION=4` and selects its v2 device path only for driver versions 4 or later; driver versions below 4 select v1.

Those two source revisions therefore do not form a verified matching host/guest pair. This implementation deliberately negotiates v2 for guest driver version 2 or later to exercise the Android 11 `android11-5.4` ABI, but the exact kernel source packaged in the Wear OS 3/API 30 image has not yet been identified. Before treating this as the correct guest contract, the image's own Goldfish pipe driver/version constants must be inspected. The qtest validates our chosen v2 wire implementation, not the pairing of the shipped image with this protocol revision.

## Implemented v2 subset

| Feature | Implementation |
|---|---|
| Version negotiation | Register `0x24`; reports v2 after guest writes version 2 or later |
| Device-level buffers | High/low signal-buffer address, signal entry count, high/low open-buffer address |
| Channel open | Reads `open_command_param`, validates command-buffer pointer and max SG count |
| Per-channel command buffer | Reads v2 command header and writes status/consumed-size results |
| Scatter/gather I/O | Reads the guest pointer and size arrays following the 24-byte command header |
| WRITE / READ | Uses the existing built-in pipe connector services |
| CALL | Sends buffers before `read_index`, receives into buffers from `read_index` onward |
| Wake delivery | Queues READ/WRITE flags and publishes `{pipe_id, flags}` entries at `GET_SIGNALLED` |
| POLL / CLOSE | Reports existing service poll state and releases pipe state |
| Reset | Clears open channels, wake queues and v2 shared-buffer state |

The v2 qtest uses a guest-owned command buffer with the Android kernel layout: a 24-byte header, up to 336 64-bit pointers, 336 32-bit sizes and the trailing 32-bit `read_index` used by CALL. It checks version negotiation, open, connector handshake, SG write/read, CALL, wake-flag aggregation, POLL and CLOSE. A separate AArch64 QOM smoke test checks that the same device type is built into and can be realized by `qemu-system-aarch64`.

## Explicitly unsupported

The implementation returns `PIPE_ERROR_INVAL` for:
- `PIPE_CMD_WAKE_ON_DONE_IO`
- `PIPE_CMD_DMA_MAPHOST`
- `PIPE_CMD_DMA_UNMAPHOST`

Those commands depend on deferred I/O completion and host DMA pin/unpin services which are not implemented. The current connector/service layer is still limited to the built-in zero, pingpong, sensors, boot-properties and basic hardware-control endpoints. It is not equivalent to AOSP's full `GoldfishPipeServiceOps` implementation, and optional services expected by a Wear OS image may still be missing.

## Validation plan

The pinned UTM QEMU 10.0.12 host-build script now runs:
1. the original legacy pipe qtest (v1 compatibility);
2. the v2 shared-buffer qtest on the ARM32 Goldfish machine;
3. the AArch64 QOM registration test on generic `virt`.

These checks are separate. Passing the AArch64 registration test does not establish that the v2 protocol has been exercised on an AArch64 guest. That requires an AArch64 Ranchu machine with the real Ranchu pipe MMIO address and IRQ.

## Remaining work before claiming API 30 compatibility

1. Compile and run the new v2 tests against the pinned QEMU 10 source.
2. Run the protocol test on an AArch64 Ranchu machine at `0x0A010000`, SPI 6.
3. Compare the selected subset and the remaining commands against the exact kernel source shipped with the Wear OS 3/API 30 image.
4. Implement host DMA and deferred I/O only if the guest driver requires them; do not silently return success for unsupported commands.
5. Connect the AOSP-compatible host services needed by the guest and verify their framing and lifecycle using the actual guest driver.
6. Only then boot the API 30 kernel/ramdisk and inspect serial startup and Android service logs.

**Status:** source implementation and tests are added on the development branch; CI compilation and qtest results are pending. No Wear OS boot is claimed.

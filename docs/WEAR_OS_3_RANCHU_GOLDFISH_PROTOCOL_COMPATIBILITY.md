# Wear OS 3 Ranchu Android-device protocol compatibility audit

## Scope and evidence

This audit compares the current WearCore QEMU device models with the Android Emulator Ranchu-side Goldfish device interfaces in AOSP QEMU. The AOSP reference is pinned to commit `e111ba9b1d03f295d5a208242cf9698cfaa29c4e` on `mirror/qemu-android` (`emu-master-dev` at the time of inspection). The local reference is the current `main` branch.

This is a source comparison, not a guest-driver compatibility test. It does not prove which optional features the exact Wear OS 3/API 30 image enables at runtime. The implementation status below separates matching register layouts from incomplete protocol behavior.

## Compatibility matrix

| Ranchu device | AOSP interface | Current WearCore implementation | Status |
|---|---|---|---|
| Framebuffer, `0x09010000`, SPI 2 | Goldfish FB registers for dimensions, interrupt status/enable, base, rotation, blanking and format | `goldfish_legacy_fb.c` exposes the same basic register offsets and publishes a fixed RGB565 framebuffer | Partial: register layout aligns, but current format/display path is narrower than the AOSP implementation |
| Battery, `0x09020000`, SPI 3 | Goldfish battery status, health, present, capacity, voltage, temperature, charge and interrupt registers | `goldfish_ranchu_battery.c` implements the common offsets and interrupt-enable/status registers | Partial: static defaults only; no host power source or dynamic status-change notifications |
| Audio, `0x09030000`, SPI 4 | Goldfish audio buffer, playback/capture and audio interrupt registers | No `goldfish_audio` model currently exists in `engine/qemu` | Missing |
| Events, `0x09040000`, SPI 5 | Goldfish input page protocol with keys, relative/absolute axes, switches and optional multitouch | `goldfish_legacy_events.c` provides name/bitmap/ABS pages, a single-pointer touch path, key input and wheel input | Partial: no multitouch slot/position/pressure ABI, no `EV_SW` pages, and a smaller advertised key set |
| Pipe, `0x0A010000`, SPI 6 | Goldfish pipe v1/v2 register protocols, shared command buffers, channel lifecycle, wakeups and host service callbacks | `goldfish_legacy_pipe.c` implements a smaller legacy register interface and a limited set of built-in connector services | Partial: v2 negotiation/shared-buffer path and several commands are absent |
| Sync, `0x0A020000`, SPI 7 | Goldfish sync batch-command interface, host wait notifications and service callbacks | No `goldfish_sync` model currently exists in `engine/qemu` | Missing |

## Pipe protocol: the largest known compatibility gap

The AOSP Goldfish pipe implementation has an explicit device-version negotiation register at offset `0x24`. A guest reports its driver version there; the device then selects the v1 or v2 operations table. Version 2 uses separate open-command and signalled-pipe buffers, with registers including:

- `0x04` / `0x08` / `0x0C`: signalled-buffer high address, low address and entry count
- `0x14` / `0x18`: open-command buffer high and low address
- `0x24`: driver/device version negotiation
- `0x30`: retrieve signalled pipe entries

The AOSP v1 interface also includes 64-bit channel and physical-address high words at `0x30` and `0x34`. The current WearCore pipe handles the common low-word v1 registers, but it does not implement the version negotiation register, the v2 open/signalled-buffer flow, or the v1 high-word channel/address registers.

AOSP additionally defines commands for wake-on-done, host DMA map/unmap and multi-parameter calls. The current WearCore command handler implements only the smaller open/close/poll/read/write/wake subset. AOSP routes pipe creation and I/O through `GoldfishPipeServiceOps`; WearCore instead contains a limited built-in connector/service implementation (zero, pingpong, sensors, boot properties and a basic hardware-control stub).

**Conclusion:** the current pipe is useful as an API 20 bring-up model, but must not be described as a complete Ranchu/API 30 pipe implementation. The next pipe work should start with the version negotiation and v2 shared-buffer ABI, then cover command-buffer I/O, wake delivery and host-service integration.

## Android 11 kernel confirms that pipe v2 is a bring-up blocker

The AOSP common-kernel `android11-5.4` Goldfish pipe driver explicitly declares both `PIPE_DRIVER_VERSION = 2` and `PIPE_CURRENT_DEVICE_VERSION = 2`. During probe it writes the driver version to `PIPE_REG_VERSION` at offset `0x24`, reads the device version back, and returns `-EINVAL` when the device reports a version below 2.

The current WearCore pipe model has no `0x24` version-register case. Its read handler logs an unimplemented access and returns zero for unknown offsets. Therefore, when used with this Android 11 kernel driver, the existing model returns version 0 and the pipe driver's probe fails before opening guest channels. This is stronger evidence than a generic protocol-size comparison: it establishes a concrete mismatch in a canonical Android 11 Goldfish driver branch.

After negotiation, the Android 11 driver initializes the v2 shared signal/open buffers and uses the v2 command-buffer operations. The current WearCore pipe has no corresponding implementation. A future v2 port must report version 2 only when those shared buffers, open/close operations, signalled-pipe delivery and command-buffer I/O are actually implemented and tested. It must not advertise v2 early merely to bypass the driver's version check.

Source: [AOSP common kernel, android11-5.4 Goldfish pipe driver](https://github.com/aosp-mirror/kernel_common/blob/android11-5.4/drivers/platform/goldfish/goldfish_pipe.c), particularly the version constants and probe-time negotiation around `PIPE_REG_VERSION`.

## Events protocol: input feature gap

The AOSP events device supports more than the current single-pointer input path. Its default properties enable multitouch and advertise multitouch ABS codes including slot, touch major/minor, orientation, position, tool type, tracking ID and pressure. It also supports switch events for headphone/microphone state and exposes a broader Android key set including call/end-call, soft keys, search/sleep and stem controls.

The current WearCore event model advertises a basic `EV_KEY`/`EV_REL`/`EV_ABS` set and provides three ABS metadata tuples for X/Y/Z. It has no multitouch ABS tuples, no `EV_SW` page data, and a narrower key bitmap. This is enough for the current host qtest (touch, home/back-like input and wheel events), but it does not establish feature parity with AOSP events.

## Battery and other devices

The current battery model's register offsets match the AOSP Goldfish battery offsets through cycle count. Its values are fixed test defaults, however, and the device cannot generate battery/AC status-change notifications until a host service and state-update path are added.

AOSP Ranchu also initializes Goldfish audio and sync devices. Those models are not present in the current repository. Both must be evaluated against the actual API 30 guest drivers before the Ranchu board can be considered feature-complete.

## Recommended implementation order

1. Keep the existing ARM32 battery qtest and AArch64 generic-machine device-registration smoke test as separate device-build checks.
2. Extend the pipe to negotiate device version and implement the AOSP v2 open/signalled-buffer ABI. Add qtests for version selection, high addresses and wake delivery before connecting a host service.
3. Extend the events model with AOSP-compatible key/switch/multitouch capability pages and event delivery, then qtest the advertised bitmaps and event queue.
4. Port audio and sync device models behind QEMU 10 APIs and add isolated register/IRQ tests. Keep host audio and sync callbacks explicit rather than stubbing success.
5. Assemble the dedicated AArch64 Ranchu machine with the exact MMIO bases/IRQs and Android FDT identity.
6. Only after the device graph is in place, boot the API 30 kernel/ramdisk with virtio block partitions and verify serial logs, display and pipe services.

## Pinned source references

- [AOSP Ranchu board](https://github.com/mirror/qemu-android/blob/e111ba9b1d03f295d5a208242cf9698cfaa29c4e/hw/arm/ranchu.c)
- [AOSP Goldfish pipe](https://github.com/mirror/qemu-android/blob/e111ba9b1d03f295d5a208242cf9698cfaa29c4e/hw/misc/goldfish_pipe.c)
- [AOSP Goldfish events](https://github.com/mirror/qemu-android/blob/e111ba9b1d03f295d5a208242cf9698cfaa29c4e/hw/input/goldfish_events.c)
- [AOSP Goldfish battery](https://github.com/mirror/qemu-android/blob/e111ba9b1d03f295d5a208242cf9698cfaa29c4e/hw/misc/goldfish_battery.c)
- [AOSP Goldfish audio](https://github.com/mirror/qemu-android/blob/e111ba9b1d03f295d5a208242cf9698cfaa29c4e/hw/audio/goldfish_audio.c)
- [AOSP Goldfish sync](https://github.com/mirror/qemu-android/blob/e111ba9b1d03f295d5a208242cf9698cfaa29c4e/hw/misc/goldfish_sync.c)

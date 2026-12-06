# Wear OS 3 Ranchu port audit for QEMU 10

## Purpose and boundary

This document records the source-level compatibility audit between the Android Emulator Ranchu board contract and the pinned UTM QEMU 10.0.12 source. It is not a Ranchu implementation, a guest-boot result, or evidence that the iOS AArch64 runtime has been linked into the app.

The reference board definition is the AOSP `hw/arm/ranchu.c` source. The generic QEMU ARM `virt` board is a useful CPU/GIC/timer/virtio baseline, but it is not interchangeable with Ranchu.

## Hardware contract

The AOSP Ranchu machine exposes an AArch64 CPU, GICv2, PL011 UART, a 1 GiB RAM base, 32 virtio-mmio transports, and Android Goldfish devices. Its root FDT identifies the machine as `ranchu` and creates `/firmware/android` with `hardware = "ranchu"`.

| Device | Base address | Window | SPI |
|---|---:|---:|---:|
| GIC distributor | `0x08000000` | `0x10000` | — |
| GIC CPU interface | `0x08010000` | `0x10000` | — |
| PL011 UART | `0x09000000` | `0x1000` | 1 |
| Goldfish framebuffer | `0x09010000` | `0x100` | 2 |
| Goldfish battery | `0x09020000` | `0x1000` | 3 |
| Goldfish audio | `0x09030000` | `0x100` | 4 |
| Goldfish events | `0x09040000` | `0x1000` | 5 |
| Virtio-mmio transports | `0x0A000000` | `0x200` each, 32 slots | 16–47 |
| Goldfish pipe | `0x0A010000` | `0x2000` | 6 |
| Goldfish sync | `0x0A020000` | `0x2000` | 7 |
| Guest RAM | `0x40000000` | configured RAM size | — |

The 32 virtio-mmio windows occupy `0x0A000000` through `0x0A003FFF`; the pipe and sync windows begin after this range. Storage for the API 30 guest must be connected as virtio block devices, not by reusing the API 20 NAND/MMC path.

## Verified overlap with stock QEMU 10 `virt`

The QEMU 10 `hw/arm/virt.c` base map shares several foundations with Ranchu: GICv2 MMIO addresses, UART0, the virtio-mmio base and the 1 GiB RAM base. The following stock `virt` devices occupy addresses Ranchu assigns to different Android hardware:

| QEMU 10 `virt` device | Its address | Ranchu device at same address | Required change |
|---|---:|---|---|
| RTC, SPI 2 | `0x09010000` | Goldfish framebuffer, SPI 2 | Replace RTC with the framebuffer device |
| fw_cfg | `0x09020000` | Goldfish battery, SPI 3 | Move/omit fw_cfg for this board and add battery |
| GPIO, SPI 7 | `0x09030000` | Goldfish audio, SPI 4 | Replace GPIO with the audio device (or explicitly omit audio and preserve the map) |
| second PL011, SPI 8 | `0x09040000` | Goldfish events, SPI 5 | Replace the second UART with the events device |

The generic `virt` init path creates RTC, GPIO, UART1, fw_cfg, PCIe and a platform bus. A machine alias or a different command-line label does not remove these devices or rewrite the FDT. The dedicated Ranchu init path must control its own device creation, IRQ table, and device tree.

## QEMU API migration points

The AOSP Ranchu source uses QEMU interfaces that do not match QEMU 10:

- The older source creates devices with `qdev_create()` and `qdev_init_nofail()`; modern QEMU uses the current QOM/QDev realization helpers.
- The older board calls `arm_load_kernel(cpu, bootinfo)`; QEMU 10 declares `arm_load_kernel(cpu, machine, bootinfo)`.
- The generic QEMU 10 `virt` board has useful modern CPU/GIC/timer/virtio and FDT code, but its memory map and default devices are not Ranchu's.
- Current WearCore integration copies legacy Goldfish FB/events/pipe and API 20 legacy board code. It does not yet provide a complete Ranchu device set (notably battery and sync), nor prove the legacy pipe implementation is protocol-compatible with the API 30 Ranchu guest.

Sources:
- [AOSP Ranchu board source](https://android.googlesource.com/platform/external/qemu/+/emu-master-dev/hw/arm/ranchu.c)
- [QEMU 10 ARM virt source](https://github.com/qemu/qemu/blob/v10.0.2/hw/arm/virt.c)
- [QEMU 10 ARM boot interface](https://github.com/qemu/qemu/blob/v10.0.2/include/hw/arm/boot.h)
- [QEMU 10 virtio-mmio transport](https://github.com/qemu/qemu/blob/v10.0.2/hw/virtio/virtio-mmio.c)

## Implementation order

1. Keep the existing generic AArch64 `virt` and virtio-block smoke tests as independent baselines.
2. Add a dedicated QEMU 10 Ranchu machine path. Do not register `virt` under the name `ranchu`.
3. Reconcile all overlapping MMIO devices and IRQs, and generate the Ranchu root FDT plus Android firmware node.
4. Port or implement each Android Goldfish device against the API 30 guest protocol; do not assume the API 20 legacy models are compatible without a probe.
5. Wire the Wear OS API 30 kernel, ramdisk and verified-boot/partition configuration to virtio block devices.
6. Verify kernel/Android startup from serial logs, then validate framebuffer and Android pipe functionality before claiming a usable guest.

## Automated guard

`scripts/audit-qemu-ranchu-port.py` reads the exact QEMU source tree used by the UTM host build, checks shared base addresses, confirms the four known address conflicts, validates the IRQ map and ensures the generic `machvirt_init` path still creates the conflicting devices. It intentionally reports a source-compatibility boundary; it does not claim that Ranchu is already implemented.

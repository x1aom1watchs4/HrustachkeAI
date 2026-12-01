# Legacy Android ARM Goldfish board reference

This is a hardware-map research note, not an implemented QEMU machine.

The AOSP emulator's historical `hw/android/android_arm.c` initializes the ARM Goldfish board with the following fixed addresses and IRQ wiring:

| Component | MMIO base | IRQ |
|---|---:|---:|
| Goldfish interrupt controller | `0xff000000` | CPU IRQ and FIQ outputs |
| Goldfish device bus | `0xff001000` | 1 |
| Goldfish TTY / serial 0 | `0xff002000` | 4 |
| Goldfish timer + RTC | `0xff003000` | 3 |
| Goldfish audio | `0xff004000` | 0 |
| Goldfish MMC | `0xff005000` | 0 |
| Goldfish device allocation window | `0xff010000` .. `0xff800000` | base IRQ 10, 22 IRQ slots |

The old board also creates a framebuffer via `goldfish_fb_init(0)`, a Goldfish events input device, battery device, and Goldfish pipe service. Their addresses are allocated by the legacy Goldfish device bus and must be obtained from the guest kernel/device registration protocol rather than guessed.

The board passes Linux machine ID **1441** to the old ARM boot helper. That ID and the device map must be matched to the exact API 20 kernel build selected for the first guest.

## Upstream references

- [AOSP legacy Android ARM machine source](https://android.googlesource.com/platform/external/qemu/+/master/hw/android/android_arm.c)
- [AOSP Goldfish device bus and peripheral source](https://android.googlesource.com/platform/external/qemu/+/master/hw/android/goldfish/)
- [QEMU 9.2 Goldfish PIC](https://github.com/qemu/qemu/blob/v9.2.0/hw/intc/goldfish_pic.c)
- [QEMU 9.2 Goldfish TTY](https://github.com/qemu/qemu/blob/v9.2.0/hw/char/goldfish_tty.c)
- [QEMU 9.2 Goldfish RTC](https://github.com/qemu/qemu/blob/v9.2.0/hw/rtc/goldfish_rtc.c)

## Porting implications

Modern QEMU already implements Goldfish PIC, TTY and RTC as SysBus devices. WearCore should instantiate and map those upstream devices rather than maintain competing replacements. The missing work is the Android ARM machine, legacy device-bus enumeration, framebuffer, events/input, pipe and any other devices demanded by the chosen guest's boot log.

Do not infer that the board is bootable just because these individual peripherals compile. The old Android board code also wires a complete interrupt controller, CPU, RAM, device bus, display, input and boot parameters.

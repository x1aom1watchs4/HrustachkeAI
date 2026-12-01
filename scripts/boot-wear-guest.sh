#!/usr/bin/env bash
set -euo pipefail

# Experimental API-20 boot harness. All image preparation and NAND geometry
# choices are explicit; this script does not guess the kernel command line.

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
QEMU_BIN="${QEMU_BIN:-$ROOT/build/qemu-host/build/qemu-system-arm}"
KERNEL="${WEAR_KERNEL:?Set WEAR_KERNEL to the API-20 ARM zImage}"
RAMDISK="${WEAR_RAMDISK:?Set WEAR_RAMDISK to ramdisk.img}"
SYSTEM_NAND="${WEAR_SYSTEM_NAND:?Set WEAR_SYSTEM_NAND to packed system NAND image}"
DATA_NAND="${WEAR_DATA_NAND:?Set WEAR_DATA_NAND to packed userdata NAND image}"
CACHE_NAND="${WEAR_CACHE_NAND:?Set WEAR_CACHE_NAND to packed cache NAND image}"
SDCARD="${WEAR_SDCARD:?Set WEAR_SDCARD to a FAT SD-card image}"
KERNEL_CMDLINE="${WEAR_KERNEL_CMDLINE:?Set WEAR_KERNEL_CMDLINE after verifying the guest boot arguments}"
PAGE_SIZE="${WEAR_NAND_PAGE_SIZE:-512}"
OOB_SIZE="${WEAR_NAND_OOB_SIZE:-0}"
ERASE_SIZE="${WEAR_NAND_ERASE_SIZE:-32768}"
RAM_MB="${WEAR_RAM_MB:-512}"
SERIAL_LOG="${WEAR_SERIAL_LOG:-$ROOT/build/wear-api20-serial.log}"
QEMUD_LOG="${WEAR_QEMUD_SERIAL_LOG:-$ROOT/build/wear-api20-qemud-serial.log}"
DEBUG_LOG="${WEAR_DEBUG_LOG:-$ROOT/build/wear-api20-qemu-debug.log}"

for file in "$QEMU_BIN" "$KERNEL" "$RAMDISK" "$SYSTEM_NAND" "$DATA_NAND" "$CACHE_NAND" "$SDCARD"; do
    if [[ ! -f "$file" ]]; then
        echo "Required file not found: $file" >&2
        exit 2
    fi
done

if (( PAGE_SIZE <= 0 || OOB_SIZE < 0 || ERASE_SIZE <= 0 || ERASE_SIZE % PAGE_SIZE != 0 )); then
    echo "Invalid NAND geometry: page=$PAGE_SIZE oob=$OOB_SIZE erase=$ERASE_SIZE" >&2
    exit 2
fi
mkdir -p "$(dirname "$SERIAL_LOG")" "$(dirname "$QEMUD_LOG")" "$(dirname "$DEBUG_LOG")"

echo "Starting experimental Wear API 20 guest."
echo "UART log: $SERIAL_LOG"
echo "Secondary qemud TTY log (write-only capture): $QEMUD_LOG"
echo "QEMU debug log: $DEBUG_LOG"
echo "NAND geometry: page=$PAGE_SIZE oob=$OOB_SIZE logical-erase=$ERASE_SIZE"
echo "This run is not considered successful until guest kernel, MTD mounts and Android userspace are verified."

exec "$QEMU_BIN" \
    -machine goldfish-wear \
    -cpu arm926 \
    -m "${RAM_MB}M" \
    -kernel "$KERNEL" \
    -initrd "$RAMDISK" \
    -append "$KERNEL_CMDLINE" \
    -global "goldfish_legacy_nand.page-size=$PAGE_SIZE" \
    -global "goldfish_legacy_nand.oob-size=$OOB_SIZE" \
    -global "goldfish_legacy_nand.erase-size=$ERASE_SIZE" \
    -drive "if=none,id=wear-system,file=$SYSTEM_NAND,format=raw,readonly=on" \
    -drive "if=none,id=wear-data,file=$DATA_NAND,format=raw" \
    -drive "if=none,id=wear-cache,file=$CACHE_NAND,format=raw" \
    -drive "if=none,id=wear-sdcard,file=$SDCARD,format=raw" \
    -display none \
    -monitor none \
    -serial "file:$SERIAL_LOG" \
    -serial "file:$QEMUD_LOG" \
    -no-reboot \
    -d guest_errors \
    -D "$DEBUG_LOG"

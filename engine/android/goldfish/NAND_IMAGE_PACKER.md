# Experimental Wear API 20 NAND image packer

`scripts/pack-wear-nand.py` and `scripts/pack-goldfish-nand.py` are generic
utilities for converting a raw data image into interleaved page-data + OOB
bytes. Both require explicit page/OOB/erase geometry; there are no hidden
2048/64 defaults. They are **not required for the inspected Wear API 20 EXT4
partitions**. The `pack-goldfish-nand.py` regression test also verifies the
API 20 flat 512/0 configuration produces a byte-identical image.

Historical Android Emulator source configures EXT4-backed Goldfish NAND banks
with `pagesize=512,extrasize=0`. In that mode the backing files are flat: pass
`system.img`, `userdata.img`, and the ext4 cache image directly to QEMU. Do not
run these images through this packer or insert synthetic OOB bytes.

The packer remains useful only for a separately verified nonzero-OOB profile.
It does not generate ECC, bad-block markers/tables, or decode Android sparse
images. Its geometry parameters must match the target emulator and kernel.

For a non-API-20 profile only, supply the independently verified page/OOB/erase geometry explicitly. Do not copy generic example values into an API 20 boot configuration.

The input size must be an exact multiple of both page size and logical erase
size. Output size is:

`(input_size / page_size) * (page_size + oob_size)`

The Wear API 20 ramdisk expects three ordered MTD banks (`system`, `userdata`,
`cache`) and a Goldfish MMC removable-storage device. The current QEMU machine
requires all three NAND backends when NAND is enabled.

Tests:

```sh
python3 -m unittest discover -s tests -p 'test_pack_wear_nand.py'
python3 scripts/test-pack-goldfish-nand.py
```

This packer only prepares host-side images. It does not validate NAND register
semantics, boot the kernel, or prove that Android userspace starts.

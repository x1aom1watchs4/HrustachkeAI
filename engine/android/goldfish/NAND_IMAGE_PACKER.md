# Experimental Wear API 20 NAND image packer

`scripts/pack-wear-nand.py` converts a **raw** ext4 image into the interleaved
page-data + OOB layout consumed by the project's experimental Goldfish NAND
backend. It copies each main-area page unchanged and fills that page's OOB bytes
with `0xff` (erased state).

The tool intentionally requires all geometry values. It does **not** assert
that the current experimental QEMU defaults (2048-byte pages, 64-byte OOB,
128-KiB logical erase blocks) match the supplied Wear API 20 kernel. It also
does not generate ECC, bad-block markers/tables, or Android sparse-image
decoding. Do not use the example geometry for a boot attempt until it is
verified against the exact guest kernel driver.

Example after confirming the guest driver's geometry:

```sh
python3 scripts/pack-wear-nand.py system.img system.nand \
  --page-size 2048 --oob-size 64 --erase-size 131072
python3 scripts/pack-wear-nand.py userdata.img userdata.nand \
  --page-size 2048 --oob-size 64 --erase-size 131072
```

The input size must be an exact multiple of both page size and logical erase
size. Output size is:

`(input_size / page_size) * (page_size + oob_size)`

The API 20 ramdisk also expects a third MTD bank for `/cache`; provide a
separately prepared cache filesystem image and pack it with the same verified
geometry. The guest additionally expects a Goldfish MMC removable-storage
device.

Tests:

```sh
python3 -m unittest discover -s tests -p 'test_pack_wear_nand.py'
```

This packer only prepares host-side images. It does not validate NAND register
semantics, boot the kernel, or prove that Android userspace starts.

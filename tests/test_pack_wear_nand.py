import importlib.util
from pathlib import Path
import tempfile
import unittest

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "pack-wear-nand.py"
SPEC = importlib.util.spec_from_file_location("pack_wear_nand", SCRIPT)
MODULE = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(MODULE)


class PackWearNandTests(unittest.TestCase):
    def test_interleaves_erased_oob_after_each_page(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            source = root / "system.img"
            output = root / "system.nand"
            source.write_bytes(b"ABCDEFGH")
            pages, raw_size = MODULE.pack_image(source, output, 4, 2, 8)
            self.assertEqual(pages, 2)
            self.assertEqual(raw_size, 12)
            self.assertEqual(output.read_bytes(), b"ABCD\xff\xffEFGH\xff\xff")

    def test_rejects_non_page_aligned_image(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            source = root / "bad.img"
            source.write_bytes(b"12345")
            with self.assertRaisesRegex(ValueError, "page-aligned"):
                MODULE.pack_image(source, root / "bad.nand", 4, 1, 4)

    def test_rejects_non_erase_aligned_image(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            source = root / "bad.img"
            source.write_bytes(b"123456")
            with self.assertRaisesRegex(ValueError, "erase-block-aligned"):
                MODULE.pack_image(source, root / "bad.nand", 2, 1, 4)

    def test_never_overwrites_source(self):
        with tempfile.TemporaryDirectory() as tmp:
            source = Path(tmp) / "same.img"
            source.write_bytes(b"1234")
            with self.assertRaisesRegex(ValueError, "different files"):
                MODULE.pack_image(source, source, 4, 0, 4)


if __name__ == "__main__":
    unittest.main()

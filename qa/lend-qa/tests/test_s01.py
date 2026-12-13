"""S01's ELF readers on cut-short input (S01b R9): a parse error is an unparseable observation, never a crash. The
recovery stage's /proc/swaps and dmsetup parsers on their own (S01c R2)."""
import lzma
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from lendqa.cases import s01  # noqa: E402
from lendqa.raw import Unparseable  # noqa: E402

ELF64_HEAD = b"\x7fELF\x02\x01\x01" + bytes(57)   # a 64-byte ELF64 header with no section table
#: /proc/swaps as Linux 6.12's swap_show prints it: the header, then each area padded to 40 columns
SWAPS_HEADER = "Filename\t\t\t\tType\t\tSize\t\tUsed\t\tPriority\n"
DEBIAN_SWAP = "/dev/nvme1n1p3" + " " * 26 + "partition\t8388604\t\t0\t\t-2\n"
TARGET_SWAP = "/dev/dm-0" + " " * 31 + "partition\t4194300\t\t0\t\t-3\n"
SWAP_FILE = "/swapfile" + " " * 31 + "file\t\t1048572\t\t0\t\t-4\n"
#: dmsetup info -c --noheadings -o name,open,uuid lines
TARGET_LV = "qubes_dom0-swap:0:LVM-q7Rb2XkL9mWc4TfN8hJd1VsY6pGz3AeQUx5Ko0Ci7Bn2Mr9Dw4Ht8Ej1Fs6Gl3Pa\n"
DEBIAN_LUKS = "luks-6c1a8e4f:1:CRYPT-LUKS2-6c1a8e4f3d7b4c92ae159a4f2b6d8c07-luks-6c1a8e4f\n"
NO_UUID = "plain:2:\n"


class BuildIdTests(unittest.TestCase):
    def test_truncated_module_is_unparseable(self):
        with self.assertRaises(Unparseable):
            s01.elf_build_id(ELF64_HEAD[:40])

    def test_truncated_xz_module_is_unparseable(self):
        with self.assertRaises(Unparseable):
            s01.elf_build_id(lzma.compress(ELF64_HEAD * 8)[:40])


class SwapAreaTests(unittest.TestCase):
    def test_swap_areas_one_area(self):
        self.assertEqual(s01.swap_areas(SWAPS_HEADER + DEBIAN_SWAP), ["/dev/nvme1n1p3"])

    def test_swap_areas_several_areas(self):
        self.assertEqual(s01.swap_areas(SWAPS_HEADER + DEBIAN_SWAP + SWAP_FILE + TARGET_SWAP),
                         ["/dev/nvme1n1p3", "/swapfile", "/dev/dm-0"])

    def test_swap_areas_target_first(self):
        self.assertEqual(s01.swap_areas(SWAPS_HEADER + TARGET_SWAP + DEBIAN_SWAP), ["/dev/dm-0", "/dev/nvme1n1p3"])

    def test_swap_areas_header_only(self):
        self.assertEqual(s01.swap_areas(SWAPS_HEADER), [])

    def test_swap_areas_without_header_is_unparseable(self):
        for text in (DEBIAN_SWAP, TARGET_SWAP + DEBIAN_SWAP, ""):
            with self.subTest(text=text), self.assertRaises(Unparseable):
                s01.swap_areas(text)

    def test_swap_areas_malformed_line_is_unparseable(self):
        for line in ("garbage\n", "/dev/nvme1n1p3 partition 8388604 0\n", "/dev/nvme1n1p3 disk 8388604 0 -2\n",
                     "/dev/nvme1n1p3 partition 8388604 x -2\n", "\n"):
            with self.subTest(line=line), self.assertRaises(Unparseable):
                s01.swap_areas(SWAPS_HEADER + line + DEBIAN_SWAP)


class OpenCountTests(unittest.TestCase):
    def test_open_counts_one_device(self):
        self.assertEqual(s01.open_counts(TARGET_LV), {"qubes_dom0-swap": "0"})

    def test_open_counts_several_devices(self):
        self.assertEqual(s01.open_counts(DEBIAN_LUKS + NO_UUID + TARGET_LV),
                         {"luks-6c1a8e4f": "1", "plain": "2", "qubes_dom0-swap": "0"})

    def test_open_counts_target_first(self):
        self.assertEqual(s01.open_counts(TARGET_LV + DEBIAN_LUKS), {"qubes_dom0-swap": "0", "luks-6c1a8e4f": "1"})

    def test_open_counts_no_devices(self):
        self.assertEqual(s01.open_counts("No devices found\n"), {})

    def test_open_counts_header_line_is_unparseable(self):
        for header in ("Name:Open:UUID\n", "Name             Open UUID\n"):
            with self.subTest(header=header), self.assertRaises(Unparseable):
                s01.open_counts(header + TARGET_LV)

    def test_open_counts_malformed_line_is_unparseable(self):
        for line in ("qubes_dom0-swap 0 LVM-q7Rb\n", "qubes_dom0-swap:x:LVM-q7Rb\n", ":0:LVM-q7Rb\n", "\n", TARGET_LV):
            with self.subTest(line=line), self.assertRaises(Unparseable):
                s01.open_counts(TARGET_LV + line)


class WindowLenderUnitTests(unittest.TestCase):
    def test_window_lender_unit_pattern_is_collects(self):
        from lendqa.collectors import lab
        self.assertEqual(s01.WINDOW_LENDER_UNIT.pattern, lab.WINDOW_LENDER_UNIT.pattern)


if __name__ == "__main__":
    unittest.main()

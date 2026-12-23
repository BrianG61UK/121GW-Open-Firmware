"""link.py: the version of our BLE112 module firmware, read from the end of its state (ble-module src/att.c load_state)."""
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import support      # noqa: E402,F401  (the import path)
from meter121 import link      # noqa: E402

COUNTERS = bytes(2 * 12)


class ModuleVersion(unittest.TestCase):
    def test_format_2(self):
        state = bytes([2, 0, 0x13, 15, 0x18, 0, 1, 12]) + COUNTERS + b'M-1.00'
        self.assertEqual(link.module_version(state), 'M-1.00')

    def test_format_1_has_none(self):
        """The module firmware before the version numbers (format 1, as on the owner's module until M-1.00)."""
        self.assertEqual(link.module_version(bytes([1, 0, 0x13, 15, 0x18, 0, 1, 12]) + COUNTERS), '')

    def test_short_or_unknown(self):
        self.assertIsNone(link.module_version(b''))
        self.assertIsNone(link.module_version(bytes([2, 0, 0, 0, 0, 0, 1, 12]) + COUNTERS + b'M-1'))
        self.assertIsNone(link.module_version(bytes([3]) + bytes(40)))

    def test_stats_keep_it_only_for_our_module(self):
        st = link.LinkStats()
        st.connected(104, ('write-without-response',), True, 'M-1.00')
        self.assertEqual(st.module_version, 'M-1.00')
        st.connected(23, (), False, 'M-1.00')
        self.assertIsNone(st.module_version)


if __name__ == '__main__':
    unittest.main()

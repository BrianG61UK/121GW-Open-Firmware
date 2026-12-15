"""Remote key frames (codes of key/keys.s) and the readable diagnosis text."""
import unittest

from support import frames  # noqa: F401  (sets the import path)
from meter121 import diag, keys


class Keys(unittest.TestCase):
    def test_short_and_long_codes(self):
        # key/keys.s fn_08014AE6: 1 RANGE, 2 HOLD, 3 REL, 4 PEAK, 5 MODE, 6 MIN/MAX, 7 MEM, 8 SETUP; long = 0x80 + code
        for n, name in enumerate(('RANGE', 'HOLD', 'REL', 'PEAK', 'MODE', 'MINMAX', 'MEM', 'SETUP'), 1):
            self.assertEqual(keys.code(name), n)
            self.assertEqual(keys.code(name, long=True), 0x80 | n)
        self.assertEqual(keys.frame('REL'), b'\xF4' + b'0303')
        self.assertEqual(keys.frame('setup', True), b'\xF4' + b'8888')
        self.assertEqual(keys.frame('min/max'), b'\xF4' + b'0606')

    def test_frames_are_accepted_by_the_reassembler(self):
        r = frames.Reassembler()
        self.assertEqual(r.feed(keys.frame('MEM', True)), [(frames.KEY_ECHO, keys.frame('MEM', True))])

    def test_unknown_names(self):
        for bad in ('', 'POWER', 'REL2', None):
            with self.assertRaises(ValueError):
                keys.code(bad)


class Diag(unittest.TestCase):
    def test_readable_text(self):
        v = [2, 3 << 8 | 17, 5, 2 | 2 << 8, 0x0002, 1, 0, 0b10, 0x5, 12, 300, 0x10, 4, 0x0900, 0x0000, 7, 3, 9, 11, 1, 2]
        self.assertEqual(len(v), diag.BASE_COUNT)                     # a firmware before F-1.11
        t = diag.explain(v)
        self.assertNotIn('last write wait', t)
        t26 = diag.explain(v + [2, 61, 0x8000 | 0 << 8 | 1, 3, 1])  # F-1.11: wait 2 for 61 ticks, ACMD22 said 1 block
        self.assertEqual(len(v) + 5, diag.COUNT)
        self.assertIn("last write wait that ran out: wait 2 (the card's busy) after 61 ticks", t26)
        self.assertIn('last ACMD22 answer: SD error 0, 1 block(s) written; 3 late block(s) confirmed, 1 block(s) written again', t26)
        self.assertIn('2 failed card sessions in this transfer', t)
        self.assertIn('step write, FatFs result 17', t)
        self.assertIn('write: the end-of-write wait ran out of polls', t)
        self.assertIn("['DCRCFAIL']", t)
        self.assertIn('card status 0x00000900: state tran', t)
        self.assertIn('11 SCR reads since power-on, 1 of them with no word and 2 with one word', t)

    def test_stall_registers(self):
        # F-1.40 (D3): reason 4 and STATUS 57..69 of a stall that CMD12 did not end
        v = [0] * 26
        v[3] = 1 | 4 << 8
        regs = [3, 0x0976, 0x9B, 512, 0x2000, 128, 0x32A, 0xFFFF, 0x8B, 0, 12, 0x0B00, 0]
        t = diag.explain(v, 1, regs)
        self.assertIn('read: card did not return to the transfer state after the CMD12 of a stall', t)
        self.assertIn('1 read stall(s) ended with CMD12', t)
        self.assertIn('CLKCR 0x0976 (CLKDIV 118, bus 4 bit), DCTRL 0x009B (DTEN 1, DMAEN 1), DLEN 512', t)
        self.assertIn("STA 0x2000 ['RXACT'], FIFOCNT 128", t)
        self.assertIn('CMD12: SD error 0, RESPCMD 12, R1 0x00000B00 (state data)', t)
        self.assertNotIn('last read stall', diag.explain(v, 1))

    def test_supply_dips(self):
        # F-1.42 (D5 / D5b): STATUS 70..107, six categories x three levels, the stall snapshot, sectors not watched
        d = [0] * diag.DIPS_COUNT
        d[3:6] = [7, 6, 7]                     # category 1 (card read, Bluetooth on) watched at 2.7 / 2.9 / 3.1 V
        d[18 + 3:18 + 6] = [0, 6, 7]           # of these with a dip
        d[15:18] = [2, 1, 1]                   # category 5 (no card access, Bluetooth on), no dip
        d[36] = 0x4000 | 1 << 8 | 1 << 2 | 1   # last stall: category 1, level 1, dip
        d[37] = 3
        t = diag.explain([0] * 26, 0, None, d)
        self.assertIn('card read, Bluetooth on: 2.7 V 0 of 7, 2.9 V 6 of 6, 3.1 V 7 of 7', t)
        self.assertIn('no card access (1 s windows), Bluetooth on: 2.7 V 0 of 2, 2.9 V 0 of 1, 3.1 V 0 of 1', t)
        self.assertNotIn('card write', t)                                  # categories with nothing watched are left out
        self.assertIn('the last stalled sector (card read, Bluetooth on) was watched at 2.9 V: with a dip', t)
        self.assertIn('3 sector(s) not watched', t)
        self.assertIn('nothing watched yet', diag.explain_dips([0] * diag.DIPS_COUNT))
        self.assertNotIn('supply dips', diag.explain([0] * 26, 0, None, d[:8]))   # a short list is not explained

    def test_cmd13_polling(self):
        # F-1.44 (D8): STATUS 108..115, the OR and the first card status of the polling, answers, failed polls, sector
        por, first, sector = 0x00080B00, 0x00080B00, 0x12345
        c = [por & 0xFFFF, por >> 16, first & 0xFFFF, first >> 16, 160000 & 0xFFFF, 1, sector & 0xFFFF, sector >> 16]
        t = diag.explain([0] * 26, 1, None, None, c)
        self.assertIn('CMD13 polling at the last read stall: sector 74565, 28928 poll(s) with an answer, 1 failed', t)
        self.assertIn('OR of the card statuses 0x00080B00 (state data, ERROR READY_FOR_DATA)', t)
        self.assertIn('first 0x00080B00 (state data, ERROR READY_FOR_DATA)', t)
        self.assertIn('none recorded', diag.explain_c13([0] * diag.C13_COUNT))
        self.assertNotIn('CMD13 polling', diag.explain([0] * 26, 1, None, None, c[:4]))   # a short list is not explained
        self.assertEqual(diag.C13_INDEX, 108)

    def test_read_wait(self):
        # F-1.45 (D8b): STATUS 116, read blocks whose end did not come within 250 ms
        self.assertIn('3 read block(s) whose end did not come within 250 ms', diag.explain([0] * 26, 1, None, None, None, 3))
        self.assertNotIn('250 ms', diag.explain([0] * 26, 1))
        self.assertEqual(diag.RWAIT_INDEX, 116)

    def test_short_lists_and_no_cmd13(self):
        v = [0, 0, 0, 0, 0, 0, 0]
        self.assertNotIn('CMD13', diag.explain(v))
        v = [0] * 16
        v[13] = v[14] = 0xFFFF
        self.assertIn('no CMD13 answer', diag.explain(v))


if __name__ == '__main__':
    unittest.main()

"""The clock test (firmware F-1.55 on, meter121/clocktest.py): decoding of the meter's result, the verdict, the run
through the meter API with the fake meter (tests/support.py), the log file and the firmware gate."""
import os
import struct
import unittest

from support import card
from test_app import AppCase, wait
from meter121 import app as app_mod, clocktest


def result(reason=0, n=60, ms=1000, wrong=0, long_=0, mismatch=0, invalid=0, dc=0, hz=4194304, total=None,
           max_gap=1, ckst=1):
    """Result bytes as rtc/clktest.s ct_api_result writes them."""
    if total is None:                                  # TIM2 counts of n chip seconds of `ms` each
        total = round(n * ms / 1000.0 * hz / clocktest.TIM_PSC1)
    iv = [ms] * n
    head = bytes([1, reason, n, wrong, long_, mismatch, invalid, dc]) + bytes([0x26, 0x12, 0x29, 0x01, 0x10, 0x30, 0x05])
    head += bytes([ckst]) + struct.pack('<II', hz, total) + struct.pack('<HHH', max(iv or [0]), min(iv or [0]), max_gap)
    return head + struct.pack('<%dH' % n, *iv)


class Decode(unittest.TestCase):
    def test_fields(self):
        r = clocktest.decode(result(n=60, wrong=1, dc=1))
        self.assertEqual((r['version'], r['reason'], r['n'], r['wrong'], r['dc']), (1, 0, 60, 1, 1))
        self.assertEqual(r['regs'], [0x26, 0x12, 0x29, 0x01, 0x10, 0x30, 0x05])
        self.assertEqual((r['hz'], r['max_ms'], r['min_ms'], r['max_gap']), (4194304, 1000, 1000, 1))
        self.assertEqual(len(r['intervals']), 60)
        self.assertEqual(len(result()), clocktest.RESULT_MAX)

    def test_short(self):
        with self.assertRaises(ValueError):
            clocktest.decode(result()[:29])
        with self.assertRaises(ValueError):
            clocktest.decode(result()[:100])            # 60 steps need 150 bytes


class Verdict(unittest.TestCase):
    def test_normal(self):
        head, found = clocktest.verdict(clocktest.decode(result()))
        self.assertTrue(head.startswith('normal: 1.0000 s per chip second'), head)
        self.assertEqual(found, [])

    def test_four_times_slow(self):
        head, _ = clocktest.verdict(clocktest.decode(result(reason=2, n=37, ms=4000, long_=37)))
        self.assertIn('FAULT: the clock chip runs 4.0 times slow', head)

    def test_stopped(self):
        head, _ = clocktest.verdict(clocktest.decode(result(reason=1, n=0)))
        self.assertIn('did not count', head)

    def test_interrupted(self):
        for reason in (3, 4, 5, 6):
            head, _ = clocktest.verdict(clocktest.decode(result(reason=reason, n=10)))
            self.assertTrue(head.startswith('not finished: '), head)
            self.assertIn('run the test again', head)

    def test_limits_of_normal(self):
        self.assertTrue(clocktest.verdict(clocktest.decode(result(ms=1029)))[0].startswith('normal'))
        head = clocktest.verdict(clocktest.decode(result(ms=1031)))[0]
        self.assertTrue(head.startswith('FAULT: the clock chip runs 3.1 % slow'), head)
        head = clocktest.verdict(clocktest.decode(result(ms=960)))[0]
        self.assertTrue(head.startswith('FAULT: the clock chip runs 4.0 % fast'), head)
        head = clocktest.verdict(clocktest.decode(result(ms=250)))[0]
        self.assertTrue(head.startswith('FAULT: the clock chip runs 4.0 times fast'), head)

    def test_findings(self):
        _, found = clocktest.verdict(clocktest.decode(result(wrong=2, mismatch=1, invalid=1, dc=1)))
        text = ' '.join(found)
        for word in ('skipped or repeated a second 2', 'read differently twice', 'outside its range', 'low supply'):
            self.assertIn(word, text)

    def test_busy_meter(self):
        head, found = clocktest.verdict(clocktest.decode(result(ms=1040, wrong=1, max_gap=80)))
        self.assertEqual(head, 'no verdict: the meter was busy during the test - run the test again')
        self.assertIn('the meter was busy', found[0])
        self.assertFalse(any('skipped' in f for f in found))   # a busy gap explains the skip

    def test_app_rate(self):
        self.assertIsNone(clocktest.app_rate([]))
        self.assertIsNone(clocktest.app_rate([(0.0, 1), (1.0, 1)]))
        s = [(t * 1.0, t // 4) for t in range(41)]      # one chip second each 4 computer seconds
        self.assertAlmostEqual(clocktest.app_rate(s), 0.25)
        s = [(t * 1.0, 0) for t in range(7)] + [(7.0 + t, 1 + t) for t in range(59)]   # count 0 until the second edge
        self.assertAlmostEqual(clocktest.app_rate(s), 1.0)


class Run(AppCase):
    def setUp(self):
        super().setUp()
        self.meter.api_fw = self.meter.clock_fw = True
        self.app.version = 'F-1.55'
        old = clocktest.POLL_S, app_mod.SHOW_WAIT
        clocktest.POLL_S, app_mod.SHOW_WAIT = 0.01, 0.3
        self.addCleanup(lambda: (setattr(clocktest, 'POLL_S', old[0]), setattr(app_mod, 'SHOW_WAIT', old[1])))

    def run_test(self):
        r = self.app.command({'clock_test': True})
        self.assertEqual(set(r), {'ok', 'job'})
        self.assertTrue(self.app.state()['clocktest']['busy'] or self.app.clocktest_st['done_job'] >= r['job'])
        self.assertTrue(wait(lambda: self.app.state()['clocktest']['done_job'] >= r['job'], 10.0), 'clock test did not end')
        return self.app.state()['clocktest']

    def test_good_chip(self):
        self.meter.ct_result = result()
        st = self.run_test()
        self.assertIsNone(st['error'])
        self.assertTrue(st['verdict'].startswith('normal'), st['verdict'])
        self.assertFalse(st['busy'])
        self.assertTrue(st['name'].startswith('121GW-clocktest-') and st['name'].endswith('.txt'))
        self.assertEqual(os.path.dirname(st['file']), self.app.folder)
        with open(st['file'], encoding='utf-8') as f:
            text = f.read()
        self.assertIn('verdict      normal', text)
        self.assertIn('firmware     F-1.55', text)
        self.assertNotIn(self.tmp, text)                # anonymised: no path
        ct = [(t, p) for t, p in self.meter.sent if t in (clocktest.T_CLKTEST, clocktest.T_CLKRESULT)]
        self.assertEqual(ct[0], (clocktest.T_CLKTEST, clocktest.START))
        self.assertEqual([t for t, _ in ct[1:]], [clocktest.T_CLKRESULT] * (self.meter.ct_polls + 1))

    def test_slow_chip_named_in_log(self):
        self.meter.ct_result = result(reason=2, n=37, ms=4000, long_=37)
        st = self.run_test()
        self.assertIn('4.0 times slow', st['verdict'])
        with open(st['file'], encoding='utf-8') as f:
            self.assertIn('4.0 times slow', f.read())

    def test_logging_refused(self):
        self.meter.where_flags = 0b10
        st = self.run_test()
        self.assertIn('stop logging first', st['error'])
        self.assertEqual(st['verdict'], '')
        with open(st['file'], encoding='utf-8') as f:
            self.assertIn('stop logging first', f.read())

    def test_meter_silent(self):
        self.meter.ct_silent = True
        st = self.run_test()
        self.assertIn('did not answer the start', st['error'])

    def test_old_firmware(self):
        self.app.version = 'F-1.54'
        with self.assertRaises(RuntimeError) as e:
            self.app.command({'clock_test': True})
        self.assertIn('F-1.55 or newer', str(e.exception))
        self.assertFalse(self.app.state()['clocktest']['supported'])
        self.assertEqual(self.meter.sent, [])

    def test_original_firmware(self):
        self.app.fw_kind = 'original'
        with self.assertRaises(RuntimeError):
            self.app.command({'clock_test': True})

    def test_not_connected(self):
        self.app.link.state = 'idle'
        with self.assertRaises(RuntimeError) as e:
            self.app.command({'clock_test': True})
        self.assertIn('not connected', str(e.exception))
        self.app.link.state = 'connected'


if __name__ == '__main__':
    unittest.main()

"""Induced emulator test of the DC mV update rates (GitHub issue 50, production image, src/mdc/ad1.s mdc_retune).

    python -I emulator/scripts/test_mv_rate.py [image]      default firmware/build/EEVBlog.bin

Issue 50: DC mV, RANGE twice (the fixed two-decimal range 1, 500.00 mV) showed a new value 16 times a second (16
results of 3.918 ms per mean, every mean displayed); the manual gives 5 times per second nominal, v2.05 4.4..4.6.
F-1.53: 51 results per mean in range 1 outside calibration mode (199.8 ms); the first value after a range change is
still the early mean of MDC_NFIRST results, so it comes as fast as before.

Means are counted as stores to the mean 0x20007DD4 (ad1_accumulate_average: every completed mean and the early mean
of MDC_NFIRST samples), over a window of emulated time read from the emulator clock (one advance(0.005) moves 10 ms).
  M1 auto at 3 mV, RANGE twice (meter_range 1, two decimals): 4.5..5.5 means per second
  M2 autorange into range 1 (0.3 V input): 4.5..5.5 means per second
  M3 range 0 (auto at 3 mV, RANGE once: held): 1.4..1.9 means per second (608 ms, unchanged)
  M4 time to the first digits of the new range: from the second RANGE press (0 -> 1) and from an autorange step 0 -> 1
     at most 0.15 s; autorange 1 -> 0 at most 0.40 s, timed to digits of the new range that read the input (F-1.52
     and F-1.53 in this emulator: 0.070 s, 0.110 s and 0.330 s; the limits keep the first value after a range change
     as fast as before)
  M5 a 0.300 V input reads 300.00 +- 0.05 in range 1
The helpers are those of test_backlight_timer.py.
"""
import os
import re
import sys

from unicorn import UC_HOOK_MEM_WRITE

sys.dont_write_bytecode = True                       # keep the tree free of __pycache__
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import test_backlight_timer as T  # noqa: E402

ADDR_MODE = 0x2000803C
ADDR_RANGE = 0x2000803D
ADDR_MEAN = 0x20007DD4                               # mean of the block just completed (ad1_accumulate_average)
TWO_DEC = re.compile(r'^ *-?\d{1,3}\.\d\d$')         # range 1 digits, e.g. "300.00", "  3.10"
THREE_DEC = re.compile(r'^ *-?\d{1,2}\.\d\d\d$')     # range 0 digits, e.g. " 3.000"


def volts(e, v):
    e.command({'input': {'kind': 'V', 'value': v, 'ac': False}})


def main_text(e):
    return T.DEC.text(e.snapshot()['lcd'])[0]


def meter(image, v):
    e = T.make(image)
    e.command({'dial': 3})
    volts(e, v)
    e.advance(3.0)
    return e


def means_per_second(e, seconds, levels):
    """Means per emulated second over `seconds`, the input alternating between `levels` every 0.5 s."""
    n = [0]

    def wrote(_uc, _access, _addr, _size, _value, _ud):
        n[0] += 1
    uc = e.m.uc
    hook = uc.hook_add(UC_HOOK_MEM_WRITE, wrote, begin=ADDR_MEAN, end=ADDR_MEAN)
    uc.ctl_flush_tb()                                # code translated before the hook existed takes it too
    t0 = T.now(e)
    try:
        k = 0
        while T.now(e) - t0 < seconds:
            volts(e, levels[k % 2])
            e.advance(0.5)
            k += 1
    finally:
        uc.hook_del(hook)
    return n[0] / (T.now(e) - t0)


def time_to(e, pattern, want, tol, limit=2.0):
    """Emulated seconds until the main display matches `pattern` and reads `want` +- `tol` (None if not within
    `limit`).  The value check matters: at an apply the new decimal point is drawn over the old digits (mode/mode.s
    fn_080171FA), so a stale " 3.000" reads "30.00" and matches the two-decimal pattern before any value of the new
    range exists."""
    t0 = T.now(e)
    while T.now(e) - t0 < limit:
        e.advance(0.01)
        txt = main_text(e)
        if pattern.match(txt) and abs(float(txt) - want) <= tol:
            return T.now(e) - t0
    return None


def in_range(e, want):
    r = T.rd(e, ADDR_RANGE)
    T.check('meter_range %d (mode %d)' % (want, T.rd(e, ADDR_MODE)), r == want, 'range %d, shown %r' % (r, main_text(e)))
    return r == want


def run_tests(image):
    print('M1 DCmV, auto at 3 mV, RANGE twice')
    e = meter(image, 0.003)
    T.press(e, 'RANGE')
    T.press(e, 'RANGE', gap=0.0)
    dt = time_to(e, TWO_DEC, 3.0, 0.1)                # from the release of the second press
    e.advance(1.0)
    if in_range(e, 1):
        r = means_per_second(e, 6.0, (0.0030, 0.0031))
        T.check('M1 range 1 (RANGE twice): 4.5..5.5 means per second', 4.5 <= r <= 5.5, '%.2f per second' % r)
    T.check('M4 RANGE 0 -> 1: first two-decimal digits within 0.15 s', dt is not None and dt <= 0.15,
            'none' if dt is None else '%.3f s' % dt)
    print('M2 autorange into range 1')
    e = meter(image, 0.003)
    volts(e, 0.3)
    dt = time_to(e, TWO_DEC, 300.0, 0.2)
    T.check('M4 autorange 0 -> 1: first two-decimal digits within 0.15 s', dt is not None and dt <= 0.15,
            'none' if dt is None else '%.3f s' % dt)
    e.advance(1.0)
    if in_range(e, 1):
        r = means_per_second(e, 6.0, (0.300, 0.3001))
        T.check('M2 autorange range 1: 4.5..5.5 means per second', 4.5 <= r <= 5.5, '%.2f per second' % r)
        volts(e, 0.300)                               # the window ended on either level
        e.advance(1.5)
        txt = main_text(e).strip()
        try:
            v = float(txt)
        except ValueError:
            v = None
        T.check('M5 0.300 V reads 300.00 +- 0.05', v is not None and abs(v - 300.0) <= 0.05, repr(txt))
    volts(e, 0.003)
    dt = time_to(e, THREE_DEC, 3.0, 0.01)
    T.check('M4 autorange 1 -> 0: first three-decimal digits within 0.40 s', dt is not None and dt <= 0.40,
            'none' if dt is None else '%.3f s' % dt)
    print('M3 range 0 held')
    e = meter(image, 0.003)
    T.press(e, 'RANGE')
    e.advance(1.0)
    if in_range(e, 0):
        r = means_per_second(e, 8.0, (0.0030, 0.0031))
        T.check('M3 range 0: 1.4..1.9 means per second', 1.4 <= r <= 1.9, '%.2f per second' % r)


def main(argv):
    image = argv[0] if argv else os.path.join(T.ROOT, 'firmware', 'build', 'EEVBlog.bin')
    run_tests(image)
    print('RESULT', ('FAIL: ' + ', '.join(T.fails)) if T.fails else 'ALL PASS', flush=True)
    return 1 if T.fails else 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))

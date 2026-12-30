"""Induced emulator test of autorange while logging, optional (production image, F-1.56, FEATURES.md 2.56, DESIGN.md 10
IMP-78, GitHub issue 53).

    python -I emulator/scripts/test_log_autorange.py [image]      default firmware/build/EEVBlog.bin (production build)

DCV with a FAT32 card image; logging started and stopped with MEM long; the CSV is read back from the card image.
  T1 LrnG (default, EEPROM 0x2D9 = 0): the log keeps its range: 20 V and -20 V on the 5 V range are overload rows; MAX
     is the 1.5 V row, MIN the negative overload row.
  T2 LAuto (0x2D9 = 1): autorange works during the log (meter_range changes, range_manual stays 0); every data row is
     within 1 % of the input of its step or between the inputs of a step (at most 3 such rows per step); MAX is a 20 V
     row, MIN a 1.0 V row (raw counts would name the 4.5 V row as MAX: 45000 counts on the 5 V range against 20000 on the
     50 V range); after the log the range is automatic again.
  T3 LAuto, REL on at the log start: the log keeps its range (REL had fixed it), as before.
  T4 MEM view of the LAuto log: every record is drawn with the decimal point of its own range.
  T5 LAuto with tr-Ch (threshold 255): a range change gives a record.
  T6 the page LrnG / LAuto: tr -> LrnG -> In in the measurement walk, edit and save change only EEPROM 0x2D9.
  T7 LAuto in FREQ (40 Hz -> 170 Hz -> 2 kHz -> 40 Hz, the case of issue 53), CAP and DCmVA: the range changes, every
     row matches an input of its step, MAX is the largest input.
"""
import os
import sys

sys.dont_write_bytecode = True                       # keep the tree free of __pycache__
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import test_log_trigger as L  # noqa: E402
T = L.T
from emu.fat32 import Volume  # noqa: E402

ADDR_RANGE = 0x2000803D                              # meter_range
ADDR_MANUAL = 0x20008042                             # range_manual
ADDR_MEMVIEW = 0x20007FE4                            # key_mem_view
ADDR_DP_SHOWN = 0x20007FED                           # MEM view decimal point (log_dp_shown)
ADDR_ITEM = 0x20008037
EE_LRNG = 0x2D9
DCV_DP = [4, 3, 2, 1, 2]                             # mode/mode.s dec_table row of DCV (mode 1)
ITEM_TR, ITEM_LRNG, ITEM_IN = 30, 50, 9


def csv_lines(path):
    with Volume(path) as v:
        for p, ent in v.walk():
            if p.upper().endswith('.CSV'):
                return v.read_chain(ent['cluster'], ent['size']).decode('latin1').split('\r\n')
    return []


UNIT = {'V': 1.0, 'mV': 1e-3, 'Hz': 1.0, 'KHz': 1e3, 'nF': 1e-9, 'uF': 1e-6, 'mVA': 1e-3, 'VA': 1.0}


def volts_of(f):
    """Value of a data or MIN / MAX row in the base unit (fields value, unit: V, Hz, F, VA); None for an overload row."""
    try:
        v = float(f[0])
    except ValueError:
        return None
    return v * UNIT[f[1].strip()]


def log_run(image, lrng, steps, trig=(0, 1), rel=False, meter=None, apply=None):
    """Log while the input steps ((volts, seconds), ...); returns (data rows, MAX row, MIN row, ranges seen, emulator
    values after the stop (range_manual, meter_range))."""
    ee = {**L.ee_trig(*trig), EE_LRNG: lrng}
    e = (meter or L.meter)(image, ee)
    apply = apply or L.volts
    apply(e, steps[0][0])
    e.advance(3.0)
    if rel:
        T.press(e, 'REL', gap=0.5)
    card = T.Emulator.sdcard_path
    T.check('logging started', L.start(e))
    ranges, manual = set(), set()
    for v, wait in steps:
        apply(e, v)
        t = 0.0
        while t < wait:
            e.advance(0.5)
            t += 0.5
            ranges.add(T.rd(e, ADDR_RANGE))
            manual.add(T.rd(e, ADDR_MANUAL))
    T.long_press(e, 'MEM')
    e.advance(3.0)
    T.check('logging stopped', T.rd(e, L.ADDR_LOGGING) == 0)
    after = (T.rd(e, ADDR_MANUAL), T.rd(e, ADDR_RANGE))
    s = e.snapshot()
    T.check('no unmodelled access, no safety violation', s['unmodelled'] == 0 and not s['safety'])
    del e                                            # the card image is complete once the meter has written it
    lines = csv_lines(card)
    data = [ln.split(',') for ln in lines if ln.split(',')[0].isdigit()]
    mm = {}
    for tag in ('MAX', 'MIN'):
        r = [ln.split(',') for ln in lines if ln.startswith(tag + ',')]
        mm[tag] = r[0] if len(r) == 1 else None
    return data, mm['MAX'], mm['MIN'], ranges, manual, after


def t1(image):
    print('T1 LrnG (default): the log keeps its range')
    data, mx, mn, ranges, manual, after = log_run(image, 0, [(1.0, 4.0), (20.0, 4.0), (1.5, 4.0), (-20.0, 4.0), (1.0, 3.0)])
    T.check('range fixed during the log', ranges == {0} and manual == {1}, 'ranges=%r manual=%r' % (ranges, manual))
    ol = [f for f in data if volts_of(f[4:6]) is None]
    T.check('overload rows for 20 V and -20 V', len(ol) >= 4, 'ol rows=%d' % len(ol))
    T.check('MAX is the 1.5 V row', mx is not None and mx[3] == '01.5000', 'max=%r' % (mx,))
    T.check('MIN is a negative overload row', mn is not None and volts_of(mn[3:5]) is None and '-' in mn[3], 'min=%r' % (mn,))
    T.check('after the log: automatic range again', after[0] == 0, 'range_manual=%d' % after[0])


def check_rows(data, steps):
    inputs = [v for v, _ in steps]
    i, between, ok = 0, {}, True
    for f in data:
        v = volts_of(f[4:6])
        if v is None:
            T.check('row %s: no overload with autorange' % f[0], False, 'row=%r' % f)
            ok = False
            continue
        if abs(v - inputs[i]) <= 0.01 * abs(inputs[i]):
            continue
        if i + 1 < len(inputs) and abs(v - inputs[i + 1]) <= 0.01 * abs(inputs[i + 1]):
            i += 1
            continue
        if i + 1 < len(inputs) and min(inputs[i], inputs[i + 1]) < v < max(inputs[i], inputs[i + 1]):
            between[i] = between.get(i, 0) + 1
            continue
        T.check('row %s: %s %s matches the input %.4f V' % (f[0], f[4], f[5], inputs[i]), False, 'row=%r' % f)
        ok = False
    T.check('every row matches an input of its step', ok)
    T.check('at most 3 rows between two inputs per step', all(n <= 3 for n in between.values()), 'between=%r' % between)
    T.check('all steps reached', i == len(inputs) - 1, 'step %d of %d' % (i, len(inputs) - 1))


def t2(image):
    print('T2 LAuto: autorange during the log')
    steps = [(1.0, 5.0), (4.5, 5.0), (20.0, 6.0), (1.0, 6.0)]
    data, mx, mn, ranges, manual, after = log_run(image, 1, steps)
    T.check('range changed during the log', len(ranges) >= 2 and manual == {0}, 'ranges=%r manual=%r' % (ranges, manual))
    check_rows(data, steps)
    T.check('MAX is a 20 V row', mx is not None and abs(volts_of(mx[3:5]) - 20.0) <= 0.2, 'max=%r' % (mx,))
    T.check('MIN is a 1.0 V row', mn is not None and abs(volts_of(mn[3:5]) - 1.0) <= 0.01, 'min=%r' % (mn,))
    T.check('after the log: automatic range', after[0] == 0, 'range_manual=%d' % after[0])
    print('T2b LAuto, interval 0 (5 records per second)')
    steps = [(1.0, 3.0), (20.0, 4.0), (1.0, 4.0), (4.5, 3.0)]
    data, mx, mn, ranges, manual, after = log_run(image, 1, steps, trig=(0, 0))
    check_rows(data, steps)


def t3(image):
    print('T3 LAuto, REL on at the start: the range stays fixed')
    data, mx, mn, ranges, manual, after = log_run(image, 1, [(1.0, 4.0), (20.0, 4.0)], rel=True)
    T.check('range fixed during the log', len(ranges) == 1 and manual == {1}, 'ranges=%r manual=%r' % (ranges, manual))


def t4(image):
    print('T4 MEM view: each record with its own decimal point')
    e = L.meter(image, {**L.ee_trig(0, 1), EE_LRNG: 1})
    T.check('logging started', L.start(e))
    for v in (1.0, 20.0, 1.0):
        L.volts(e, v, 6.0)
    T.long_press(e, 'MEM')
    e.advance(2.0)
    T.press(e, 'MEM', gap=0.5)
    T.check('MEM view open', T.rd(e, ADDR_MEMVIEW) != 0)
    seen, ok = set(), True
    for _ in range(20):
        rng = T.rd(e, 0x2000801F)                    # log_view_range1 of the drawn record
        dp = T.rd(e, ADDR_DP_SHOWN)
        seen.add(rng)
        if rng >= len(DCV_DP) or dp != DCV_DP[rng]:
            ok = False
            T.check('record of range %d drawn with %d places' % (rng, DCV_DP[rng] if rng < len(DCV_DP) else -1), False, 'dp=%d' % dp)
        T.press(e, 'REL', gap=0.4)                   # the next record
    T.check('records of two ranges seen', len(seen) >= 2, 'ranges=%r' % seen)
    T.check('every record drawn with its own range', ok)


def t5(image):
    print('T5 LAuto with tr-Ch: a range change gives a record')
    e = L.meter(image, {**L.ee_trig(1, 0, 255), EE_LRNG: 1})
    T.check('logging started', L.start(e))
    e.advance(3.0)
    n0 = L.total(e)
    e.advance(3.0)
    T.check('steady: no more records', L.total(e) == n0, 'records=%d' % L.total(e))
    r0 = T.rd(e, ADDR_RANGE)
    L.volts(e, 20.0, 5.0)
    T.check('range changed', T.rd(e, ADDR_RANGE) != r0)
    T.check('a record after the range change', L.total(e) > n0, 'records %d -> %d' % (n0, L.total(e)))


def t6(image):
    print('T6 the page LrnG / LAuto')
    e = L.meter(image, {})
    e.m.uc.mem_write(ADDR_ITEM, bytes([ITEM_TR]))
    # the LCD decoder reads G as 9 and t as T: "LrnG " shows as 'Lrn9 ', "LAuto" as 'LAuTo'
    T.press(e, 'SETUP', gap=0.4)
    T.check('tr (tr-In) -> LrnG', T.rd(e, ADDR_ITEM) == ITEM_LRNG and T.sub_text(e) == 'Lrn9 ', 'item=%d sub=%r' % (T.rd(e, ADDR_ITEM), T.sub_text(e)))
    before = bytes(e.m.eeprom)
    T.long_press(e, 'SETUP')
    T.press(e, 'REL', gap=0.4)
    T.long_press(e, 'SETUP')
    e.advance(1.0)
    diff = {i: (before[i], e.m.eeprom[i]) for i in range(len(before)) if before[i] != e.m.eeprom[i]}
    T.check('save changed only 0x2D9: -> 1', diff == {EE_LRNG: (before[EE_LRNG], 1)}, 'diff=%r' % (diff,))
    T.check('the page shows LAuto', T.sub_text(e) == 'LAuTo', 'sub=%r' % T.sub_text(e))
    T.press(e, 'SETUP', gap=0.4)
    T.check('LrnG -> In', T.rd(e, ADDR_ITEM) == ITEM_IN)
    e = L.meter(image, L.ee_trig(1, 0, 5))
    e.m.uc.mem_write(ADDR_ITEM, bytes([31]))         # Ch (with tr-Ch)
    T.press(e, 'SETUP', gap=0.4)
    T.check('Ch -> LrnG', T.rd(e, ADDR_ITEM) == ITEM_LRNG)
    s = e.snapshot()
    T.check('no unmodelled access, no safety violation', s['unmodelled'] == 0 and not s['safety'])


def hz_meter(image, ee):
    T.Emulator.sdcard_path, T.Emulator.sdcard_mb = L.card(), 64
    e = T.make(image, {0x1E: 0, 0x00A: 6, **ee})       # Hz position, rotary memory FREQ (mode 6)
    e.command({'dial': 4})
    return e


def hz(e, f):
    e.command({'input': {'kind': 'Hz', 'value': f, 'duty': 0.5}})


def cap_meter(image, ee):
    T.Emulator.sdcard_path, T.Emulator.sdcard_mb = L.card(), 64
    e = T.make(image, {0x1E: 0, 0x00B: 12, **ee})      # ohm position, rotary memory CAP (mode 12)
    e.command({'dial': 5})
    return e


def cap(e, c):
    e.command({'input': {'kind': 'F', 'value': c}})


def va_meter(image, ee):
    T.Emulator.sdcard_path, T.Emulator.sdcard_mb = L.card(), 64
    e = T.make(image, {0x1E: 0, **ee})
    e.command({'jack': 'mA', 'plugged': True})
    e.command({'dial': 6})
    e.advance(2.0)
    for _ in range(4):                               # MODE to DCmVA (mode 23), as test_log_va.py
        if T.rd(e, 0x2000803C) == 23:
            break
        T.press(e, 'MODE')
        e.advance(1.5)
    return e


def va(e, p):
    e.command({'input': {'kind': 'VA', 'value': 3.05, 'amps': p / 3.05, 'ac': False}})


def t7(image):
    for name, meter, apply, steps in (
            ('Hz (issue 53: 40 Hz -> 170 Hz)', hz_meter, hz, [(40.0, 6.0), (170.0, 8.0), (2000.0, 8.0), (40.0, 8.0)]),
            ('CAP', cap_meter, cap, [(20e-9, 8.0), (4.7e-6, 12.0), (20e-9, 10.0)]),
            ('DCmVA', va_meter, va, [(0.0076, 8.0), (0.15, 8.0), (0.0076, 8.0)])):
        print('T7 LAuto in %s' % name)
        data, mx, mn, ranges, manual, after = log_run(image, 1, steps, meter=meter, apply=apply)
        T.check('%s: data rows written' % name, len(data) >= 10, 'rows=%d' % len(data))
        T.check('%s: range changed during the log' % name, len(ranges) >= 2 and manual == {0}, 'ranges=%r manual=%r' % (ranges, manual))
        check_rows(data, steps)
        want = max(v for v, _ in steps)
        T.check('%s: MAX row %.4g' % (name, want), mx is not None and volts_of(mx[3:5]) is not None
                and abs(volts_of(mx[3:5]) - want) <= 0.02 * want, 'max=%r' % (mx,))


def main(argv):
    image = argv[0] if argv else os.path.join(T.ROOT, 'firmware', 'build', 'EEVBlog.bin')
    for t in (t1, t2, t3, t4, t5, t6, t7):
        t(image)
    print('RESULT', ('FAIL: ' + ', '.join(T.fails)) if T.fails else 'ALL PASS', flush=True)
    return 1 if T.fails else 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))

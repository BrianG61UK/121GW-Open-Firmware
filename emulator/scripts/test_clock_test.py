"""Induced emulator test of the clock chip test (firmware F-1.55, DESIGN.md 10 IMP-77, firmware/src/rtc/clktest.s):
meter API 0x1D CLKTEST (payload 0 start, 1 stop) and 0x1E CLKRESULT outside the page Ld, against the emulated NJU6350
with its test controls (emu/nju6350.py set_rate, set_halted, skip_seconds, set_supply_volts).

    python -I emulator/scripts/test_clock_test.py [image]         default firmware/build/EEVBlog.bin

One emulated meter with the bundled synthetic EEPROM, Bluetooth on.
  T1 before any test: 0x1E answers status 0x20 with no data; ct_state 0.
  T2 a good chip with one jump: start answers status 0, field 1; while it runs 0x1E answers 0x26 with the steps so far;
     after 25 s the chip jumps one second (skip_seconds(1)).  End: reason 0, 60 steps, exactly 1 step that was not the
     next second, no long step, no mismatch, no invalid value, DC 0, the seven registers as the chip held them at the
     start (BCD), the 60 intervals 980..1020 ms, total * 261 / Hz / 60 within 0.5 % of 1 s, data 30 + 120 bytes.
  T3 a chip four times slow (set_rate(0.25)): reason 2 (150 s), 35..38 steps, every step long, intervals 3950..4050 ms.
  T4 a stopped chip (set_halted): reason 1 within 6 s, 0 steps.
  T5 stop by the app (payload 1): reason 3.
  T6 a set-clock frame F8 during a test: reason 5.
  T7 refused: start while logging (status 3, ct_state unchanged); a payload of 2 bytes and a payload byte 2 (0x22).
  T8 DC: the chip's supply below its detection level for 2 s, then a start: DC 1 in the result (stopped at once).
  T9 when no test runs ct_step and ct_tim_tick change nothing: ct_state stays 2 and ct_ticks unchanged over 3 s.
  T10 the emulator reports no unmodelled access and no safety violation; the EEPROM is unchanged.
The helpers are those of test_meter_api.py, test_bft_files.py, test_bt_upload.py and test_ble_clock.py.
"""
import os
import struct
import sys

sys.dont_write_bytecode = True                       # keep the tree free of __pycache__
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, '..', 'tools'))
import test_backlight_timer as T  # noqa: E402
import test_bft_files as F  # noqa: E402
import test_bt_upload as U  # noqa: E402
import test_ble_clock as C  # noqa: E402
import btft  # noqa: E402

T_CLKTEST, T_CLKRESULT = 0x1D, 0x1E
ST_BUSY, ST_NONE = 0x26, 0x20
ADDR_LOGGING = F.ADDR_LOGGING


class Api:
    def __init__(self, link):
        self.link, self.seq = link, 0

    def ask(self, ptype, payload=b'', timeout=4.0):
        self.seq += 1
        return self.link.send(btft.packet(ptype, self.seq, payload), timeout=timeout)


def symbols(mapfile):
    """Addresses of the module's variables from the linker map."""
    want = ('ct_state', 'ct_ticks')
    out = {}
    with open(mapfile) as f:
        for line in f:
            p = line.split()
            if len(p) == 2 and p[1] in want and p[0].startswith('0x'):
                out[p[1]] = int(p[0], 16)
    return out


def decode(d):
    """The result bytes (rtc/clktest.s header) as a dict."""
    r = dict(version=d[0], reason=d[1], n=d[2], wrong=d[3], long=d[4], mismatch=d[5], invalid=d[6], dc=d[7],
             regs=list(d[8:15]), ckst=d[15])
    r['hz'], r['total'] = struct.unpack_from('<II', d, 16)
    r['max'], r['min'], r['gap'] = struct.unpack_from('<HHH', d, 24)
    r['iv'] = list(struct.unpack_from('<%dH' % r['n'], d, 30))
    r['len'] = len(d)
    return r


def run_until_end(e, api, limit_s, busy=None):
    """Poll 0x1E once a second until status 0; returns (decoded result or None, busy fields seen)."""
    seen = []
    t = 0.0
    while t < limit_s:
        a = api.ask(T_CLKRESULT)
        st = F.status_of(a)
        if st == 0:
            return decode(a.data), seen
        if st == ST_BUSY:
            seen.append(a.field)
            if busy:
                busy(t)
        e.advance(1.0)
        t += 1.0
    return None, seen


def start(api, payload=b'\x00'):
    a = api.ask(T_CLKTEST, payload)
    return F.status_of(a), (a.field if a is not None else None)


def run_tests(image):
    mapfile = os.path.join(os.path.dirname(image), '121gw.map')
    sym = symbols(mapfile)
    T.check('map names ct_state and ct_ticks', set(sym) == {'ct_state', 'ct_ticks'}, repr(sym))
    T.Emulator.sdcard_path = None
    e = T.make(image)
    e.command({'dial': 2})
    e.advance(3.0)
    T.ble_on(e)
    e.advance(1.0)
    link = U.Link(e)
    api = Api(link)
    eeprom_start = bytes(e.m.eeprom)

    print('T1 before any test')
    a = api.ask(T_CLKRESULT)
    T.check('0x1E: status 0x20, no data', F.status_of(a) == ST_NONE and len(a.data) == 0, repr(a))
    T.check('ct_state 0', T.rd(e, sym['ct_state']) == 0)

    print('T2 a good chip with one jump of a second')
    cal = e.nju.calendar()
    st, field = start(api)
    T.check('start: status 0, field 1', (st, field) == (0, 1), repr((st, field)))
    jumped = []

    def jump(t):
        if t >= 25 and not jumped:
            e.nju.skip_seconds(1)
            jumped.append(t)
    r, seen = run_until_end(e, api, 100, jump)
    T.check('ended within 100 s', r is not None)
    if r:
        T.check('busy answers counted steps upwards', seen == sorted(seen) and len(seen) > 50, repr(seen[:5]))
        T.check('reason 0, 60 steps, data 150 bytes', (r['reason'], r['n'], r['len']) == (0, 60, 150), repr(r))
        T.check('one step not the next second (the jump), no long step', (r['wrong'], r['long']) == (1, 0), repr(r))
        T.check('no mismatch, no invalid value, DC 0', (r['mismatch'], r['invalid'], r['dc']) == (0, 0, 0), repr(r))
        want = [cal['year'], cal['month'], cal['date'], cal['dow'], cal['hour']]
        T.check('registers year .. hour as the chip held them', r['regs'][:5] == want, repr((r['regs'], want)))
        T.check('intervals 980 .. 1020 ms', all(980 <= v <= 1020 for v in r['iv']), repr(r['iv']))
        rate = r['total'] * 261 / r['hz'] / r['n']
        T.check('total gives 1 s per step within 0.5 %', abs(rate - 1) < 0.005, '%.5f s' % rate)
        T.check('max / min match the intervals', (r['max'], r['min']) == (max(r['iv']), min(r['iv'])), repr(r))

    print('T3 a chip four times slow')
    e.nju.set_rate(0.25)
    T.check('start: status 0', start(api)[0] == 0)
    r, _ = run_until_end(e, api, 170)
    e.nju.set_rate(1)
    T.check('ended within 170 s', r is not None)
    if r:
        T.check('reason 2 (150 s limit)', r['reason'] == 2, repr(r))
        T.check('35 .. 38 steps, all long', 35 <= r['n'] <= 38 and r['long'] == r['n'], repr(r))
        T.check('intervals 3950 .. 4050 ms', all(3950 <= v <= 4050 for v in r['iv']), repr(r['iv']))
        T.check('every step the next second', r['wrong'] == 0, repr(r))

    print('T4 a stopped chip')
    e.nju.set_halted(True)
    T.check('start: status 0', start(api)[0] == 0)
    r, _ = run_until_end(e, api, 8)
    e.nju.set_halted(False)
    T.check('ended within 8 s', r is not None)
    if r:
        T.check('reason 1, 0 steps', (r['reason'], r['n']) == (1, 0), repr(r))

    print('T5 stop by the app')
    T.check('start: status 0', start(api)[0] == 0)
    e.advance(3.0)
    T.check('stop: status 0', start(api, b'\x01')[0] == 0)
    r, _ = run_until_end(e, api, 3)
    T.check('reason 3', r is not None and r['reason'] == 3, repr(r))

    print('T6 a set-clock frame during the test')
    T.check('start: status 0', start(api)[0] == 0)
    e.advance(3.0)
    link.answers()
    C.send(e, C.clock_frame(26, 12, 29, 12, 0, 0))
    r, _ = run_until_end(e, api, 3)
    T.check('reason 5', r is not None and r['reason'] == 5, repr(r))

    print('T7 refusals')
    e.m.uc.mem_write(ADDR_LOGGING, bytes([1]))
    state0 = T.rd(e, sym['ct_state'])
    T.check('start while logging: status 3', start(api)[0] == 3)
    T.check('  ct_state unchanged', T.rd(e, sym['ct_state']) == state0)
    e.m.uc.mem_write(ADDR_LOGGING, bytes([0]))
    T.check('payload of 2 bytes: 0x22', start(api, b'\x00\x00')[0] == 0x22)
    T.check('payload byte 2: 0x22', start(api, b'\x02')[0] == 0x22)

    print('T8 DC')
    e.nju.set_supply_volts(1.2)
    e.advance(2.0)
    e.nju.set_supply_volts(3.0)
    T.check('start: status 0', start(api)[0] == 0)
    start(api, b'\x01')
    r, _ = run_until_end(e, api, 3)
    T.check('DC 1', r is not None and r['dc'] == 1, repr(r))

    print('T9 nothing runs when no test runs')
    s0, t0 = T.rd(e, sym['ct_state']), e.m.uc.mem_read(sym['ct_ticks'], 4)
    e.advance(3.0)
    T.check('ct_state 2 and ct_ticks unchanged over 3 s',
            s0 == 2 and T.rd(e, sym['ct_state']) == 2 and e.m.uc.mem_read(sym['ct_ticks'], 4) == t0)

    print('T10 emulator')
    T.check('EEPROM unchanged', bytes(e.m.eeprom) == eeprom_start)
    s = e.snapshot()
    T.check('no unmodelled access, no safety violation', s['unmodelled'] == 0 and not s['safety'])


def main(argv):
    image = argv[0] if argv else os.path.join(T.ROOT, 'firmware', 'build', 'EEVBlog.bin')
    run_tests(image)
    print('RESULT', ('FAIL: ' + ', '.join(T.fails)) if T.fails else 'ALL PASS', flush=True)
    return 1 if T.fails else 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))

"""Emulator test of BM-1e (design.md "BM-1e revised", C1, C2', C5', F1-F3): the meter follows the speed in the settings
of our module firmware, answers key code 0xBD, and counts module read-outs.

    python -I emulator/scripts/test_module_settings.py IMAGE_PROBE IMAGE_RELEASE

IMAGE_PROBE is built with `make BLE_BAUD_PROBE=1`, IMAGE_RELEASE is the release build.  The module is the CC2540
debug-interface model of test_module_write.py, wired at power-on, with a flash made here: every byte 0xFF, the original
firmware's two UART set-up records at 0x1FF07 and 0x1FF31 as BAUD_E 11 / BAUD_M 216 (115200), and page 62 with the
settings records of our firmware (ble-module src/flash.c: 36 bytes, byte 0 = 24, byte 1 = 1, number, settings, CRC-16
0x1021 / 0xFFFF of bytes 0..27 low byte first, mark 5A A5 C3 3C at 32).  Expected values are those of flash.c set_load:
the last good record of the 56 slots.
  S1 one good record at 19200: ble_module_ours 1, ble_baud_fast 0, bb_result 10
  S2 19200 in slot 0, 115200 in slot 1: 1, 1, 11
  S3 115200 in slot 0, a torn record in slot 1 (CRC wrong): 1, 1, 11
  S4 19200 in slot 0, a torn record in slot 1, 115200 in slot 2: 1, 1, 11
  S5 56 records, 115200 in slots 0..54, 19200 in slot 55: 1, 0, 10
  S6 the mark in slot 0 and no good record: 1, 0, 12
  S7 no record, no mark (original firmware): 0, 1 (page 63: 115200), 1
  S8 switch-on after a speed change (R2): S1's module; a 115200 record is added to the model's flash, Bluetooth is
     switched off and on (long PEAK twice): ble_baud_fast 1, bb_result 11; the time from bb_probe's entry to
     usart2_init_pf15_high at that switch-on is printed
  S9 0xBD (F4 42 44 42 44) in the probe build: echo, then FB 01 FA; not handed to the key routine
  S10 0xBD in the release build: echo only, no FB, not handed to the key routine
  S11 0xB3 (F4 42 33 42 33) in the release build without the module model: STATUS 120 high byte + 1, low byte 5
  S12 every run: no model fault, no forbidden command, no unmodelled access, no safety violation
RUN LIMIT: 1 run of this script.
"""
import os
import sys

sys.dont_write_bytecode = True
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import test_backlight_timer as T  # noqa: E402
import test_bft_files as F  # noqa: E402
from test_flow import ram16  # noqa: E402
from test_module_write import Module  # noqa: E402
from unicorn import UC_HOOK_CODE  # noqa: E402

MARK = bytes([0x5A, 0xA5, 0xC3, 0x3C])
SETUP = bytes([0x42, 0x0B, 0xD8])                    # U1UCR, BAUD_E 11, BAUD_M 216: 115200 (SWRU191F Table 17-1)
P62, REC, SLOTS = 0x1F000, 36, 56
ADDR_KEY_REQ = 0x20008069                            # test_ble_version.py
ADDR_KEY_CODE = 0x2000806D


def crc16(data):
    crc = 0xFFFF
    for b in data:
        crc ^= b << 8
        for _ in range(8):
            crc = (crc << 1 ^ 0x1021 if crc & 0x8000 else crc << 1) & 0xFFFF
    return crc


def record(number, baud, power=15, name=b'121GW', torn=False):
    """One record as ble-module src/flash.c set_store writes it; torn: the CRC does not match."""
    s = bytes([power, baud, len(name)]) + name.ljust(18, b'\0') + bytes(3)
    r = bytearray(bytes([24, 1, number & 0xFF, number >> 8]) + s)
    c = crc16(bytes(r))
    if torn:
        c ^= 0x0101
    r += bytes([c & 0xFF, c >> 8, 0, 0]) + MARK
    assert len(r) == REC
    return bytes(r)


def flash(records=(), mark_only=False):
    f = bytearray(b'\xFF' * 0x20000)
    f[0x1FF07:0x1FF0A] = SETUP
    f[0x1FF31:0x1FF34] = SETUP
    for slot, rec in records:
        f[P62 + slot * REC:P62 + (slot + 1) * REC] = rec
    if mark_only:
        f[P62:P62 + 4] = bytes([0x18, 0x01, 0x00, 0x00])
        f[P62 + 32:P62 + 36] = MARK
    return bytes(f)


def byte(e, image, name):
    return ram16(e, image, name) & 0xFF


def triple(e, image):
    return tuple(byte(e, image, n) for n in ('ble_module_ours', 'ble_baud_fast', 'bb_result'))


def powered(image, fl):
    card, _ = F.build_card()
    T.Emulator.sdcard_path, T.Emulator.sdcard_mb = card, 64
    e = T.make(image)
    cc = Module(e, fl, image)
    e.command({'dial': 2})
    e.advance(3.0)
    T.ble_on(e)
    e.advance(1.5)
    return e, cc


def model_ok(name, e, cc):
    if cc is not None:
        T.check(name + ': no model fault, no forbidden command', not cc.bad, repr(cc.bad[:3]))
    s = e.snapshot()
    T.check(name + ': no unmodelled access, no safety violation', s['unmodelled'] == 0 and not s['safety'],
            'unmodelled %r safety %r' % (s['unmodelled'], s['safety']))


def probe_case(name, image, fl, want):
    print(name)
    e, cc = powered(image, fl)
    got = triple(e, image)
    T.check('%s: ble_module_ours, ble_baud_fast, bb_result = %r' % (name, want), got == want, repr(got))
    model_ok(name, e, cc)
    return e, cc


def sent_after(e, n0):
    """Bytes the meter sent since n0 with the status frames (F2 + 18 bytes, XOR 0) taken out (test_ble_version.py)."""
    data = bytes(e.ble_rx[n0:])
    out, i = bytearray(), 0
    while i < len(data):
        if data[i] == 0xF2 and i + 19 <= len(data):
            x = 0
            for b in data[i:i + 19]:
                x ^= b
            if x == 0:
                i += 19
                continue
        out.append(data[i])
        i += 1
    return bytes(out)


def run_tests(probe, release):
    probe_case('S1 one good record at 19200', probe, flash([(0, record(1, 0))]), (1, 0, 10))
    probe_case('S2 19200 then 115200', probe, flash([(0, record(1, 0)), (1, record(2, 1))]), (1, 1, 11))
    probe_case('S3 115200, then a torn record', probe, flash([(0, record(1, 1)), (1, record(2, 0, torn=True))]),
               (1, 1, 11))
    probe_case('S4 19200, a torn record, 115200', probe,
               flash([(0, record(1, 0)), (1, record(2, 1, torn=True)), (2, record(3, 1))]), (1, 1, 11))
    probe_case('S5 a full page, the last record 19200', probe,
               flash([(k, record(k + 1, 1)) for k in range(SLOTS - 1)] + [(SLOTS - 1, record(SLOTS, 0))]), (1, 0, 10))
    probe_case('S6 the mark, no good record', probe, flash(mark_only=True), (1, 0, 12))
    probe_case('S7 original firmware: no record, no mark', probe, flash(), (0, 1, 1))

    print('S8 switch-on after a speed change (R2)')
    e, cc = powered(probe, flash([(0, record(1, 0))]))
    T.check('S8: before: 19200, bb_result 10', triple(e, probe) == (1, 0, 10), repr(triple(e, probe)))
    cc.flash[P62 + REC:P62 + 2 * REC] = record(2, 1)
    mp = os.path.join(os.path.dirname(os.path.abspath(probe)), '121gw.map')
    marks = {}

    def at(name):
        def hook(uc, address, size, user):
            marks.setdefault(name, []).append(float(e.m.elapsed_s()))
        return hook
    for name in ('bb_probe', 'usart2_init_pf15_high'):
        a = T.symbol(mp, name) & ~1
        e.m.uc.hook_add(UC_HOOK_CODE, at(name), None, a, a)
    T.long_press(e, 'PEAK')                     # Bluetooth off
    e.advance(1.0)
    T.long_press(e, 'PEAK')                     # on: bb_switch_on reads the settings again
    e.advance(1.5)
    T.check('S8: after the switch-on: 115200, bb_result 11', triple(e, probe) == (1, 1, 11), repr(triple(e, probe)))
    t0 = marks.get('bb_probe', [None])[-1]
    t1 = [t for t in marks.get('usart2_init_pf15_high', []) if t0 is not None and t > t0]
    T.check('S8: bb_probe ran before the switch-on', t0 is not None and bool(t1), repr(marks))
    if t0 is not None and t1:
        print('  S8: bb_probe entry to usart2_init_pf15_high: %.1f ms (two records)' % ((t1[0] - t0) * 1000))
    model_ok('S8', e, cc)

    print('S9 0xBD in the probe build')
    e, cc = powered(probe, flash([(0, record(1, 1))]))
    code0 = T.rd(e, ADDR_KEY_CODE)
    n0 = len(e.ble_rx)
    e.usart2.rx_feed(b'\xF4' + b'BDBD')
    e.advance(1.0)
    got = sent_after(e, n0)
    T.check('S9: echo, then FB 01 FA', got == b'\xF4BDBD' + bytes([0xFB, 0x01, 0xFA]), 'got %r' % got[:16])
    T.check('S9: not handed to the key routine', T.rd(e, ADDR_KEY_REQ) == 0 and T.rd(e, ADDR_KEY_CODE) == code0)
    model_ok('S9', e, cc)

    print('S10 0xBD in the release build')
    e = T.make(release)
    e.command({'dial': 2})
    e.advance(3.0)
    T.ble_on(e)
    e.advance(1.0)
    code0 = T.rd(e, ADDR_KEY_CODE)
    n0 = len(e.ble_rx)
    e.usart2.rx_feed(b'\xF4' + b'BDBD')
    e.advance(1.0)
    got = sent_after(e, n0)
    T.check('S10: the echo only', got == b'\xF4BDBD', 'got %r' % got[:16])
    T.check('S10: not handed to the key routine', T.rd(e, ADDR_KEY_REQ) == 0 and T.rd(e, ADDR_KEY_CODE) == code0)
    model_ok('S10', e, None)

    print('S11 0xB3 in the release build without the module: the run counter')
    before = ram16(e, release, 'bd_result')
    e.usart2.rx_feed(b'\xF4' + b'B3B3')
    e.advance(3.0)
    after = ram16(e, release, 'bd_result')
    T.check('S11: STATUS 120 high byte + 1 (0x%04X -> 0x%04X), low byte 5 (no answer)' % (before, after),
            (after >> 8) == ((before >> 8) + 1) & 0xFF and (after & 0xFF) == 5)
    model_ok('S11', e, None)


def main(argv):
    if len(argv) != 2:
        sys.exit(__doc__)
    run_tests(argv[0], argv[1])
    print('RESULT', ('FAIL: ' + ', '.join(T.fails)) if T.fails else 'ALL PASS', flush=True)
    return 1 if T.fails else 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))

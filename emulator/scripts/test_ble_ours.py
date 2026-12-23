"""Emulator test of BM-2z: bytes back to back to a Bluetooth module with our firmware (firmware built with
BLE_BAUD_PROBE = 1; ble/blewrite.s bb_probe, ble/usart.s ble_tx_pump and ble_tx_drain_lock, sys/clock.s, brd/stop.s;
design.md "BM-2z revised" and its critique).

    python -I emulator/scripts/test_ble_ours.py IMAGE_PROBE

The module is the CC2540 debug-interface model of test_module_write.py (OSCILLATOR_STABLE set), wired at power-on, with a flash made here: every byte
0xFF, the two UART set-up records at 0x1FF07 and 0x1FF31 as BAUD_E 11 / BAUD_M 216 (115200), and page 62 with the
settings record of our firmware (mark 5A A5 C3 3C at 0x1F020) or without it.
  O1 a good settings record at 115200 (BM-1e): ble_module_ours 1, ble_baud_fast 1, bb_result 11; status frames with their bytes back to back
     (consecutive frame ends one 11-bit character apart at 115200, 95.5 us, less than 150 us)
  O2 no mark (FF): ble_module_ours 0, ble_baud_fast 1, bb_result 1; the E1g gap (frame ends at least 190 us apart)
  O3 the mark alone (no good record) and its read gets no answer (the model keeps DD high after MOV DPTR,#0xF020):
     ble_module_ours 0 (not known as ours at the reset), and the baud,
     result and records as the six bytes gave them (115200, 1)
  O4 page Ld with ble_module_ours 1 (set here): READ stages a file part, CHUNK 0 brings its 243-byte answer back to
     back; a second READ fed while that answer is sent makes the meter switch SYSCLK for the card (bft_card_begin): the
     drain (ble_tx_drain_lock) ran while bytes were going out (bytes left with ble_tx_pause set), every data frame starts with RCC_CFGR SW and SWS both
     MSI, no byte was sent with CTSE forced off (ble_cts_forced unchanged), ble_tx_pause is 0 again after the session,
     the CHUNK answer arrives
  O5 no unmodelled access, no safety violation, no model fault, no CHIP_ERASE or other forbidden command
RUN LIMIT: 1 run of this script.
"""
import os
import sys

sys.dont_write_bytecode = True
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, '..', 'tools'))
import test_backlight_timer as T  # noqa: E402
import test_bft_files as F  # noqa: E402
import test_bt_upload as U  # noqa: E402
import btft  # noqa: E402
from test_flow import ram16  # noqa: E402
from test_module_write import Module  # noqa: E402
from test_module_settings import record  # noqa: E402

MARK = bytes([0x5A, 0xA5, 0xC3, 0x3C])
SETUP = bytes([0x42, 0x0B, 0xD8])                    # U1UCR, BAUD_E 11, BAUD_M 216: 115200 (SWRU191F Table 17-1)
CHAR_FAST = 11 / 115200.0
CHAR_SLOW = 11 / 19200.0


def flash(mark):
    """mark True: a good settings record of our firmware at 115200 in slot 0 (BM-1e: the speed comes from it);
    'only': the mark at 0x1F020 with no good record; False: FF (another firmware)."""
    f = bytearray(b'\xFF' * 0x20000)
    f[0x1FF07:0x1FF0A] = SETUP
    f[0x1FF31:0x1FF34] = SETUP
    if mark is True:
        f[0x1F000:0x1F024] = record(1, 1)
    elif mark == 'only':
        f[0x1F000:0x1F004] = bytes([0x18, 0x01, 0x00, 0x00])
        f[0x1F020:0x1F024] = MARK
    return bytes(f)


class NoMark(Module):
    """The model, silent after the command that points at the mark: DD stays high (not ready) from then on."""

    def execute(self):
        super().execute()
        if self.cmd[1:] == [0x90, 0xF0, 0x20]:
            self.notready = 1 << 30


def byte(e, image, name):
    return ram16(e, image, name) & 0xFF


def powered(image, model):
    """Power-on with the model wired: bb_probe runs at the start of sys_main; then Bluetooth on."""
    card, _ = F.build_card()
    T.Emulator.sdcard_path, T.Emulator.sdcard_mb = card, 64
    e = T.make(image)
    times = []
    e.usart2.on_tx.append(lambda b: times.append(float(e.m.elapsed_s())))
    cc = model(e, flash(powered.mark), image)
    e.command({'dial': 2})
    e.advance(3.0)
    T.ble_on(e)
    e.advance(1.5)
    return e, cc, times


def spacing(times):
    d = [b - a for a, b in zip(times, times[1:])]
    return min(d) if d else None, max(x for x in d if x < 0.002) if d else None


def model_ok(name, e, cc):
    T.check(name + ': no model fault, no forbidden command', not cc.bad, repr(cc.bad[:3]))
    s = e.snapshot()
    T.check(name + ': no unmodelled access, no safety violation', s['unmodelled'] == 0 and not s['safety'],
            'unmodelled %r safety %r' % (s['unmodelled'], s['safety']))


def run_tests(image):
    print('O1 our firmware (mark at 0x1F020)')
    powered.mark = True
    e, cc, times = powered(image, Module)
    T.check('O1: ble_module_ours 1, ble_baud_fast 1, bb_result 11 (BM-1e: the 115200 of its settings record)',
            (byte(e, image, 'ble_module_ours'), byte(e, image, 'ble_baud_fast'), byte(e, image, 'bb_result')) == (1, 1, 11),
            '%d %d %d' % (byte(e, image, 'ble_module_ours'), byte(e, image, 'ble_baud_fast'), byte(e, image, 'bb_result')))
    least, most = spacing(times[-200:])
    T.check('O1: bytes back to back (frame ends one character apart)', least is not None and most < 150e-6
            and least >= CHAR_FAST - 3e-6, 'least %s most %s' % (least, most))
    model_ok('O1', e, cc)

    print('O2 another firmware (FF at 0x1F020)')
    powered.mark = False
    e, cc, times = powered(image, Module)
    T.check('O2: ble_module_ours 0, ble_baud_fast 1, bb_result 1',
            (byte(e, image, 'ble_module_ours'), byte(e, image, 'ble_baud_fast'), byte(e, image, 'bb_result')) == (0, 1, 1))
    least, most = spacing(times[-200:])
    T.check('O2: the gap after each byte (frame ends at least 190 us apart)', least is not None and least >= 190e-6,
            'least %s' % least)
    model_ok('O2', e, cc)

    print('O3 the mark read gets no answer')
    powered.mark = 'only'
    e, cc, times = powered(image, NoMark)
    T.check('O3: ble_module_ours 0, ble_baud_fast 1, bb_result 1',
            (byte(e, image, 'ble_module_ours'), byte(e, image, 'ble_baud_fast'), byte(e, image, 'bb_result')) == (0, 1, 1),
            '%d %d %d' % (byte(e, image, 'ble_module_ours'), byte(e, image, 'ble_baud_fast'), byte(e, image, 'bb_result')))
    s = e.snapshot()
    T.check('O3: no unmodelled access, no safety violation', s['unmodelled'] == 0 and not s['safety'])

    print('O4 page Ld, a card session while an answer goes back to back')
    card, _ = F.build_card()
    e, link = U.open_page(image, card)
    mp = os.path.join(os.path.dirname(os.path.abspath(image)), '121gw.map')
    e.m.uc.mem_write(T.symbol(mp, 'ble_module_ours'), b'\x01')
    times, starts = [], []
    e.usart2.on_tx.append(lambda b: times.append(float(e.m.elapsed_s())))
    orig_start = e.usart2._tx_start

    def tx_start(kind, word, cycles, sbk_clear=None, _o=orig_start):
        if kind == 'data':
            starts.append(e.rcc._cfgr() & 0xF)
        return _o(kind, word, cycles, sbk_clear)
    e.usart2._tx_start = tx_start
    pause_at = T.symbol(mp, 'ble_tx_pause')
    paused = []                                 # bytes that left while ble_tx_pause was set: a drain ran meanwhile
    e.usart2.on_tx.append(lambda b: paused.append(T.rd(e, pause_at)))
    forced0 = ram16(e, image, 'ble_cts_forced')
    link.answers()
    e.usart2.rx_feed(btft.read_packet(7, 'BIG.BIN', 0, 512))
    got = []
    for _ in range(20):
        e.advance(0.05)
        got += link.answers()
        if got:
            break
    T.check('O4: READ answered', len(got) == 1, repr(got[:2]))
    n0 = len(times)
    e.usart2.rx_feed(btft.chunk_packet(8, 0))
    for _ in range(500):
        e.advance(0.001)
        if len(times) >= n0 + 40:
            break
    stream = times[n0:]
    e.usart2.rx_feed(btft.read_packet(9, 'BIG.BIN', 0, 512))
    for _ in range(30):
        e.advance(0.1)
        got += link.answers()
    least, most = spacing(stream)
    T.check('O4: the CHUNK answer went back to back', len(stream) >= 40 and most < CHAR_SLOW + 50e-6,
            '%d bytes, least %s most %s' % (len(stream), least, most))
    T.check('O4: a drain ran while bytes were going out (bytes left with ble_tx_pause set)', any(paused),
            '%d of %d' % (sum(1 for x in paused if x), len(paused)))
    T.check('O4: every data frame started with SW and SWS both MSI', starts and all(x == 0 for x in starts),
            'SW|SWS values %r' % sorted(set(starts)))
    T.check('O4: no byte sent with CTSE forced off', ram16(e, image, 'ble_cts_forced') == forced0,
            '%d -> %d' % (forced0, ram16(e, image, 'ble_cts_forced')))
    T.check('O4: ble_tx_pause 0 after the session', byte(e, image, 'ble_tx_pause') == 0)
    T.check('O4: the CHUNK answer arrived (seq 8, status 0)', any(x[0] == 8 and x[1] == 0 for x in got), repr(got[:3]))
    s = e.snapshot()
    T.check('O5: no unmodelled access, no safety violation', s['unmodelled'] == 0 and not s['safety'],
            'unmodelled %r safety %r' % (s['unmodelled'], s['safety']))


def main(argv):
    if not argv:
        sys.exit(__doc__)
    run_tests(argv[0])
    print('RESULT', ('FAIL: ' + ', '.join(T.fails)) if T.fails else 'ALL PASS', flush=True)
    return 1 if T.fails else 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))

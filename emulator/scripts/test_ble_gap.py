"""Emulator test of the idle gap after each byte to the BLE112 (firmware ble/usart.s, E1g; design "E1g revised 2").

    python -I emulator/scripts/test_ble_gap.py [image [image_without_gap]]
        image              default firmware/build/EEVBlog.bin
        image_without_gap  an earlier build that sends the bytes back to back (F-1.45); optional: G0 runs only with it

The USART model calls on_tx at the end of each character (emu/periph/usart.py _tx_end), so the times recorded by
test_careful.boot are frame ends.  With the gap, consecutive frame ends are at least one character (11 bits at
19200 baud = 572.9 us) plus the gap (598 TIM10 counts at 1048576 Hz = 570.3 us) apart: GAP_MIN = 1140 us leaves
3.2 us for the interrupt latencies.  Back to back they are 572.9 us apart.
  G0 the check can fail: the image without the gap, same boot, gives frame ends closer than GAP_MIN; its status
     frame, block and reading counts (same scenario) are the reference of G1 / G2
  G1 status frames (link 2 off) from the first frame after the set-up: as many as without the gap, every two
     consecutive bytes GAP_MIN apart
  G2 link 2 (key code 0xA8) for 6 s: as many blocks and readings as without the gap, none needed a repair, every
     two consecutive bytes GAP_MIN apart
  G3 a key code under link 2 (0x90): its echo and the version frame arrive in TEXT blocks
  G4 a TIM2 tick inside a gap happened (sys_tim2_isr entered between a frame end and the next byte's start) and the
     spacing held
  G5 the race of the critique (M1): main's kick interrupted after its checks, before the masked section, by a TIM2
     interrupt (pended at ble_txeie_on_unless_gap's entry in thread mode, taken before its first instruction): the
     spacing holds over 30 such interruptions
  G6 Bluetooth off (long PEAK, usart2_deinit_pf15_low): TIM10 stopped, its clock off, no TIM10 interrupt pending
     (model state, not the gated bus); on again: status frames with the gap
RUN LIMIT: 2 runs of this script (one with both images).
"""
import os
import sys

sys.dont_write_bytecode = True                       # keep the tree free of __pycache__
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, '..', 'tools'))
import test_backlight_timer as T  # noqa: E402
import test_careful as C  # noqa: E402
import test_link2 as L  # noqa: E402
from unicorn import UC_HOOK_CODE  # noqa: E402

GAP_MIN = 1140e-6
CHAR = 11 / 19200.0
TIM2_EXC = 16 + 28
TIM10_EXC = 16 + 26


def min_gap(times):
    """Smallest distance between consecutive frame ends, and its index."""
    best, at = None, None
    for i in range(1, len(times)):
        d = times[i] - times[i - 1]
        if best is None or d < best:
            best, at = d, i
    return best, at


def us(x):
    return '-' if x is None else '%.1f us' % (x * 1e6)


def map_of(image):
    return os.path.join(os.path.dirname(os.path.abspath(image)), '121gw.map')


REF = {}


def run_g0(old):
    print('G0 the spacing check against an image without the gap; its frame and block counts are the reference')
    e = C.boot(old)
    e.advance(2.0)
    g, _ = min_gap(e.ble_rx_times)
    T.check('G0: back-to-back bytes fail the check', g is not None and g < GAP_MIN,
            'smallest distance %s (%d bytes)' % (us(g), len(e.ble_rx_times)))
    REF['frames'] = len(C.frames_with_times(e, 0))
    n0 = len(e.ble_rx)
    e.usart2.rx_feed(C.key_frame(0xA8))
    L.stimulus(e, 6.0)
    raw = bytes(e.ble_rx[n0:])
    dec = L.Decoder()
    dec.feed(raw[raw.find(C.key_frame(0xA8)) + 5:])
    REF['blocks'], REF['readings'] = len(dec.blocks), len(dec.readings)
    print('  reference: %d status frames in the first 2 s, %d blocks and %d readings in 6 s of link 2' % (
        REF['frames'], REF['blocks'], REF['readings']))


def run_tests(image):
    mp = map_of(image)
    print('G1 status frames')
    e = C.boot(image)
    ticks = []
    e.m.uc.hook_add(UC_HOOK_CODE, lambda uc, a, s, u: ticks.append(float(e.m.elapsed_s())), None,
                    T.symbol(mp, 'sys_tim2_isr') & ~1, T.symbol(mp, 'sys_tim2_isr') & ~1)
    e.advance(2.0)
    n1 = len(e.ble_rx_times)
    g, at = min_gap(e.ble_rx_times)
    nf = len(C.frames_with_times(e, 0))
    T.check('G1: as many status frames as without the gap', nf >= 1 and nf == REF.get('frames', nf),
            '%d frames, reference %s' % (nf, REF.get('frames', '-')))
    T.check('G1: consecutive bytes at least %s apart, from the first frame' % us(GAP_MIN), g is not None and g >= GAP_MIN,
            'smallest %s at byte %s of %d' % (us(g), at, n1))

    print('G2 link 2')
    n0 = len(e.ble_rx)
    e.usart2.rx_feed(C.key_frame(0xA8))
    L.stimulus(e, 6.0)
    raw = bytes(e.ble_rx[n0:])
    i = raw.find(C.key_frame(0xA8))
    T.check('G2: 0xA8 echoed', i >= 0)
    dec = L.Decoder()
    dec.feed(raw[i + 5:])
    T.check('G2: as many blocks and readings as without the gap', len(dec.readings) >= 1
            and (len(dec.blocks), len(dec.readings)) == (REF.get('blocks', len(dec.blocks)), REF.get('readings', len(dec.readings))),
            '%d blocks, %d readings; reference %s / %s' % (len(dec.blocks), len(dec.readings), REF.get('blocks', '-'),
                                                           REF.get('readings', '-')))
    T.check('G2: no block needed a repair', dec.corrected == 0, '%d repaired' % dec.corrected)
    g, at = min_gap(e.ble_rx_times[n0:])
    T.check('G2: consecutive bytes at least %s apart' % us(GAP_MIN), g is not None and g >= GAP_MIN,
            'smallest %s' % us(g))

    print('G3 a key code under link 2')
    n3 = len(e.ble_rx)
    e.usart2.rx_feed(C.key_frame(0x90))
    e.advance(2.0)
    d3 = L.Decoder()
    d3.state = dec.state
    d3.feed(bytes(e.ble_rx[n3:]))
    T.check('G3: the echo and the version frame in TEXT blocks',
            C.key_frame(0x90) in bytes(d3.text) and b'\xF6' in bytes(d3.text), bytes(d3.text).hex())

    print('G4 TIM2 ticks inside gaps')
    times = e.ble_rx_times
    inside = 0
    k = 0
    for t in ticks:
        while k + 1 < len(times) and times[k + 1] <= t:
            k += 1
        if k + 1 < len(times) and times[k] < t < times[k + 1] - CHAR:
            inside += 1
    g, _ = min_gap(times)
    T.check('G4: TIM2 ticks fell inside gaps and the spacing held', inside >= 1 and g >= GAP_MIN,
            '%d ticks inside a gap of %d; smallest %s' % (inside, len(ticks), us(g)))

    print('G5 the kick interrupted before its masked section')
    entry = T.symbol(mp, 'ble_txeie_on_unless_gap') & ~1
    st = {'fired': 0, 'resume': False}

    def race(uc, address, size, user):
        if e.m.active:
            return                                   # the TIM2 handler's own kick: not the race
        if st['resume']:
            st['resume'] = False                     # the same instruction again after the interrupt
            return
        if st['fired'] < 30:
            st['fired'] += 1
            st['resume'] = True
            e.m.set_pending(TIM2_EXC)
            uc.emu_stop()
    e.m.uc.hook_add(UC_HOOK_CODE, race, None, entry, entry)
    n5 = len(e.ble_rx_times)
    for _ in range(20):
        e.usart2.rx_feed(C.key_frame(0x90))          # answers queued from main: main kicks
        e.advance(0.5)
    g, _ = min_gap(e.ble_rx_times[n5:])
    T.check('G5: 30 kicks interrupted', st['fired'] == 30, '%d' % st['fired'])
    T.check('G5: consecutive bytes at least %s apart' % us(GAP_MIN), g is not None and g >= GAP_MIN, 'smallest %s' % us(g))

    print('G6 Bluetooth off and on')
    T.long_press(e, 'PEAK')
    e.advance(1.0)
    T.check('G6: Bluetooth off: TIM10 stopped', not (e.tim10.cr1 & 1), 'CR1 0x%04X' % e.tim10.cr1)
    T.check('G6: TIM10 clock off', not (e.rcc.apb2enr & 0x8), 'APB2ENR 0x%08X' % e.rcc.apb2enr)
    T.check('G6: no TIM10 interrupt pending', TIM10_EXC not in e.m.pending)
    T.long_press(e, 'PEAK')
    n6 = len(e.ble_rx_times)
    e.advance(2.0)
    g, _ = min_gap(e.ble_rx_times[n6:])
    T.check('G6: on again: status frames with the gap', len(e.ble_rx_times) - n6 >= 19 and g is not None
            and g >= GAP_MIN, '%d bytes, smallest %s' % (len(e.ble_rx_times) - n6, us(g)))

    s = e.snapshot()
    T.check('no unmodelled access, no safety violation', s['unmodelled'] == 0 and not s['safety'],
            'unmodelled %r safety %r' % (s['unmodelled'], s['safety']))


def main(argv):
    image = argv[0] if argv else os.path.join(T.ROOT, 'firmware', 'build', 'EEVBlog.bin')
    if len(argv) > 1:
        run_g0(argv[1])
    run_tests(image)
    print('RESULT', ('FAIL: ' + ', '.join(T.fails)) if T.fails else 'ALL PASS', flush=True)
    return 1 if T.fails else 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))

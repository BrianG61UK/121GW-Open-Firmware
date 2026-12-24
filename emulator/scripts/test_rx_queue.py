"""Emulator test of the queue of received command frames (RQ-1, F-1.52; firmware ble/usart.s rxq_*, ble/commands.s
fn_0800C332, sys/main.s step 11; design.md "RQ-1 revised").  v2.05 kept one received frame in ble_rx_buf: a second
frame that arrived before the main loop's step 11 overwrote the first (lost) or, started but not complete, overwrote
its head (torn); two key frames taken less than 10 ms apart lost the first key code.

    python -I emulator/scripts/test_rx_queue.py [image]        default firmware/build/EEVBlog.bin

  Q1 two F4 key frames back to back on the line: both echoed whole, in order, and both key codes run (fn_08014AE6)
  Q2 an F4 key frame and an F8 set-clock frame back to back: both echoed whole, in order; ble_clock_set 0 -> 1
  Q3 step 11 held, eight F4 key frames fed: seven wait in the queue, the eighth is dropped; released: the seven
     echoed whole, in order, their key codes run, the eighth never
  Q4 step 11 held, one whole F4 frame and the first 3 bytes of a second fed; released (step 11 takes the first while
     the second is incomplete), then the rest: both echoed whole, in order
  Q5 step 11 held, three frames waiting; Bluetooth off and on (ble_link_reset): rxq_head = rxq_tail = 0, none of the
     three echoed or run after the release
Hold: step 11 runs only while key_remote_ev (0x20008069) is 0 (RQ-1 D3'); a read hook on that byte makes it 1 (and
key_remote_code 0x2000806D 0, a code without a key) while the test holds, so frames pile up in the queue as they would
behind a long main-loop pass.  fn_08014AE6 calls with code 0 (the hold's) are not counted as key codes.
RUN LIMIT: 1 run of this script.
"""
import os
import sys

sys.dont_write_bytecode = True
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import test_backlight_timer as T  # noqa: E402
import test_careful as C  # noqa: E402
from unicorn import UC_HOOK_CODE, UC_HOOK_MEM_READ  # noqa: E402
from unicorn.arm_const import UC_ARM_REG_R0  # noqa: E402

BLE_CLOCK_SET = 0x20008033            # ble/commands.s ble_clock_set (v_20008033)
KEY_REMOTE_EV = 0x20008069            # inc/key.inc key_remote_ev
KEY_REMOTE_CODE = 0x2000806D          # key_remote_code


def clock_frame(y, mo, d, h, mi, s):
    v = [y, mo, d, h, mi, s]
    x = 0
    for b in v:
        x ^= b
    return b'\xF8' + b''.join(b'%02X' % b for b in v + [x])


def echoes_in_order(e, n0, frames):
    """Index of each frame's bytes in what the meter sent since n0, each searched after the one before; -1 if absent."""
    data, pos, out = bytes(e.ble_rx[n0:]), 0, []
    for f in frames:
        i = data.find(f, pos)
        out.append(i)
        if i >= 0:
            pos = i + len(f)
    return out


def run_tests(image):
    mp = os.path.join(os.path.dirname(os.path.abspath(image)), '121gw.map')
    e = C.boot(image)
    keys = []
    at = T.symbol(mp, 'fn_08014AE6') & ~1

    def key_hook(uc, a, s, u):
        c = uc.reg_read(UC_ARM_REG_R0) & 0xFF
        if c:
            keys.append(c)
    e.m.uc.hook_add(UC_HOOK_CODE, key_hook, None, at, at)
    hold = [False]

    def hold_hook(uc, access, address, size, value, u):
        if hold[0]:
            uc.mem_write(KEY_REMOTE_EV, b'\x01')
            uc.mem_write(KEY_REMOTE_CODE, b'\x00')
    e.m.uc.hook_add(UC_HOOK_MEM_READ, hold_hook, None, KEY_REMOTE_EV, KEY_REMOTE_EV)
    head, tail = T.symbol(mp, 'rxq_head'), T.symbol(mp, 'rxq_tail')

    print('Q1 two key frames back to back')
    n0, k0 = len(e.ble_rx), len(keys)
    f = [C.key_frame(0x21), C.key_frame(0x22)]
    e.usart2.rx_feed(f[0] + f[1])
    e.advance(1.0)
    pos = echoes_in_order(e, n0, f)
    T.check('Q1: both echoed whole, in order', -1 not in pos, 'positions %r' % pos)
    T.check('Q1: both key codes run, in order', keys[k0:] == [0x21, 0x22], 'codes %r' % keys[k0:])

    print('Q2 key frame and set-clock frame back to back')
    T.check('Q2: ble_clock_set 0 before', T.rd(e, BLE_CLOCK_SET) == 0, str(T.rd(e, BLE_CLOCK_SET)))
    n0 = len(e.ble_rx)
    f = [C.key_frame(0x23), clock_frame(26, 12, 23, 17, 45, 30)]
    e.usart2.rx_feed(f[0] + f[1])
    e.advance(1.0)
    pos = echoes_in_order(e, n0, f)
    T.check('Q2: both echoed whole, in order', -1 not in pos, 'positions %r' % pos)
    T.check('Q2: the clock frame applied (ble_clock_set 1)', T.rd(e, BLE_CLOCK_SET) == 1, str(T.rd(e, BLE_CLOCK_SET)))

    print('Q3 step 11 held, eight key frames: seven wait, the eighth is dropped')
    n0, k0 = len(e.ble_rx), len(keys)
    codes = list(range(0x30, 0x38))
    f = [C.key_frame(c) for c in codes]
    hold[0] = True
    e.usart2.rx_feed(b''.join(f))
    e.advance(0.2)
    waiting = (T.rd(e, tail) - T.rd(e, head)) & 7
    T.check('Q3: seven frames wait in the queue while held', waiting == 7, '%d waiting' % waiting)
    hold[0] = False
    e.advance(1.5)
    pos = echoes_in_order(e, n0, f[:7])
    T.check('Q3: the seven echoed whole, in order', -1 not in pos, 'positions %r' % pos)
    T.check('Q3: the eighth (dropped) never echoed', bytes(e.ble_rx[n0:]).find(f[7]) < 0)
    T.check('Q3: the seven key codes run, in order, the eighth not', keys[k0:] == codes[:7], 'codes %r' % keys[k0:])

    print('Q4 step 11 held: a whole frame and part of a second; released; the rest')
    n0, k0 = len(e.ble_rx), len(keys)
    f = [C.key_frame(0x41), C.key_frame(0x42)]
    hold[0] = True
    e.usart2.rx_feed(f[0] + f[1][:3])
    e.advance(0.05)
    hold[0] = False
    e.advance(0.05)
    T.check('Q4: the first frame taken while the second is incomplete', T.rd(e, head) == T.rd(e, tail),
            'head %d tail %d' % (T.rd(e, head), T.rd(e, tail)))
    e.usart2.rx_feed(f[1][3:])
    e.advance(1.0)
    pos = echoes_in_order(e, n0, f)
    T.check('Q4: both echoed whole, in order', -1 not in pos, 'positions %r' % pos)
    T.check('Q4: both key codes run, in order', keys[k0:] == [0x41, 0x42], 'codes %r' % keys[k0:])

    print('Q5 three frames waiting, Bluetooth off and on empties the queue')
    f = [C.key_frame(c) for c in (0x51, 0x52, 0x53)]
    hold[0] = True
    e.usart2.rx_feed(b''.join(f))
    e.advance(0.2)
    waiting = (T.rd(e, tail) - T.rd(e, head)) & 7
    T.check('Q5: three frames wait before Bluetooth off', waiting == 3, '%d waiting' % waiting)
    n0, k0 = len(e.ble_rx), len(keys)
    T.ble_off(e)
    e.advance(1.0)
    T.ble_on(e)
    e.advance(0.5)
    hold[0] = False
    e.advance(1.0)
    T.check('Q5: rxq_head = rxq_tail = 0 after Bluetooth off and on', T.rd(e, head) == 0 and T.rd(e, tail) == 0,
            'head %d tail %d' % (T.rd(e, head), T.rd(e, tail)))
    T.check('Q5: none of the three echoed or run after it', all(bytes(e.ble_rx[n0:]).find(x) < 0 for x in f) and
            not [c for c in keys[k0:] if c in (0x51, 0x52, 0x53)], 'codes %r' % keys[k0:])
    s = e.snapshot()
    T.check('no unmodelled access, no safety violation', s['unmodelled'] == 0 and not s['safety'],
            'unmodelled %r safety %r' % (s['unmodelled'], s['safety']))


def main(argv):
    image = argv[0] if argv else os.path.join(T.ROOT, 'firmware', 'build', 'EEVBlog.bin')
    run_tests(image)
    print('RESULT', ('FAIL: ' + ', '.join(T.fails)) if T.fails else 'ALL PASS', flush=True)
    return 1 if T.fails else 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))

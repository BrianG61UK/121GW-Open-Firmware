"""Emulator test of the BLE112 bodge support: USART2 hardware flow control (BW-2, firmware ble/usart.s, sys/clock.s,
sys/isr_tim2.s) and the read-out of the module's flash over its debug interface (BW-3, ble/bledump.s, brd/ccdbg.s);
design.md "BW revised 2".

    python -I emulator/scripts/test_flow.py [image]        default firmware/build/EEVBlog.bin

The USART model (emu/periph/usart.py) holds a data frame while CTSE = 1 and its CTS input (set_cts) is 1; the default
CTS level 0 is the unmodified meter (PD3 open, pull-down).  A CC2540 debug-interface model (class CC below, built from
TI SWRU191D chapter 3) watches PE14 (RESET), PF12 (DC) and PA0 (DD) through the GPIO observers and drives DD through
set_input; it logs every command byte, and the cycles during which the meter and the model drive DD together.
  F1 unmodified meter: CR3 CTSE and RTSE set, PD3 AF7 with pull-down, PD4 AF7, RTS output asserted, status frames sent
  F2 CTS held high 0.4 s: no frame byte completes after the first held one, CTS toggles counted (STATUS 117 variable);
     after the release every byte since the hold belongs to complete status frames
  F3 CTS held high 2.5 s: the stall guard clears CTSE once (ble_cts_off 1) and the frames go out with CTS still high
  F4 Bluetooth off (long PEAK): PD3, PD4, PD5 analog; on again: CTSE set again, frames sent
  F5 unmodified meter, key code 0xB3: result 5 (no answer), the link up again with frames, PA0 / PF12 / PE14 analog
  F6 CC2540 model, chip ID 0x8D, not locked, 128 KB (the BLE112), DD not ready twice per command: result 1, 0:BLE112.BIN equal to the
     model's flash, command bytes only 0x68, 0x34, 0x55, 0x57 with GET_CHIP_ID first, the meter and the model never
     drive DD together longer than 16 core cycles, the link up again
  F7 locked chip: result 3, commands 0x68, 0x34 only; F8 other chip ID: result 2, command 0x68 only
  F10 CTS high 450 ms / low 50 ms for 10 s: the stall guard leaves flow control on, only complete frames
  F15 CTS high 365 ms / low 5 ms for 11 s with ble_cts_seen saturated at 0xFFFF and a received byte after each change
      (the handler clears SR.CTS before the tick): the guard still sees the toggles (ble_cts_edges, F-1.50)
  F11 32 KB chip (bank area reads 0x00, ug.txt 2.2.2): the file equals the flash
  BW-9 role map (ble/bledump.s bd_maps; the model and the safety monitor wired to the map): F5 also the levels
  (STATUS 123 0x88CC) and map 0; F14 key 0xB6 = map 0; F12 model wired as map 1: key 0xB3 result 5 with no command
  reaching the model, key 0xB7 result 1; F13 model wired as map 3 (DD on PE14, which earlier runs left open drain as
  RESET): key 0xB9 result 1; each with the file equal, no model fault, overlap at most 16 cycles.  R60 is not
  modelled: a released PE14 reads 0 here.
  F9 card session with a byte held by CTS (page Ld, STATUS then READ with CTS high): every byte left the line while
     SYSCLK was MSI and every byte started with RCC_CFGR SW and SWS both MSI, at least one held byte sent with CTSE off (ble_cts_forced); after the release both answers arrive
  no unmodelled access, no safety violation
RUN LIMIT: 1 run of this script.
"""
import os
import sys

sys.dont_write_bytecode = True
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, '..', 'tools'))
sys.path.insert(0, os.path.dirname(HERE))
import test_backlight_timer as T  # noqa: E402
import test_careful as C  # noqa: E402
import test_bt_upload as U  # noqa: E402
import test_bft_files as F  # noqa: E402
import btft  # noqa: E402

CR3_RTSE, CR3_CTSE = 1 << 8, 1 << 9
BODGE = (('E', 14), ('F', 12), ('A', 0))        # PE14 (pin 67, CN2-1), PF12 (50, CN2-4), PA0 (34, CN2-5): pins 0, 1, 2
MAPS = ((0, 1, 2), (0, 2, 1), (1, 0, 2), (1, 2, 0), (2, 0, 1), (2, 1, 0))   # (RESET, DC, DD) pins (ble/bledump.s bd_maps)


def mp(image):
    return os.path.join(os.path.dirname(os.path.abspath(image)), '121gw.map')


def ram16(e, image, name):
    return T.rd(e, T.symbol(mp(image), name), 2)


def mode(g, pin):
    return (g.moder >> (2 * pin)) & 3


class CC:
    """CC2540 debug interface (SWRU191D 3.1 - 3.3): entry by two DC falling edges while RESET_N is low; bytes MSB
    first, DD set up at the rising edge and sampled at the falling edge; after the last input byte the chip drives DD
    from that falling edge, high = not ready (8 clocks per wait), then the output bytes."""

    def __init__(self, e, flash, chipid=0x8D, locked=False, notready=2):
        self.e, self.flash, self.chipid, self.locked, self.notready = e, flash, chipid, locked, notready
        self.size_code = {32768: 1, 65536: 2, 131072: 3, 262144: 4}[len(flash)]    # CHIPINFO0 FLASHSIZE
        self.gF = e.gpio['F']
        self.trace = []                             # (pin, level) of the first 40 observed edges, for a failure report
        self.reset_low, self.edges, self.debug = False, 0, False
        self.phase, self.bits, self.byte, self.cmd = 'in', 0, 0, []
        self.cmds, self.bad = [], []
        self.drive_from, self.overlap = None, 0
        self.long = []
        self.a, self.dptr, self.fmap = 0, 0, 0
        self.roles = {}
        for key in BODGE:
            e.gpio[key[0]].on_output(key[1], self.on_pin(key))
        self.wire(*BODGE)

    def wire(self, reset, dc, dd):
        """The chip's RESET_N, DC and DD nets on these bodge pins (BW-9 role map); the safety monitor follows."""
        if self.roles:
            self.drive(None)
        self.roles = {reset: self.on_reset, dc: self.on_dc, dd: self.on_host_dd}
        self.dd = dd
        self.e.safety.cc_dd, self.e.safety.cc_dc = dd, dc
        self.reset_low, self.edges, self.debug = False, 0, False
        self.phase, self.bits, self.cmd = 'in', 0, []

    def on_pin(self, key):
        def cb(pin, level, cycles):
            self.roles[key](pin, level, cycles)
        return cb

    def host_dd(self):
        return self.e.gpio[self.dd[0]].output_level(self.dd[1])

    def powered(self):
        return self.gF.output_level(15) == 1

    def drive(self, level):
        self.e.gpio[self.dd[0]].set_input(self.dd[1], level)

    def on_reset(self, pin, level, cycles):
        """PE14 open drain: 0 = RESET_N low, None = released, R60 (1k to the module supply) pulls it high."""
        if len(self.trace) < 40:
            self.trace.append(('RESET', level, self.powered()))
        if level == 0:
            self.reset_low, self.edges, self.debug = True, 0, False
            self.phase, self.bits, self.cmd = 'in', 0, []
            self.drive(None)
        elif self.reset_low:
            self.reset_low = False
            self.debug = self.edges >= 2 and self.powered()

    def on_host_dd(self, pin, level, cycles):
        if level is None and self.drive_from is not None:
            self.overlap = max(self.overlap, cycles - self.drive_from)
            if cycles - self.drive_from > 16 and len(self.long) < 5:
                self.long.append(('0x%02X' % self.cmds[-1], cycles - self.drive_from))
            self.drive_from = None

    def on_dc(self, pin, level, cycles):
        if len(self.trace) < 40:
            self.trace.append(('DC', level, self.debug))
        if self.reset_low:
            if level == 0:
                self.edges += 1
            return
        if not self.debug or level is None:
            return
        if level == 1:
            if self.phase == 'ready':
                self.phase, self.bits = 'out', 0
            if self.phase == 'out':
                b = self.out[self.bits // 8]
                self.drive((b >> (7 - self.bits % 8)) & 1)
            return
        # falling edge
        if self.phase == 'in':
            host = self.host_dd()
            if host is None:
                self.bad.append('DD not driven by the meter during an input byte')
                host = 1
            self.byte = (self.byte << 1 | host) & 0xFF
            self.bits += 1
            if self.bits == 8:
                self.bits = 0
                self.cmd.append(self.byte)
                if self.complete():
                    self.execute()
                    self.cmd = []
                    self.phase, self.wait = ('wait', self.notready) if self.notready else ('ready', 0)
                    self.drive(1 if self.wait else 0)
                    if self.host_dd() is not None:
                        self.drive_from = cycles
        elif self.phase == 'wait':
            self.bits += 1
            if self.bits == 8:
                self.bits = 0
                self.wait -= 1
                if self.wait <= 0:
                    self.phase = 'ready'
                self.drive(1 if self.wait > 0 else 0)
        elif self.phase in ('ready', 'out'):
            if self.phase == 'ready':
                self.bad.append('falling edge before the first output bit')
            self.bits += 1
            if self.bits == 8 * len(self.out):
                self.phase, self.bits = 'in', 0
                self.drive(None)

    def complete(self):
        c = self.cmd[0]
        if len(self.cmd) == 1:
            self.cmds.append(c)
            if (c & 0xF0) in (0x10, 0x80) or (c & 0xF8) == 0x18:
                self.bad.append('forbidden command 0x%02X' % c)
        if c in (0x68, 0x34):
            return True
        if (c & 0xF8) == 0x50 and 1 <= (c & 3) <= 3:
            return len(self.cmd) == 1 + (c & 3)
        self.bad.append('unknown command 0x%02X' % c)
        return True

    def execute(self):
        c = self.cmd[0]
        if c == 0x68:
            self.out = [self.chipid, 0x41]
        elif c == 0x34:
            self.out = [0x30 | (0x04 if self.locked else 0)]
        else:
            ins = self.cmd[1:]
            if ins[0] == 0x90:
                self.dptr = ins[1] << 8 | ins[2]
            elif ins == [0xE0]:
                self.a = (self.size_code << 4 | 0x04) if self.dptr == 0x6276 else 0     # CHIPINFO0, bit 2 always 1
            elif ins[0] == 0x75 and ins[1] == 0x9F:
                self.fmap = ins[2]
            elif ins == [0xE4]:
                self.a = 0
            elif ins == [0x93]:
                addr = (self.a + self.dptr) & 0xFFFF
                if addr >= 0x8000:                  # bank area: FMAP bank; none on 32 KB chips (ug.txt 2.2.2: reads 0x00)
                    banks = len(self.flash) // 0x8000
                    addr = self.fmap * 0x8000 + addr - 0x8000 if banks > 1 and self.fmap < banks else None
                self.a = self.flash[addr] if addr is not None else 0
            elif ins == [0xA3]:
                self.dptr = (self.dptr + 1) & 0xFFFF
            else:
                self.bad.append('instruction %s' % bytes(ins).hex())
            self.out = [self.a]
        if self.locked and c not in (0x68, 0x34):
            self.bad.append('command 0x%02X sent to a locked chip' % c)
        self.bits = 0


def held_frames_ok(e, n0):
    """Every byte from the first status frame start at or after n0 belongs to complete frames (a tail < 19 bytes)."""
    data = bytes(e.ble_rx[n0:])
    i = next((k for k, b in enumerate(data) if b in (0xF2, 0xF3)), None)
    if i is None:
        return False, 'no frame'
    good = len(C.frames_with_times(e, n0 + i))
    rest = len(data) - i - good * C.FRAME
    return good >= 2 and 0 <= rest < C.FRAME, '%d frames, %d bytes left over' % (good, rest)


def cts(e, level):
    """The module's RTS output on the CTS wire: PD3 pad and the USART2 CTS input (None = wire open, pull-down)."""
    e.gpio['D'].set_input(3, level)
    e.usart2.set_cts(1 if level else 0)


def run_tests(image):
    card, _ = F.build_card()
    T.Emulator.sdcard_path, T.Emulator.sdcard_mb = card, 64
    e = C.boot(image)
    gA, gD, gE, gF = e.gpio['A'], e.gpio['D'], e.gpio['E'], e.gpio['F']

    print('F1 unmodified meter')
    e.advance(2.0)
    u = e.usart2
    T.check('F1: CR3 CTSE and RTSE set', u.cr3 & (CR3_CTSE | CR3_RTSE) == (CR3_CTSE | CR3_RTSE), 'CR3 0x%04X' % u.cr3)
    T.check('F1: PD3 AF7 pull-down, PD4 AF7', mode(gD, 3) == 2 and mode(gD, 4) == 2 and (gD.pupdr >> 6) & 3 == 2
            and (gD.afrl >> 12) & 0xF == 7 and (gD.afrl >> 16) & 0xF == 7,
            'MODER 0x%08X PUPDR 0x%08X AFRL 0x%08X' % (gD.moder, gD.pupdr, gD.afrl))
    T.check('F1: RTS asserted (receiver ready)', u.rts_level() == 0)
    T.check('F1: status frames sent', len(C.frames_with_times(e, 0)) >= 2)

    print('F2 CTS held high 0.4 s')
    seen0 = ram16(e, image, 'ble_cts_seen')
    n0 = len(e.ble_rx)
    cts(e, 1)
    e.advance(0.01)
    n1 = len(e.ble_rx)
    e.advance(0.4)
    n2 = len(e.ble_rx)
    T.check('F2: no byte completes while CTS is high (after the one on the line)', n2 - n1 <= 1, '%d -> %d' % (n1, n2))
    cts(e, None)
    e.advance(2.0)
    ok, why = held_frames_ok(e, n0)
    T.check('F2: after the release only complete frames', ok, why)
    T.check('F2: CTS toggles counted', ram16(e, image, 'ble_cts_seen') > seen0,
            '%d -> %d' % (seen0, ram16(e, image, 'ble_cts_seen')))

    print('F3 CTS stuck high')
    cts(e, 1)
    e.advance(2.5)
    off = ram16(e, image, 'ble_cts_off')
    n3 = len(e.ble_rx)
    e.advance(1.5)
    T.check('F3: the guard switched flow control off once', off == 1 and not u.cr3 & CR3_CTSE, 'off %d CR3 0x%04X' % (off, u.cr3))
    T.check('F3: frames go out with CTS high', len(C.frames_with_times(e, n3)) >= 2)
    cts(e, None)

    print('F4 Bluetooth off and on')
    T.long_press(e, 'PEAK')
    e.advance(1.0)
    T.check('F4: PD3, PD4, PD5 analog', mode(gD, 3) == 3 and mode(gD, 4) == 3 and mode(gD, 5) == 3,
            'MODER 0x%08X' % gD.moder)
    n4 = len(e.ble_rx)                      # frames are counted only from Bluetooth on again
    T.long_press(e, 'PEAK')
    e.advance(2.0)
    T.check('F4: on again: CTSE set, frames sent', u.cr3 & CR3_CTSE and len(C.frames_with_times(e, n4)) >= 1,
            'CR3 0x%04X' % u.cr3)

    print('F10 CTS pausing often (high 450 ms, low 50 ms, 10 s)')
    off0, seen0 = ram16(e, image, 'ble_cts_off'), ram16(e, image, 'ble_cts_seen')
    n10 = len(e.ble_rx)
    for _ in range(20):
        cts(e, 1)
        e.advance(0.45)
        cts(e, None)
        e.advance(0.05)
    e.advance(1.0)
    T.check('F10: the guard left flow control on', ram16(e, image, 'ble_cts_off') == off0 and u.cr3 & CR3_CTSE,
            'off %d -> %d, CR3 0x%04X, seen %d -> %d' % (off0, ram16(e, image, 'ble_cts_off'), u.cr3, seen0,
                                                         ram16(e, image, 'ble_cts_seen')))
    ok, why = held_frames_ok(e, n10)
    T.check('F10: only complete frames', ok, why)

    print('F15 the same pausing with the diagnostic CTS count already saturated at 0xFFFF (F-1.50, ble_cts_edges);')
    print('    a received byte 10 ms after each CTS change makes the USART2 handler clear SR.CTS before the 500 ms tick')
    e.m.uc.mem_write(T.symbol(mp(image), 'ble_cts_seen'), b'\xff\xff')
    off0 = ram16(e, image, 'ble_cts_off')
    n15 = len(e.ble_rx)
    for _ in range(30):                     # a 370 ms cycle (high 365 ms, low 5 ms): never in step with the 500 ms tick,
        cts(e, 1)                           # so most ticks find CTS high with a byte held, and every tick interval
        e.advance(0.001)                    # holds a CTS change that only the handler saw
        u.rx_feed(0x00)                     # not a frame start: the command parser drops it (RXNE runs the handler)
        e.advance(0.364)
        cts(e, None)
        e.advance(0.001)
        u.rx_feed(0x00)
        e.advance(0.004)
    e.advance(1.0)
    T.check('F15: the guard left flow control on although ble_cts_seen stays 0xFFFF',
            ram16(e, image, 'ble_cts_off') == off0 and u.cr3 & CR3_CTSE and ram16(e, image, 'ble_cts_seen') == 0xFFFF,
            'off %d -> %d, CR3 0x%04X, seen 0x%04X' % (off0, ram16(e, image, 'ble_cts_off'), u.cr3,
                                                       ram16(e, image, 'ble_cts_seen')))
    ok, why = held_frames_ok(e, n15)
    T.check('F15: only complete frames', ok, why)

    print('F5 read-out on an unmodified meter')
    n5 = len(e.ble_rx)
    u.rx_feed(C.key_frame(0xB3))
    e.advance(3.0)
    T.check('F5: result 5 (no answer)', (ram16(e, image, 'bd_result') & 0xFF) == 5, '%d' % (ram16(e, image, 'bd_result') & 0xFF))
    echo = bytes(e.ble_rx[n5:]).find(C.key_frame(0xB3))
    T.check('F5: echo sent, link up again with frames after it', echo >= 0
            and len(C.frames_with_times(e, n5 + echo + len(C.key_frame(0xB3)))) >= 1)
    T.check('F5: PA0, PF12, PE14 analog', mode(gA, 0) == 3 and mode(gF, 12) == 3 and mode(gE, 14) == 3)
    T.check('F5: levels 0x88CC, map 0 (nibbles: released PE14 0 / PF12 low 0 / PA0 pull-up 1; DD 1 at the first ready '
            'check; RESET low, DC / DD pulled down; all pulled down)',
            ram16(e, image, 'bd_lv') == 0x88CC and ram16(e, image, 'bd_map') == 0,
            'levels 0x%04X map %d' % (ram16(e, image, 'bd_lv'), ram16(e, image, 'bd_map')))

    print('F6 read-out with the CC2540 model')
    flash = bytes((k * 7 + (k >> 8) * 13 + (k >> 15) * 101) & 0xFF for k in range(131072))   # BLE112: 128 KB
    cc = CC(e, flash)
    n6 = len(e.ble_rx)
    u.rx_feed(C.key_frame(0xB3))
    for _ in range(120):
        e.advance(1.0)
        if (ram16(e, image, 'bd_result') & 0xFF) != 5 or len(cc.cmds) > 100000:
            if (ram16(e, image, 'bd_result') & 0xFF) == 1:
                break
    r = (ram16(e, image, 'bd_result') & 0xFF)
    T.check('F6: result 1', r == 1, 'result %d, %d commands, chip id 0x%04X, info 0x%02X'
            % (r, len(cc.cmds), ram16(e, image, 'bd_chipid'), ram16(e, image, 'bd_info')))
    T.check('F6: GET_CHIP_ID first, then only 0x34 / 0x55 / 0x57', cc.cmds[:1] == [0x68]
            and set(cc.cmds[1:]) <= {0x34, 0x55, 0x57}, repr(sorted(set(cc.cmds))))
    T.check('F6: no protocol fault in the model', not cc.bad, repr(cc.bad[:5]))
    if r != 1:
        print('  model trace', cc.trace)
    T.check('F6: DD driven by both for at most 16 cycles', cc.overlap <= 16, '%d cycles %r' % (cc.overlap, cc.long))
    e.advance(2.0)
    st = F.card_state(card)
    got = next((v for p, v in st.items() if p.upper().endswith('BLE112.BIN')), None)
    T.check('F6: 0:BLE112.BIN equal to the model flash', got == flash,
            'file %s' % (None if got is None else '%d bytes' % len(got)))
    T.check('F6: link up again with frames', len(C.frames_with_times(e, n6)) >= 1)

    print('F7 locked chip, F8 another chip')
    cc.locked, cc.cmds = True, []
    u.rx_feed(C.key_frame(0xB3))
    e.advance(3.0)
    T.check('F7: result 3, commands 0x68, 0x34 only', (ram16(e, image, 'bd_result') & 0xFF) == 3 and cc.cmds == [0x68, 0x34],
            '%d %r' % ((ram16(e, image, 'bd_result') & 0xFF), cc.cmds))
    cc.locked, cc.chipid, cc.cmds, cc.bad = False, 0x41, [], []
    u.rx_feed(C.key_frame(0xB3))
    e.advance(3.0)
    T.check('F8: result 2, command 0x68 only', (ram16(e, image, 'bd_result') & 0xFF) == 2 and cc.cmds == [0x68],
            '%d %r' % ((ram16(e, image, 'bd_result') & 0xFF), cc.cmds))

    print('F11 32 KB chip')
    flash32 = bytes((k * 11 + 5) & 0xFF for k in range(32768))
    cc.chipid, cc.flash, cc.size_code, cc.cmds, cc.bad = 0x8D, flash32, 1, [], []
    u.rx_feed(C.key_frame(0xB3))
    for _ in range(60):
        e.advance(1.0)
        if (ram16(e, image, 'bd_result') & 0xFF) == 1:
            break
    e.advance(2.0)
    st = F.card_state(card)
    got = next((v for p, v in st.items() if p.upper().endswith('BLE112.BIN')), None)
    T.check('F11: result 1, file equal to the 32 KB flash (bank 0 from the common area)',
            (ram16(e, image, 'bd_result') & 0xFF) == 1 and got == flash32 and not cc.bad,
            'result %d, file %s, faults %r' % ((ram16(e, image, 'bd_result') & 0xFF), None if got is None else len(got), cc.bad[:3]))

    def clear_result():
        """bd_result 0 before a key: the wait below then sees this run's result, not the last run's."""
        e.m.uc.mem_write(T.symbol(mp(image), 'bd_result'), b'\0\0')

    def readout(name, key, m):
        cc.cmds, cc.bad, cc.overlap, cc.long = [], [], 0, []
        clear_result()
        u.rx_feed(C.key_frame(key))
        for _ in range(60):
            e.advance(1.0)
            if (ram16(e, image, 'bd_result') & 0xFF) != 0:
                break
        e.advance(2.0)
        got = next((v for p, v in F.card_state(card).items() if p.upper().endswith('BLE112.BIN')), None)
        r = (ram16(e, image, 'bd_result') & 0xFF)
        T.check('%s: key 0x%02X result 1, map %d, file equal, no model fault, DD driven by both at most 16 cycles'
                % (name, key, m), r == 1 and ram16(e, image, 'bd_map') == m and got == cc.flash and not cc.bad
                and cc.overlap <= 16, 'result %d map %d file %s faults %r overlap %d trace %r'
                % (r, ram16(e, image, 'bd_map'), None if got is None else len(got), cc.bad[:3], cc.overlap,
                   cc.trace[:12]))

    print('F14 key 0xB6 (map 0) on the drawing wiring')
    readout('F14', 0xB6, 0)

    print('F12 module wired as map 1 (DC on PA0, DD on PF12)')
    cc.wire(*(BODGE[k] for k in MAPS[1]))
    cc.cmds = []
    clear_result()
    u.rx_feed(C.key_frame(0xB3))
    for _ in range(10):
        e.advance(1.0)
        if (ram16(e, image, 'bd_result') & 0xFF) != 0:
            break
    e.advance(1.0)
    T.check('F12: key 0xB3 (map 0) result 5, no command reached the model, map 0',
            (ram16(e, image, 'bd_result') & 0xFF) == 5 and cc.cmds == [] and ram16(e, image, 'bd_map') == 0,
            'result %d cmds %r map %d' % ((ram16(e, image, 'bd_result') & 0xFF), cc.cmds[:3], ram16(e, image, 'bd_map')))
    readout('F12', 0xB7, 1)

    print('F13 module wired as map 3 (RESET PF12, DC PA0, DD PE14) after runs with PE14 as RESET (open drain)')
    cc.wire(*(BODGE[k] for k in MAPS[3]))
    readout('F13', 0xB9, 3)
    cc.wire(*BODGE)

    s = e.snapshot()
    T.check('no unmodelled access, no safety violation', s['unmodelled'] == 0 and not s['safety'],
            'unmodelled %r safety %r' % (s['unmodelled'], s['safety']))

    print('F9 card session with a byte held by CTS')
    e2, link = U.open_page(image, card)
    sws = []
    e2.usart2.on_tx.append(lambda b: sws.append((e2.rcc._cfgr() >> 2) & 3))
    starts = []                                 # RCC_CFGR SW | SWS at the start of every data frame
    orig_start = e2.usart2._tx_start

    def tx_start(kind, word, cycles, sbk_clear=None, _o=orig_start):
        if kind == 'data':
            starts.append(e2.rcc._cfgr() & 0xF)
        return _o(kind, word, cycles, sbk_clear)
    e2.usart2._tx_start = tx_start
    forced0 = ram16(e2, image, 'ble_cts_forced')
    link.answers()
    cts(e2, 1)
    e2.usart2.rx_feed(btft.status_packet(40))
    e2.advance(0.3)
    e2.usart2.rx_feed(btft.read_packet(7, 'BIG.BIN', 0, 512))
    e2.advance(3.0)
    forced = ram16(e2, image, 'ble_cts_forced')
    cts(e2, None)
    got = []
    for _ in range(100):
        e2.advance(0.1)
        got += link.answers()
    T.check('F9: every byte left the line on MSI', sws and all(x == 0 for x in sws), 'SWS values %r' % sorted(set(sws)))
    T.check('F9: every byte started with SW and SWS both MSI', starts and all(x == 0 for x in starts),
            'SW|SWS values %r' % sorted(set(starts)))
    T.check('F9: a held byte was sent with CTSE off', forced > forced0, '%d -> %d' % (forced0, forced))
    T.check('F9: both answers arrived', len(got) >= 2, repr(got[:3]))
    s = e2.snapshot()
    T.check('F9: no unmodelled access, no safety violation', s['unmodelled'] == 0 and not s['safety'],
            'unmodelled %r safety %r' % (s['unmodelled'], s['safety']))


def main(argv):
    image = argv[0] if argv else os.path.join(T.ROOT, 'firmware', 'build', 'EEVBlog.bin')
    run_tests(image)
    print('RESULT', ('FAIL: ' + ', '.join(T.fails)) if T.fails else 'ALL PASS', flush=True)
    return 1 if T.fails else 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))

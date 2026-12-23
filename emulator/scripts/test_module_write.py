"""Emulator test of the whole-image write of the Bluetooth module (firmware ble/blewrite.s bwf_run, key code 0xBC, built
with BLE_BAUD_PROBE = 1; design.md "BM-2w revised").

    python -I emulator/scripts/test_module_write.py IMAGE NEW OLD CASE

NEW is the 128 KB image to write, OLD the 128 KB read-out of the module.  The CC2540 model is that of test_flow.py with
the parts a write needs, from TI SWRU191F: WR_CONFIG, BURST_WRITE, XDATA, two DMA channels, FCTL with the times of a page
erase (20 ms) and of a page write (20 us a word), flash that only an erase sets back to 1.  Any erase or write of page
63, any CHIP_ERASE and any instruction the model does not know is a fault.
CASE  write     NEW over OLD: result 32, the flash equal to NEW, page 63 never touched, the marker gone, the link up
      back      OLD over NEW, the way back
      page30    power lost after page 30 was erased; the write is repeated at power-on and ends equal
      page0     power lost while page 0 is blank in the last step; the same
      refuse    page 63 of the file wrong, a locked page, no file: 29, 35, 31 and nothing erased; file equal: 34
      ours      BM-2z: the model holds NEW (our firmware, the mark at 0x1F020) from power-on: ble_module_ours 1; OLD
                written over it: result 32 and ble_module_ours 0 (BM-1e F1: read from the written module, which
                holds no settings record and no mark)
      ours62    BM-2z, the page writer (bw_run, key 0xB4, 0:BLEW.BIN): NEW from power-on, ble_module_ours 1; NEW with
                page 62 blank written: page 62 alone erased and written, result 1, ble_module_ours 0 (BM-1e F1: read
                from the written module: page 62 blank)
The first WIRE commands of each run go over the simulated wires bit by bit; after them the
routines brd_cc_cmd and brd_cc_burst hand each command to the model at once, with the time their own instruction counts
give (119 cycles a byte, blewrite.s header).  test_flow.py covers the wire level over a whole read-out.
RUN LIMIT: 1 run per case.
"""
import os
import shutil
import sys

sys.dont_write_bytecode = True
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, '..', 'tools'))
sys.path.insert(0, os.path.dirname(HERE))
import test_backlight_timer as T  # noqa: E402
import test_bft_files as F  # noqa: E402
import test_careful as C  # noqa: E402
from unicorn import UC_HOOK_CODE  # noqa: E402
from unicorn.arm_const import UC_ARM_REG_LR, UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2  # noqa: E402
from test_flow import CC, ram16  # noqa: E402

PAGE, P63 = 2048, 0x1F800
WIRE = 2000
HALT = b'\x80\xFE' + b'\xFF' * 2046


class Module(CC):
    """The debug interface of test_flow.CC with RAM, DMA and flash writing."""

    def __init__(self, e, flash, image, stop=None):
        super().__init__(e, bytes(flash))
        for name in ('brd_cc_cmd', 'brd_cc_burst'):
            at = T.symbol(map_of(image), name) & ~1
            e.m.uc.hook_add(UC_HOOK_CODE, self.at_once, name, begin=at, end=at)
        self.flash = bytearray(flash)
        self.stop, self.lost = stop, None           # stop: (page, n) - the power fails after the n-th erase of page
        self.xdata = bytearray(0x2000)
        self.sfr = {0xD1: 0, 0xD6: 0, 0x9E: 0x80}
        self.fctl, self.faddr, self.until = 0x04, 0, 0.0
        self.filled, self.erased, self.written = 0, [], []

    def at_once(self, uc, address, size, name):
        """One command without the wires: registers as the routine leaves them."""
        if len(self.cmds) < WIRE or not self.debug or self.phase != 'in' or self.bits:
            return
        m = self.e.m
        r0, r1, r2 = (uc.reg_read(r) for r in (UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2))
        data = bytes(uc.mem_read(r0 + 1, uc.mem_read(r0, 1)[0]))
        outputs = 1
        if name == 'brd_cc_burst':
            data += bytes(uc.mem_read(r1, r2))
        else:
            outputs = r1 & 0xFF
        self.cmd = []
        for i, byte in enumerate(data):
            self.cmd.append(byte)
            if self.complete() != (i == len(data) - 1):
                self.bad.append('command length %s' % data[:4].hex())
        self.execute()
        self.cmd = []
        if len(self.out) != outputs:
            self.bad.append('%d output bytes asked, %d given' % (outputs, len(self.out)))
        uc.reg_write(UC_ARM_REG_R0, int.from_bytes(bytes(self.out), 'big'))
        uc.reg_write(UC_ARM_REG_R1, 0)
        m._settle(address)
        m._charge(119 * (len(data) + outputs + self.notready))
        m._resume = uc.reg_read(UC_ARM_REG_LR) | 1
        uc.emu_stop()

    def now(self):
        return float(self.e.m.elapsed_s())

    def on_reset(self, pin, level, cycles):
        super().on_reset(pin, level, cycles)
        if level == 0:
            self.sfr.update({0xD1: 0, 0xD6: 0})
            self.fctl = 0x04

    def complete(self):
        c = self.cmd[0]
        if c in (0x1D, 0x81):
            if len(self.cmd) == 1:
                self.cmds.append(c)
            return len(self.cmd) == (2 if c == 0x1D else 2 + 256)
        return super().complete()

    def descriptor(self, channel):
        at = self.sfr.get(0xD5 - 2 * channel, 0) << 8 | self.sfr.get(0xD4 - 2 * channel, 0)
        return bytes(self.xdata[at:at + 8])

    def busy(self):
        if self.fctl & 3 and self.now() >= self.until:
            self.fctl &= ~3
        return bool(self.fctl & 3)

    def read(self, address):
        if address < 0x2000:
            return self.xdata[address]
        if address == 0x6270:
            return (0x80 if self.busy() else 0) | self.fctl
        if address in (0x6271, 0x6272):
            return self.faddr >> (8 * (address - 0x6271)) & 0xFF
        if address == 0x6276:
            return self.size_code << 4 | 0x04
        self.bad.append('XDATA read %04X' % address)
        return 0

    def write(self, address, value):
        if address < 0x1F00:
            self.xdata[address] = value
        elif address in (0x6271, 0x6272):
            shift = 8 * (address - 0x6271)
            self.faddr = self.faddr & ~(0xFF << shift) | value << shift
        elif address == 0x6270:
            if self.busy():
                self.bad.append('FCTL written while busy')
            self.fctl = value & 0x0F
            if value & 1:
                self.erase()
            elif value & 2:
                self.program()
        else:
            self.bad.append('XDATA write %04X' % address)

    def place(self, what):
        if self.faddr & 0x1FF or self.faddr >= 0x8000:
            self.bad.append('%s at word %04X' % (what, self.faddr))
        page = self.faddr >> 9
        if page == 63:
            self.bad.append('%s of page 63' % what)
        return page

    def erase(self):
        page = self.place('erase')
        self.flash[page * PAGE:(page + 1) * PAGE] = b'\xFF' * PAGE
        self.erased.append(page)
        self.until = self.now() + 0.020
        if self.stop and self.lost is None and self.stop == (page, self.erased.count(page)):
            self.lost = bytes(self.flash)

    def program(self):
        page = self.place('write')
        want = bytes((0, 0, 0x62, 0x73, 0x08, 0x00, 18, 0x42))
        if not self.sfr[0xD6] & 2 or self.descriptor(1) != want:
            self.bad.append('write without DMA: %s' % self.descriptor(1).hex())
            return
        for i in range(PAGE):
            self.flash[page * PAGE + i] &= self.xdata[i]
        self.sfr[0xD6] &= ~2
        self.sfr[0xD1] |= 2
        self.written.append(page)
        self.until = self.now() + 512 * 20e-6

    def burst(self, data):
        want = bytes((0x62, 0x60, 0, 0, 0x08, 0x00, 31, 0x12))
        if not self.sfr[0xD6] & 1 or self.descriptor(0) != want:
            self.bad.append('burst without DMA: %s' % self.descriptor(0).hex())
            return
        self.xdata[self.filled:self.filled + 256] = data
        self.filled += 256
        if self.filled == PAGE:
            self.sfr[0xD6] &= ~1
            self.sfr[0xD1] |= 1

    def execute(self):
        c, ins = self.cmd[0], self.cmd[1:]
        if c == 0x1D:
            self.out = [0x32]
            if ins != [0x22]:
                self.bad.append('WR_CONFIG %02X' % ins[0])
        elif c == 0x81:
            self.out = [0x32]
            self.burst(bytes(ins[1:]))
        elif c == 0x34:
            super().execute()
            self.out = [self.out[0] | 0x02]
        elif c == 0x68 or ins[0] in (0x90, 0xE4, 0x93, 0xA3) or ins[:2] == [0x75, 0x9F]:
            super().execute()
        else:
            if ins == [0xE0]:
                self.a = self.read(self.dptr)
            elif ins == [0xF0]:
                self.write(self.dptr, self.a)
            elif ins[0] == 0x74:
                self.a = ins[1]
            elif ins[0] == 0x44:
                self.a |= ins[1]
            elif ins[0] == 0xE5 and ins[1] in self.sfr:
                self.a = self.sfr[ins[1]]
            elif ins[0] == 0x75 and 0xD1 <= ins[1] <= 0xD6:
                self.sfr[ins[1]] = self.sfr[0xD1] & ins[2] if ins[1] == 0xD1 else ins[2]
                if ins[1] == 0xD6 and ins[2] & 1:
                    self.filled = 0
            else:
                self.bad.append('instruction %s' % bytes(ins).hex())
            self.out = [self.a]
        self.bits = 0


def make_card(files):
    path, _ = F.build_card()
    with F.Volume(path, writable=True) as v:
        for n, (name, data) in enumerate(files):
            F.put_file(v, name, data, F.fat_date(2026, 12, 22), F.fat_time(12, 0, 0), 60 + n)
    return path


def on_card(card, name):
    return next((d for p, d in F.card_state(card).items() if p.upper().endswith(name)), None)


def key(e, image, code=0xBC):
    e.m.uc.mem_write(T.symbol(map_of(image), 'bw_result'), b'\0')
    e.usart2.rx_feed(C.key_frame(code))


def map_of(image):
    return os.path.join(os.path.dirname(os.path.abspath(image)), '121gw.map')


def result(e, image):
    return ram16(e, image, 'bw_result') & 0xFF


def wait(e, image, module, limit=900):
    t0 = e.m.elapsed_s()
    while e.m.elapsed_s() - t0 < limit:
        e.advance(0.25)
        if result(e, image) or module.lost is not None or module.bad:
            break
    return result(e, image), float(e.m.elapsed_s() - t0)


def start(image, card):
    T.Emulator.sdcard_path, T.Emulator.sdcard_mb = card, 64


def check_end(name, e, image, module, card, new, seconds):
    T.check(name + ': the flash equals the file', bytes(module.flash) == new)
    T.check(name + ': no fault in the model', not module.bad, repr(module.bad[:5]))
    T.check(name + ': page 63 never erased or written', 63 not in module.erased + module.written)
    T.check(name + ': no CHIP_ERASE', not [c for c in module.cmds if c & 0xF8 == 0x10])
    T.check(name + ': the marker is gone', on_card(card, 'BLEF.RUN') is None)
    s = e.snapshot()
    T.check(name + ': no unmodelled access, no safety violation', s['unmodelled'] == 0 and not s['safety'],
            'unmodelled %r safety %r' % (s['unmodelled'], s['safety']))
    print('  %s: %.0f s on the meter' % (name, seconds), flush=True)


def write_case(image, new, old, name):
    card = make_card([('BLE112.BIN', old), ('BLEF.BIN', new)])
    start(image, card)
    e = C.boot(image)
    module = Module(e, old, image)
    saved = bytes(e.m.eeprom)
    key(e, image)
    r, seconds = wait(e, image, module)
    T.check(name + ': result 32', r == 32, 'result %d page %d' % (r, ram16(e, image, 'bw_result') >> 8 & 63))
    n_after = len(e.ble_rx)                 # frames are counted only from the end of the write
    e.advance(3.0)
    T.check(name + ': page 0 first and last, 1 to 62 between', module.erased == [0] + list(range(1, 63)) + [0]
            and module.written == module.erased, repr(module.erased))
    check_end(name, e, image, module, card, new, seconds)
    T.check(name + ': calibration and settings memory unchanged', bytes(e.m.eeprom) == saved)
    T.check(name + ': the link is up again', len(C.frames_with_times(e, n_after)) >= 1)


def power_case(image, new, old, name, stop):
    card = make_card([('BLE112.BIN', old), ('BLEF.BIN', new)])
    start(image, card)
    e = C.boot(image)
    module = Module(e, old, image, stop)
    key(e, image)
    wait(e, image, module)
    T.check(name + ': the power fails during the write', module.lost is not None and result(e, image) == 0,
            'result %d faults %r' % (result(e, image), module.bad[:3]))
    lost = module.lost
    T.check(name + ': the module cannot run a half-written program', lost[:4] in (HALT[:4], b'\xFF' * 4), lost[:4].hex())
    T.check(name + ': the marker is on the card', on_card(card, 'BLEF.RUN') is not None)
    after = card + '.after'
    shutil.copyfile(card, after)
    start(image, after)
    e = T.make(image)
    module = Module(e, lost, image)
    e.command({'dial': 2})
    r, seconds = wait(e, image, module)
    T.check(name + ': repeated at power-on, result 32', r == 32, 'result %d' % r)
    e.advance(3.0)
    check_end(name, e, image, module, after, new, seconds)


def refuse_case(image, new, old):
    wrong = bytearray(new)
    wrong[0x1FFEA] ^= 1
    locked = bytearray(old)
    locked[0x1FFF0] = 0xFE
    for name, files, flash, want in (
            ('another address in page 63', [('BLE112.BIN', old), ('BLEF.BIN', bytes(wrong))], old, 29),
            ('a locked page', [('BLE112.BIN', old), ('BLEF.BIN', new)], locked, 35),
            ('no file', [('BLE112.BIN', old)], old, 31),
            ('no read-out', [('BLEF.BIN', new)], old, 27),
            ('the same image', [('BLE112.BIN', old), ('BLEF.BIN', old)], old, 34)):
        card = make_card(files)
        start(image, card)
        e = C.boot(image)
        module = Module(e, flash, image)
        key(e, image)
        r, _ = wait(e, image, module)
        T.check('%s: result %d, nothing erased' % (name, want), r == want and not module.erased and not module.bad,
                'result %d erased %r faults %r' % (r, module.erased, module.bad[:3]))
        e.advance(1.0)
        T.check(name + ': no marker', on_card(card, 'BLEF.RUN') is None)


def ours_case(image, new, old):
    card = make_card([('BLE112.BIN', new), ('BLEF.BIN', old)])
    start(image, card)
    e = T.make(image)
    module = Module(e, new, image)
    e.command({'dial': 2})
    e.advance(3.0)
    ours = T.symbol(map_of(image), 'ble_module_ours')
    T.check('ours: ble_module_ours 1 after the power-on probe', T.rd(e, ours) == 1, '%d' % T.rd(e, ours))
    T.ble_on(e)
    e.advance(1.0)
    key(e, image)
    r, seconds = wait(e, image, module)
    T.check('ours: result 32', r == 32, 'result %d' % r)
    e.advance(3.0)
    T.check('ours: ble_module_ours 0 after the write', T.rd(e, ours) == 0, '%d' % T.rd(e, ours))
    check_end('ours', e, image, module, card, old, seconds)


def ours62_case(image, new):
    blank62 = bytearray(new)
    blank62[0x1F000:0x1F800] = b'\xFF' * PAGE
    card = make_card([('BLE112.BIN', new), ('BLEW.BIN', bytes(blank62))])
    start(image, card)
    e = T.make(image)
    module = Module(e, new, image)
    e.command({'dial': 2})
    e.advance(3.0)
    ours = T.symbol(map_of(image), 'ble_module_ours')
    T.check('ours62: ble_module_ours 1 after the power-on probe', T.rd(e, ours) == 1, '%d' % T.rd(e, ours))
    T.ble_on(e)
    e.advance(1.0)
    key(e, image, 0xB4)
    r, seconds = wait(e, image, module)
    T.check('ours62: result 1, page 62 alone erased and written', r == 1 and module.erased == [62]
            and module.written == [62], 'result %d erased %r written %r' % (r, module.erased, module.written))
    e.advance(3.0)
    T.check('ours62: ble_module_ours 0 after the write', T.rd(e, ours) == 0, '%d' % T.rd(e, ours))
    T.check('ours62: the flash equals the file', bytes(module.flash) == bytes(blank62))
    T.check('ours62: no fault in the model', not module.bad, repr(module.bad[:5]))


def main(argv):
    image, new, old, case = argv
    new, old = (open(p, 'rb').read() for p in (new, old))
    assert len(new) == len(old) == 0x20000 and new[P63:] == old[P63:]
    if case == 'write':
        write_case(image, new, old, case)
    elif case == 'back':
        write_case(image, old, new, case)
    elif case == 'page30':
        power_case(image, new, old, case, (30, 1))
    elif case == 'page0':
        power_case(image, new, old, case, (0, 2))
    elif case == 'refuse':
        refuse_case(image, new, old)
    elif case == 'ours':
        ours_case(image, new, old)
    elif case == 'ours62':
        ours62_case(image, new)
    else:
        raise SystemExit('unknown case ' + case)
    print('RESULT', ('FAIL: ' + ', '.join(T.fails)) if T.fails else 'ALL PASS', flush=True)
    return 1 if T.fails else 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))

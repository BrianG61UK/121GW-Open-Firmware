"""BM-2v: the bootloader's update mode at the Bluetooth module's own speed, and the bootloader update through the
firmware over Bluetooth, in the emulator (bootloader B-1.20, firmware F-1.50; design.md "BM-2v revised", "BM-2v3":
update mode on PLL 32 MHz from the crystal, USART2_BRR 0x116 = 115108 baud, 0x683 = 19196 baud).

    BL_EMU_ROOT=~/121gw-re/emulator BL_FW_IMAGE=~/121gw-re/firmware/build/EEVBlog.bin \\
        python3 -I bootloader/tests/test_speed.py [S1 S2 ...]

The sender (the module's side of the wire) is given its baud rate: the emulator's USART receiver (emu/periph/usart.py
rx_feed baud=) delivers its bytes as sent only within the receiver's tolerance (RM0038 27.3.5 Tables 153 / 154),
otherwise as frames with FE set and wrong values.
  S1 our module at 115200 (the CC2540 debug-interface model with the 115200 set-up records, test_ble_ours.py): the
     firmware runs USART2 at 115200; key code 0x91 sent at 115200; update mode with USART2_BRR equal to the firmware's
     (the handover in RTC_BKP2R / RTC_BKP3R); a firmware transfer at 115200: END status 0, the firmware runs
  S2 no handover (MEM + HOLD at power-on), sender at 115200: STATUS asked every 0.5 s, answered within 10 tries (the
     search moves from 19200 on framing errors), USART2_BRR 0x116 then; a firmware transfer: END status 0
  S3 no handover, sender at 19200 (the original module): the first STATUS is answered at USART2_BRR 0x683
  S4 the bootloader updated through the firmware over Bluetooth (install file, START kind 1) on a meter whose running
     bootloader is held intact in slot A: END status 0, restart; control records INSTALL slot B, TRIAL slot A, OK; the
     bootloader mark has the new version; the starter and the firmware mark unchanged; the firmware runs
  S6 as S1 with four DATA packets on the way (companion BOOT_AHEAD_PACKETS), plain and packed: END status 0 both
  S7 update mode without a packet: on PLL 32 MHz, still there at 28 s, the firmware runs after the 30 s window on MSI
  S8 no valid firmware, 115200 locked: module off after 10 min (MSI), a key: module on at 32 MHz with BRR 0x116,
     STATUS at the first try, a packed transfer: END status 0
  S9 the same with the running bootloader in slot B: INSTALL slot A, TRIAL slot B, OK; slot B untouched
  S10 the write guard (F-1.50): the first erase forced into the running slot is refused, both slots in turn
  S5 the same with no slot holding the running bootloader (slot A erased): END status 0x17, slots and control area
     unchanged
The data EEPROM must be unchanged after every test.
RUN LIMIT: 1 run of this script.
"""
import functools
import os
import struct
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.dont_write_bytecode = True
sys.path.insert(0, HERE)
import test_bootloader as TB                          # noqa: E402  (paths, flash image, Host, helpers)
from test_bootloader import B, T, U, btft             # noqa: E402
from test_module_write import Module                  # noqa: E402  (CC2540 debug-interface model)
import test_ble_ours as O                             # noqa: E402  (module flash with the 115200 set-up records)

FAST, SLOW = 115200, 19200
INSTALL_VER = 0x00010200
SLOT_HDR = 0x100


def at(e, baud):
    """Every byte fed to USART2 from now on is sent at `baud`."""
    e.usart2.rx_feed = functools.partial(type(e.usart2).rx_feed, e.usart2, baud=baud)


def slot_bytes(img, version):
    h = B.header(img, version)
    return h + bytes(SLOT_HDR - len(h)) + img


def two_part(slot_a=True, slot=None):
    """flash_image() with the running bootloader also held in slot A (header page + image), as after an install;
    `slot` B.SLOT_B holds it in slot B instead (slot A erased), as after an update into slot B."""
    f = bytearray(TB.flash_image())
    if slot is None and slot_a:
        slot = B.SLOT_A
    if slot is not None:
        s = slot_bytes(TB.BOOT, 0x10000)
        o = slot - 0x08000000
        f[o:o + len(s)] = s
    return bytes(f)


def force_erase(e, at):
    """Code hook at blinst_erase_page (firmware map): its first call erases `at` instead of the page it was given, as
    a fault in the caller would; the write guard (blinst_allowed) must refuse it.  Returns the list of calls seen."""
    from unicorn import UC_HOOK_CODE
    from unicorn.arm_const import UC_ARM_REG_R0
    a = T.symbol(os.path.join(os.path.dirname(os.path.abspath(TB.IMAGE_PATH)), '121gw.map'), 'blinst_erase_page') & ~1
    calls = []

    def hook(uc, address, size, user):
        calls.append(uc.reg_read(UC_ARM_REG_R0))
        if len(calls) == 1:
            uc.reg_write(UC_ARM_REG_R0, at)
    e.m.uc.hook_add(UC_HOOK_CODE, hook, None, a, a)
    return calls


def probe(h, tries=10, every=0.5):
    """STATUS 0x80 every `every` s until answered; returns (answer, try number) or (None, tries)."""
    for i in range(1, tries + 1):
        h.answers()
        h.e.usart2.rx_feed(btft.packet(5, 0, b'\x80'))
        got = h.wait(1, every)
        if got:
            return got[0], i
    return None, tries


def module_meter(flash):
    e = TB.meter(flash)
    cc = Module(e, O.flash(True), TB.IMAGE_PATH)
    return e, cc


def s1(ee0):
    print('S1 our module at 115200: handover at key 0x91')
    e, cc = module_meter(TB.flash_image())
    e.command({'dial': 2})
    e.advance(4.0)
    if not TB.ble_on(e):
        T.long_press(e, 'PEAK')
        e.advance(1.0)
    fw_brr = e.usart2.brr
    rb = e.usart2.rx_baud()
    T.check('the firmware runs USART2 at 115200 (BRR 0x%X, %s baud)' % (fw_brr, rb),
            rb is not None and abs(rb - FAST) / FAST < 0.0333)
    at(e, FAST)
    e.usart2.rx_feed(b'\xF4' + b'9191')
    e.advance(2.0)
    T.check('update mode after the request', TB.texts(e) == ('-1AP-', '-1AP-'), repr(TB.texts(e)))
    T.check('update mode on PLL 32 MHz', e.m.sysclk_hz == 32_000_000, repr(e.m.sysclk_hz))
    T.check('USART2_BRR 0x116 (the handed 0x%X names 115200)' % fw_brr, e.usart2.brr == 0x116, hex(e.usart2.brr))
    h = TB.Host(e)
    st, n = probe(h)
    T.check('STATUS answered at the first try', st is not None and n == 1, repr((st, n)))
    a, secs = h.transfer(TB.APP, TB.KIND_FW)
    T.check('firmware at 115200: END status 0', a is not None and a[1] == 0, repr(a))
    print('     %d bytes in %.1f s emulated' % (len(TB.APP), secs))
    e.advance(3.0)
    T.check('the firmware runs', TB.app_running(e))
    TB.check_ee(e)
    return ee0


def s2(ee0):
    print('S2 no handover, sender at 115200: the search')
    e = TB.meter(TB.flash_image(), keys=('MEM', 'HOLD'))
    e.advance(1.0)
    TB.release(e)
    at(e, FAST)
    h = TB.Host(e)
    st, n = probe(h)
    T.check('STATUS answered within 10 tries (try %d)' % n, st is not None and st[1] == 0, repr(st))
    T.check('USART2_BRR 0x116 on PLL 32 MHz', e.usart2.brr == 0x116 and e.m.sysclk_hz == 32_000_000,
            repr((hex(e.usart2.brr), e.m.sysclk_hz)))
    a, secs = h.transfer(TB.APP, TB.KIND_FW)
    T.check('firmware at 115200: END status 0', a is not None and a[1] == 0, repr(a))
    print('     %d bytes in %.1f s emulated' % (len(TB.APP), secs))
    e.advance(3.0)
    T.check('the firmware runs', TB.app_running(e))
    TB.check_ee(e)
    return ee0


def s3(ee0):
    print('S3 no handover, sender at 19200')
    e = TB.meter(TB.flash_image(), keys=('MEM', 'HOLD'))
    e.advance(1.0)
    TB.release(e)
    at(e, SLOW)
    st, n = probe(TB.Host(e))
    T.check('STATUS answered at the first try', st is not None and n == 1, repr((st, n)))
    T.check('USART2_BRR 0x683 on PLL 32 MHz', e.usart2.brr == 0x683 and e.m.sysclk_hz == 32_000_000,
            repr((hex(e.usart2.brr), e.m.sysclk_hz)))
    TB.check_ee(e)
    return ee0


def _page_ld(e):
    e.command({'dial': 2})
    e.advance(3.0)
    if not TB.ble_on(e):
        T.long_press(e, 'PEAK')
        e.advance(1.0)
    e.m.uc.mem_write(U.ADDR_ITEM, bytes([21]))
    T.press(e, 'SETUP', gap=0.6)
    T.check('page Ld shown', T.rd(e, U.ADDR_ITEM) == 39 and T.sub_text(e) == 'LD-BT', T.sub_text(e))


def _send_install(link, data):
    import zlib
    link.send(btft.packet(btft.T_START, 0, struct.pack('<IIB', len(data), zlib.crc32(data) & 0xFFFFFFFF, 1)))
    pkts = btft.data_packets(data)
    for p in pkts:
        a = link.send(p, timeout=20.0)
        if a is None or a[1] != 0:
            return a
    return link.send(btft.packet(btft.T_END, len(pkts)), timeout=120.0)


def _records(e):
    area = TB.flash(e, B.CTL_BASE, 64)
    return [struct.unpack_from('<III', area, o)[1:] for o in range(0, 64, 16) if any(area[o:o + 16])]


def s4(ee0):
    print('S4 bootloader update through the firmware over Bluetooth')
    e = TB.meter(two_part())
    e.command({'battery': 6.0})
    _page_ld(e)
    starter0 = TB.flash(e, 0x08000000, 0x400)
    fwmark0 = TB.flash(e, B.FW_MARK, 0x100)
    data = B.install(TB.STARTER, TB.BOOT, INSTALL_VER)
    a = _send_install(U.Link(e), data)
    T.check('END status 0', a is not None and a[1] == 0, repr(a))
    e.advance(6.0)                                   # restart, the starter installs, the new bootloader confirms
    recs = _records(e)
    T.check('records INSTALL slot B, TRIAL slot A, OK', recs[:3] == [(B.CMD_INSTALL, B.SLOT_B),
                                                                    (B.CMD_TRIAL, B.SLOT_A), (B.CMD_OK, 0)], repr(recs))
    T.check('bootloader mark: version 1.2.0', B.parse_header(TB.flash(e, B.MARK, 20)) == (len(TB.BOOT),
                                                                                          B.crc32(TB.BOOT), INSTALL_VER))
    T.check('starter unchanged', TB.flash(e, 0x08000000, 0x400) == starter0)
    T.check('firmware mark unchanged', TB.flash(e, B.FW_MARK, 0x100) == fwmark0)
    T.check('the firmware runs', TB.app_running(e))
    TB.check_ee(e)
    return ee0


def s9(ee0):
    print('S9 bootloader update through the firmware with the running bootloader in slot B: slot A is written')
    e = TB.meter(two_part(slot=B.SLOT_B))
    e.command({'battery': 6.0})
    _page_ld(e)
    slot_b0 = TB.flash(e, B.SLOT_B, 0x6000)
    starter0 = TB.flash(e, 0x08000000, 0x400)
    fwmark0 = TB.flash(e, B.FW_MARK, 0x100)
    a = _send_install(U.Link(e), B.install(TB.STARTER, TB.BOOT, INSTALL_VER))
    T.check('END status 0', a is not None and a[1] == 0, repr(a))
    T.check('slot B (running bootloader) unchanged by the firmware', TB.flash(e, B.SLOT_B, 0x6000) == slot_b0)
    e.advance(6.0)
    recs = _records(e)
    T.check('records INSTALL slot A, TRIAL slot B, OK', recs[:3] == [(B.CMD_INSTALL, B.SLOT_A),
                                                                    (B.CMD_TRIAL, B.SLOT_B), (B.CMD_OK, 0)], repr(recs))
    T.check('bootloader mark: version 1.2.0', B.parse_header(TB.flash(e, B.MARK, 20)) == (len(TB.BOOT),
                                                                                          B.crc32(TB.BOOT), INSTALL_VER))
    T.check('starter unchanged', TB.flash(e, 0x08000000, 0x400) == starter0)
    T.check('firmware mark unchanged', TB.flash(e, B.FW_MARK, 0x100) == fwmark0)
    T.check('the firmware runs', TB.app_running(e))
    TB.check_ee(e)
    return ee0


def s10(ee0):
    print('S10 write guard: an erase of the slot holding the running bootloader is refused (slot A free and slot B free)')
    for running, free in ((B.SLOT_B, B.SLOT_A), (B.SLOT_A, B.SLOT_B)):
        e = TB.meter(two_part(slot=running))
        e.command({'battery': 6.0})
        _page_ld(e)
        keep = {n: TB.flash(e, at, size) for n, at, size in (('running slot', running, 0x6000),
                                                             ('control area', B.CTL_BASE, 0x0805FF00 - B.CTL_BASE),
                                                             ('starter', 0x08000000, 0x400),
                                                             ('firmware mark', B.FW_MARK, 0x100))}
        calls = force_erase(e, running)
        a = _send_install(U.Link(e), B.install(TB.STARTER, TB.BOOT, INSTALL_VER))
        tag = 'free slot 0x%08X: ' % free
        T.check(tag + 'the firmware asked to erase the free slot first, the hook moved it to the running slot',
                calls[:1] == [free], repr([hex(c) for c in calls[:2]]))
        T.check(tag + 'END status not 0', a is not None and a[1] != 0, repr(a))
        for n, at, size in (('running slot', running, 0x6000), ('control area', B.CTL_BASE, 0x0805FF00 - B.CTL_BASE),
                            ('starter', 0x08000000, 0x400), ('firmware mark', B.FW_MARK, 0x100)):
            T.check(tag + n + ' unchanged', TB.flash(e, at, size) == keep[n])
        e.advance(3.0)
        T.check(tag + 'the firmware runs', TB.app_running(e))
        TB.check_ee(e)
    return ee0


def s5(ee0):
    print('S5 no slot holds the running bootloader: refused')
    e = TB.meter(two_part(slot_a=False))
    e.command({'battery': 6.0})
    _page_ld(e)
    slots0 = TB.flash(e, B.SLOT_A, 0x0805FF00 - B.SLOT_A)
    a = _send_install(U.Link(e), B.install(TB.STARTER, TB.BOOT, INSTALL_VER))
    T.check('END status 0x17, "LdE 7"', a is not None and a[1] == 0x17 and T.sub_text(e) == 'LDE 7',
            repr((a, T.sub_text(e))))
    T.check('slots and control area unchanged', TB.flash(e, B.SLOT_A, 0x0805FF00 - B.SLOT_A) == slots0)
    TB.check_ee(e)
    return ee0


def s6(ee0):
    print('S6 our module at 115200, four packets on the way (companion BOOT_AHEAD_PACKETS), plain and packed')
    e, cc = module_meter(TB.flash_image())
    e.command({'dial': 2})
    e.advance(4.0)
    if not TB.ble_on(e):
        T.long_press(e, 'PEAK')
        e.advance(1.0)
    at(e, FAST)
    e.usart2.rx_feed(b'\xF4' + b'9191')
    e.advance(2.0)
    h = TB.Host(e)
    st, n = probe(h)
    T.check('STATUS answered', st is not None, repr((st, n)))
    a, secs = h.transfer(TB.APP, TB.KIND_FW, window=4)
    T.check('plain, 4 on the way: END status 0', a is not None and a[1] == 0, repr(a))
    print('     plain: %d bytes in %.1f s emulated' % (len(TB.APP), secs))
    e.advance(3.0)
    T.check('the firmware runs', TB.app_running(e))
    at(e, FAST)
    e.usart2.rx_feed(b'\xF4' + b'9191')
    e.advance(2.0)
    h = TB.Host(e)
    st, n = probe(h)
    a, secs = h.transfer(TB.APP, TB.KIND_FW | TB.PACKED, stream=TB.pack_stream(TB.APP), window=4)
    T.check('packed, 4 on the way: END status 0', a is not None and a[1] == 0, repr(a))
    print('     packed: %d bytes in %.1f s emulated, %d packets' % (len(TB.APP), secs, h.packets))
    e.advance(3.0)
    T.check('the firmware runs', TB.app_running(e))
    T.check('flash holds the image', TB.flash(e, 0x08006000, len(TB.APP)) == TB.APP)
    TB.check_ee(e)
    return ee0


def s7(ee0):
    print('S7 update mode left without a packet: 30 s on 32 MHz ticks, the firmware starts on MSI')
    e = TB.meter(TB.flash_image(), keys=('MEM', 'HOLD'))
    e.advance(1.0)
    TB.release(e)
    e.advance(1.0)
    T.check('update mode on PLL 32 MHz', TB.texts(e) == ('-1AP-', '-1AP-') and e.m.sysclk_hz == 32_000_000,
            repr((TB.texts(e), e.m.sysclk_hz)))
    e.advance(26.0)
    T.check('still in update mode 28 s after the start', TB.texts(e) == ('-1AP-', '-1AP-'), repr(TB.texts(e)))
    e.advance(6.0)
    T.check('the firmware runs after the 30 s window', TB.app_running(e))
    T.check('the firmware runs on MSI 4.194 MHz', e.m.sysclk_hz == 4194304, repr(e.m.sysclk_hz))
    TB.check_ee(e)
    return ee0


def module_power(e):
    """PF15 = the module's supply (bl_ble_on / bl_ble_off), from the GPIO model (the registers are not RAM)."""
    return e.gpio['F'].output_level(15) == 1


def s8(ee0):
    print('S8 no valid firmware: module off after 10 min (MSI), a key switches it on again at the locked speed')
    e = TB.meter(TB.flash_image(mark=False))
    e.advance(2.0)
    at(e, FAST)
    h = TB.Host(e)
    st, n = probe(h)
    T.check('STATUS answered at 115200 (try %d), BRR 0x116' % n, st is not None and e.usart2.brr == 0x116,
            repr((st, hex(e.usart2.brr))))
    e.advance(605.0)
    T.check('10 min without a packet: module off, MSI 4.194 MHz', not module_power(e) and e.m.sysclk_hz == 4194304,
            repr((module_power(e), e.m.sysclk_hz)))
    T.press(e, 'HOLD')
    e.advance(1.0)
    T.check('a key: module on, PLL 32 MHz, BRR 0x116 (the locked speed)',
            module_power(e) and e.m.sysclk_hz == 32_000_000 and e.usart2.brr == 0x116,
            repr((module_power(e), e.m.sysclk_hz, hex(e.usart2.brr))))
    h = TB.Host(e)
    st, n = probe(h)
    T.check('STATUS answered at 115200 at the first try', st is not None and n == 1, repr((st, n)))
    a, secs = h.transfer(TB.APP, TB.KIND_FW | TB.PACKED, stream=TB.pack_stream(TB.APP), window=4)
    T.check('packed firmware at 115200: END status 0', a is not None and a[1] == 0, repr(a))
    e.advance(3.0)
    T.check('the firmware runs', TB.app_running(e))
    TB.check_ee(e)
    return ee0


SCENARIOS = {n: globals()[n.lower()] for n in ['S1', 'S2', 'S3', 'S4', 'S5', 'S6', 'S7', 'S8', 'S9', 'S10']}


def main(argv):
    names = [a.upper() for a in argv] or list(SCENARIOS)
    for n in names:
        SCENARIOS[n](None)
    if T.fails:
        print('FAILED: %d checks' % len(T.fails))
        return 1
    print('speed: all checks passed (%s)' % ' '.join(names))
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))

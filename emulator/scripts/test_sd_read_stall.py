"""Induced emulator test of the card read fixes D1 (F-1.39, firmware/src/sd/sdcard.s sd_send_status, sd/diskio.s
disk_read and sd_read_abort), of the stall diagnosis D3 (F-1.40, sd/diskio.s sd_dg_stall_regs, STATUS 57 .. 69) and of the supply dip counter
D5 / D5b (F-1.42, STATUS 70 .. 107) and of the card read order D6 (F-1.43, sd/sdcard.s sd_read_block).

    python -I emulator/scripts/test_sd_read_stall.py [image]        default firmware/build/EEVBlog.bin

Found on a meter (2026-12-13, F-1.38, a 128 GB card with one 8 GB FAT32 partition, page Ld): reads whose data end flag
the driver never saw (taken on the hardware counters, STATUS 12 went from 3 to 10 in one 185 KB download), and one read
the card did not finish: CMD13 answered state data for 2.68 s, the call failed and the next card session failed at
open.  The card of the emulator (emu/sdcard.py, emu/periph/sdio.py) has a test fault for the second case; the first
needs the SDIO interrupt to come late, which this script makes by holding back IRQ45 as the NVIC latches it.

The 64 MiB card and the requests are those of test_bft_files.py (BIG.BIN, 20000 bytes), the page Ld helpers those of
test_bt_upload.py.
  R1 the SDIO interrupt delivered 300 cycles late: READ 8192 bytes of BIG.BIN (16 sectors and the FAT / directory
     reads): status 0, CRC-32 equal, the chunks equal the file, and no read taken on the hardware counters (STATUS 12
     unchanged).  v1.3.8: every CMD13 of the status polling cleared DATAEND before the handler read it.  D8b (F-1.45,
     sd/diskio.s sd_read_wait): no CMD13 reaches the card while it sends a block (emu/sdcard.py cmd13_in_data
     unchanged; F-1.44 polled during the block) and STATUS 116 (blocks without an end in 250 ms) stays 0.
  R2 one read stall (card fault read_stall 1): READ 8192 bytes at 4096: status 0, CRC-32 and chunks equal, the fault met,
     STATUS 56 (read stalls ended with CMD12) = 1, STATUS 2 (failed driver calls) unchanged; the registers of the stall
     (D3): SDIO_POWER on (3), DCTRL 0x9B (block 512, read, DMA, DPSM on), DLEN 512, STA without a data error flag,
     DMA2 channel 4 enabled; the CMD12 answer: SD error 0, RESPCMD 12, R1 state data; D8 (F-1.44, STATUS 108 .. 115,
     the first CMD13 after the stalled CMD17 answered with ERROR, card fault status_err): the OR of the polling's card
     statuses has state data and ERROR, the first one too, more than one answer, at least one failed poll, the
     sector = the stalled CMD17's address (block or byte address by the card's capacity).
  R3 the same sector stalls twice (read_stall 2, a READ of one sector's worth): the READ fails (status not 0), STATUS 2
     one more, STATUS 3 = 0x0101 (read, reason 1); then a READ without a fault works at once (the card was left in the
     transfer state).
  R4 no unmodelled access, no safety violation; the data EEPROM is unchanged.
  R5 (the card stays in the data state) a stall that CMD12 does not end (card faults read_stall 1, stop_ignored
     1): the READ fails, STATUS 3 = 0x0401 (read, reason 4: not back in the transfer state after CMD12; F-1.39 wrote
     0x0101), STATUS 66 / 67 = 0 / 12 (CMD12 answered), its R1 in state data.
  R6 (D5 / D5b, F-1.42: sd/diskio.s sd_pv_*, STATUS 70 .. 107) the supply watch: the sectors read so far counted in the
     read category of the Bluetooth state (PF15) at all three levels, no dip, none unwatched (the idle watch switched
     the PVD on before the first read); a READ with VDD 2.8 V at every CMD17: no dip at 2.7 V, every sector at
     2.9 / 3.1 V; after it no sector armed, EXTI line 16 clear and on only with an idle window open; a stalled sector with a dip: STATUS 106 with bit 14, its category and level; a DELETE with VDD 2.8 V at
     every CMD25: the writes counted in the write category the same way; 3.5 s without card access: at least two 1 s
     windows, no dip, nothing else counted; 4.5 s at 2.8 V: idle windows at 2.9 / 3.1 V all with a dip, none at 2.7 V.
  R8 (D6, F-1.43: sd/sdcard.s sd_read_block in ST's order) a READ: at every CMD17 DMAEN set, MASK 0x32A, DMA2
     channel 4 enabled with CNDTR 128 (F-1.42: DMAEN 0, MASK 0, CNDTR 0 of the last block); card read latency 0 and the
     CPU held 1 ms (hold_cpu: card and DMA go on) when the firmware reads CMD17's answer: READ status 0, data equal,
     STATUS 2 unchanged (F-1.42: the FIFO overruns before the DMA starts); a block with a CRC error, then a READ of
     correct data; a CMD17 the card refuses (fault read_refused): READ fails with STATUS 3 = 0x0501 (reason 5),
     STATUS 2 one more, interrupts masked, DMAEN 0 and DMA2 channel 4 off after it, the next READ correct.  D8b: no
     CMD13 reaches the card while it sends a block (cmd13_in_data unchanged over the first READ).
  R9 (D8b, F-1.45) the card sends a block completely and stays in the data state (card fault read_hang, as the meter's
     128 GB card on F-1.44): READ status 0, data equal, STATUS 56 one more (CMD12, sector read again), STATUS 116
     unchanged (the block's end flags came in time), the polling's OR state data without an error bit, STATUS 2
     unchanged.  R2 / R3 also check STATUS 116: one more per stalled block (read_stall sends nothing).
  R7 (last) an idle window open (EXTI IMR bit 16) with a pending dip at the auto power-off: STOP is reached and kept
     3 s, line 16 off and clear (brd/stop.s sd_pv_drop).
"""
import os
import sys
import zlib

sys.dont_write_bytecode = True
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(os.path.dirname(HERE), 'tools'))
sys.path.insert(0, os.path.dirname(HERE))

import test_backlight_timer as T  # noqa: E402
import test_bt_upload as U  # noqa: E402
import test_bft_files as F  # noqa: E402
import btft  # noqa: E402
import struct  # noqa: E402

IRQ_SDIO = 45
LATE_CYCLES = 300
ADDR_APO = 0x20000230                                # auto power-off countdown, seconds (test_apo_wake.py)


def dip_on_cmd(e, volts, cmds):
    """The PWR VDD falls to `volts` at every command in `cmds` (17 read, 25 write) and is back at 3.3 V at the next
    other command (the first CMD13 poll).  Returns the function that ends the hook (VDD 3.3 V, the card's command
    handler restored)."""
    card = e.sdcard
    orig = card._cmd

    def cmd(i, arg):
        e.pwr.set_vdd(volts if i in cmds else 3.3)
        return orig(i, arg)

    def stop():
        card._cmd = orig
        e.pwr.set_vdd(3.3)
    card._cmd = cmd
    return stop


def pv(link):
    """STATUS 70 .. 107 (D5 / D5b): 18 watched, 18 dipped (category c, level l at 3c + l), stall snapshot, not watched."""
    return [status(link, i) for i in range(70, 108)]


def pv_cat(v, c):
    """(watched, dipped) of category c (0 read, 2 write, 4 no card access; + 1 with the Bluetooth module on)."""
    return v[3 * c:3 * c + 3], v[18 + 3 * c:21 + 3 * c]


def pv_ram(e, mp):
    """STATUS 70 .. 105 straight from RAM (sd_pv_reads, sd_pv_dips: u16 each, the layout of STATUS 70..105): no link
    request between the read and the next step, so no 1 s window can close in between (a read over the link takes
    36 requests of at least 0.02 s each)."""
    out = []
    for name in ('sd_pv_reads', 'sd_pv_dips'):
        a = T.symbol(mp, name)
        out += [T.rd(e, a + 2 * k, 2) for k in range(18)]
    return out


def pv_diff(a, b):
    return [b[i] - a[i] for i in range(36)]


def status(link, idx):
    a = link.send(btft.status_packet(idx), timeout=3.0)
    return a[2] if a is not None and a[1] == 0 else None


def late_sdio_irq(e, cycles):
    """Hold back IRQ45 by `cycles` (latched as the NVIC does); returns the list that counts the deferred requests."""
    m = e.m
    nv = m.nvic
    orig = nv.irq
    held = []

    def irq(n):
        if n == IRQ_SDIO:
            held.append(1)
            m.schedule(cycles, lambda: orig(IRQ_SDIO))
        else:
            orig(n)
    nv.irq = irq
    return held


def hold_cpu(m, cycles):
    """The CPU is held `cycles` core cycles (no instruction runs) while the peripherals and the DMA go on: the clock is
    moved to each event due within the hold and the event is run there, as the core's WFI sleep does (emu/core.py
    _sleep).  Moving the clock in one step (m._charge) would leave every card word of the hold overdue and run them
    all before the DMA service, which m.schedule places after the moved clock: a FIFO overrun the chip does not have,
    since the DMA is a bus master of its own beside the core (RM0038 Rev 15 p. 45, "DMA bus" / "Bus matrix") and is not
    held with the CPU."""
    end = m.cycles - m._prepay + cycles
    while m.events and m.events[0][0] <= end:
        m._charge(max(0, m.events[0][0] - (m.cycles - m._prepay)))
        m._run_events()
    m._charge(max(0, end - (m.cycles - m._prepay)))


def run_tests(image):
    card, expect = F.build_card()
    big = [x for x in expect if x[0] == 'BIG.BIN'][0][4]
    e, link = U.open_page(image, card)
    eeprom0 = bytes(e.m.eeprom)
    f = F.Files(link)

    print('R1 the SDIO interrupt %d cycles late' % LATE_CYCLES)
    held = late_sdio_irq(e, LATE_CYCLES)
    recov0, fails0 = status(link, 12), status(link, 2)
    rw0, cd0 = status(link, 116), e.sdcard.cmd13_in_data
    a = f.read('BIG.BIN', 0, 8192)
    cd1 = e.sdcard.cmd13_in_data
    T.check('D8b: no CMD13 while the card sent a block (cmd13_in_data %d -> %d)' % (cd0, cd1), cd1 == cd0)
    T.check('READ 8192 bytes: status 0, 8192 read, CRC-32 equal',
            F.status_of(a) == 0 and btft.parse_read(a) == (8192, zlib.crc32(big[:8192])), repr(a))
    got = f.read_chunks(8192)
    T.check('the chunks equal the file', got == big[:8192], 'len %s' % (None if got is None else len(got)))
    recov1 = status(link, 12)
    T.check('the SDIO interrupt was held back (%d times)' % len(held), len(held) > 0)
    T.check('no read taken on the hardware counters (STATUS 12 %s -> %s)' % (recov0, recov1),
            recov0 is not None and recov1 == recov0)
    T.check('no failed driver call (STATUS 2 %s -> %s)' % (fails0, status(link, 2)), status(link, 2) == fails0)
    rw1 = status(link, 116)
    T.check('D8b: STATUS 116 (blocks without an end in 250 ms) %s -> %s, 0' % (rw0, rw1), rw0 == 0 and rw1 == 0)

    print('R2 one read stall')
    e.sdcard.faults['read_stall'] = 1
    stops0 = status(link, 56)
    rw0 = status(link, 116)
    card2, orig_cmd2, stalled = e.sdcard, e.sdcard._cmd, []

    def cmd2(i, arg):                                # D8: the CMD17 that will stall: its address, and one CMD13
        if i == 17 and card2.faults['read_stall'] > 0 and not stalled:   # answer with ERROR right after it
            stalled.append(arg)
            card2.faults['status_err'] = 1
        return orig_cmd2(i, arg)
    card2._cmd = cmd2
    try:
        a = f.read('BIG.BIN', 4096, 8192)
    finally:
        card2._cmd = orig_cmd2
    T.check('READ 8192 bytes at 4096: status 0, CRC-32 equal',
            F.status_of(a) == 0 and btft.parse_read(a) == (8192, zlib.crc32(big[4096:12288])), repr(a))
    got = f.read_chunks(8192)
    T.check('the chunks equal the file', got == big[4096:12288], 'len %s' % (None if got is None else len(got)))
    T.check('the stall fault was met', e.sdcard.faults['read_stall'] == 0, 'left %d' % e.sdcard.faults['read_stall'])
    stops1 = status(link, 56)
    T.check('STATUS 56 read stalls ended with CMD12: %s -> %s' % (stops0, stops1), stops0 == 0 and stops1 == 1)
    regs = [status(link, i) for i in range(57, 70)]
    T.check('STATUS 57 .. 69 answered', None not in regs, repr(regs))
    if None not in regs:
        print('    ' + btft.explain_stall(regs))
        r1 = regs[11] | regs[12] << 16
        T.check('stall: SDIO_POWER 3, DCTRL 0x9B, DLEN 512, no data error flag in STA, DMA2 ch4 enabled',
                regs[0] & 3 == 3 and regs[2] == 0x9B and regs[3] == 512 and regs[4] & 0x23A == 0 and regs[8] & 1 == 1,
                repr(regs[:9]))
        T.check('CMD12: SD error 0, RESPCMD 12, R1 state data (5)', regs[9] == 0 and regs[10] == 12 and r1 >> 9 & 0xF == 5,
                repr(regs[9:]))
    c13 = [status(link, i) for i in range(108, 116)]
    T.check('STATUS 108 .. 115 answered (D8)', None not in c13, repr(c13))
    if None not in c13:
        print('    ' + btft.explain_c13(c13))
        por, first, sector = c13[0] | c13[1] << 16, c13[2] | c13[3] << 16, c13[6] | c13[7] << 16
        hc = bool(card2.init_wanted_hcs)
        T.check('the CMD13 polling: OR with state data (5) and ERROR (bit 19), first answer state data with ERROR,'
                ' answers %d > 1, failed polls %d >= 1' % (c13[4], c13[5]),
                por >> 9 & 0xF == 5 and por >> 19 & 1 and first >> 9 & 0xF == 5 and first >> 19 & 1
                and c13[4] > 1 and c13[5] >= 1, '0x%08X 0x%08X' % (por, first))
        T.check('the sector %d is the stalled CMD17\'s address %s (%s)' % (sector, stalled, 'block' if hc else 'byte'),
                len(stalled) == 1 and (sector == stalled[0] if hc else sector * 512 == stalled[0]))
        T.check('the fault status_err was met', card2.faults['status_err'] == 0, repr(card2.faults))
    T.check('no failed driver call (STATUS 2 %s)' % status(link, 2), status(link, 2) == fails0)
    rw1 = status(link, 116)
    T.check('D8b: the stalled block counted in STATUS 116 (%s -> %s)' % (rw0, rw1),
            rw0 is not None and rw1 is not None and rw1 >= rw0 + 1)

    print('R3 the same sector stalls twice')
    e.sdcard.faults['read_stall'] = 2
    rw0 = status(link, 116)
    a = f.read('BIG.BIN', 0, 512)
    T.check('READ fails (status %s)' % F.status_of(a), F.status_of(a) not in (None, 0), repr(a))
    T.check('both stalls met', e.sdcard.faults['read_stall'] == 0, 'left %d' % e.sdcard.faults['read_stall'])
    fails2 = status(link, 2)
    T.check('STATUS 2 one more (%s -> %s)' % (fails0, fails2), fails0 is not None and fails2 == fails0 + 1)
    T.check('STATUS 3 = 0x0101 (read, the sector stalled twice): 0x%04X' % (status(link, 3) or 0), status(link, 3) == 0x0101)
    rw1 = status(link, 116)
    T.check('D8b: both stalled blocks counted in STATUS 116 (%s -> %s)' % (rw0, rw1),
            rw0 is not None and rw1 is not None and rw1 >= rw0 + 2)
    a = f.read('BIG.BIN', 0, 8192)
    T.check('the next READ works at once: status 0, CRC-32 equal',
            F.status_of(a) == 0 and btft.parse_read(a) == (8192, zlib.crc32(big[:8192])), repr(a))

    print('R6 supply dips during card reads, card writes and without card access (D5 / D5b, F-1.42)')
    bt = e.gpio['F'].odr >> 15 & 1                   # PF15 BT_CTL: the Bluetooth module supply (link 2 open: on)
    print('    PF15 (Bluetooth module supply) %d' % bt)
    base = pv(link)
    T.check('STATUS 70 .. 107 answered', None not in base, repr(base))
    if None not in base:
        print('    ' + btft.explain_dips(base))
        w, _ = pv_cat(base, bt)
        T.check('sectors read so far counted at all three levels in category %d, no dip anywhere: %r' % (bt, w),
                min(w) > 0 and sum(base[18:36]) == 0)
        T.check('no sector unwatched (%d): the idle watch switched the PVD on before the first card read (idle windows'
                ' before it: %d)' % (base[37], sum(base[12:18])), base[37] == 0 and sum(base[12:18]) > 0)
    stop = dip_on_cmd(e, 2.8, (17,))                 # between the 2.7 V and the 2.9 V level
    a = f.read('BIG.BIN', 0, 8192)
    stop()
    T.check('READ 8192 bytes with a dip at every sector: status 0, CRC-32 equal',
            F.status_of(a) == 0 and btft.parse_read(a) == (8192, zlib.crc32(big[:8192])), repr(a))
    after = pv(link)
    if None not in after and None not in base:
        d = pv_diff(base, after)
        w, dd = pv_cat(d, bt)
        T.check('read sectors at every level (%r)' % w, min(w) > 0)
        T.check('read dips: none at 2.7 V, every sector at 2.9 V and 3.1 V (reads %r, dips %r)' % (w, dd),
                dd[0] == 0 and dd[1] == w[1] and dd[2] == w[2])
        T.check('nothing counted in the read category of the other Bluetooth state', pv_cat(d, 1 - bt) == ([0] * 3, [0] * 3))
    mp = os.path.join(os.path.dirname(os.path.abspath(image)), '121gw.map')
    st, ist = T.rd(e, T.symbol(mp, 'sd_pv_st')), T.rd(e, T.symbol(mp, 'sd_pv_ist'))
    T.check('after the reads no sector armed, EXTI line 16 pending bit clear, its interrupt line on only with an idle'
            ' window open', st == 0 and not (e.exti.pr >> 16 & 1) and (e.exti.imr >> 16 & 1) == (1 if ist == 2 else 0),
            'sd_pv_st %d sd_pv_ist %d IMR 0x%X PR 0x%X' % (st, ist, e.exti.imr, e.exti.pr))
    e.sdcard.faults['read_stall'] = 1
    stop = dip_on_cmd(e, 2.8, (17,))
    a = f.read('BIG.BIN', 0, 512)
    stop()
    T.check('a stalled sector with a dip, read again: status 0', F.status_of(a) == 0, repr(a))
    snap = status(link, 106)
    T.check('STATUS 106 holds the stalled sector (bit 14 set, category %d, level %s, dip bit = level above 2.7 V): 0x%04X'
            % (bt, None if snap is None else snap & 3, snap or 0),
            snap is not None and snap >> 14 & 1 == 1 and (snap >> 8 & 1) == (1 if snap & 3 else 0)
            and snap >> 2 & 7 == bt and snap >> 15 == 0)
    w0 = pv(link)
    stop = dip_on_cmd(e, 2.8, (25,))
    a = f.ask(btft.delete_packet, 'SMALL.TXT')
    stop()
    T.check('DELETE SMALL.TXT (card writes) with a dip at every write: status 0', F.status_of(a) == 0, repr(a))
    w1 = pv(link)
    if None not in w0 and None not in w1:
        d = pv_diff(w0, w1)
        w, dd = pv_cat(d, 2 + bt)
        T.check('written sectors counted in category %d (%r)' % (2 + bt, w), sum(w) > 0)
        T.check('write dips: none at 2.7 V, every sector at 2.9 V and 3.1 V (writes %r, dips %r)' % (w, dd),
                dd[0] == 0 and dd[1] == w[1] and dd[2] == w[2])
        T.check('nothing counted in the write category of the other Bluetooth state', pv_cat(d, 3 - bt) == ([0] * 3, [0] * 3))
    i0 = pv(link)
    e.advance(3.5)
    i1 = pv(link)
    if None not in i0 and None not in i1:
        d = pv_diff(i0, i1)
        w, dd = pv_cat(d, 4 + bt)
        T.check('3.5 s without card access: at least 2 windows of 1 s in category %d, none with a dip (%r, %r)'
                % (4 + bt, w, dd), sum(w) >= 2 and sum(dd) == 0)
        T.check('nothing counted in reads, writes or the other idle category', sum(d[0:12]) == 0 and sum(d[18:30]) == 0
                and pv_cat(d, 5 - bt) == ([0] * 3, [0] * 3), repr(d))
    mp = os.path.join(os.path.dirname(os.path.abspath(image)), '121gw.map')
    j0 = pv_ram(e, mp)                           # from RAM, the voltage set at once after it (race of run 51412474446)
    e.pwr.set_vdd(2.8)
    e.advance(4.5)
    j1r = pv_ram(e, mp)
    e.pwr.set_vdd(3.3)
    j1 = pv(link)
    if None not in j1:
        d = pv_diff(j0, j1r)
        w, dd = pv_cat(d, 4 + bt)
        print('    ' + btft.explain_dips(j1))
        T.check('4.5 s at 2.8 V without card access: windows at 2.9 / 3.1 V all with a dip, none at 2.7 V (%r, %r)'
                % (w, dd), sum(w) >= 3 and w[1] + w[2] > 0 and dd[0] == 0 and dd[1] == w[1] and dd[2] == w[2])

    print('R4 model and EEPROM')
    s = e.snapshot()
    T.check('no unmodelled access, no safety violation', s['unmodelled'] == 0 and not s['safety'])
    T.check('data EEPROM unchanged', bytes(e.m.eeprom) == eeprom0)

    print('R5 a stall that CMD12 does not end')
    e.sdcard.faults['read_stall'] = 1
    e.sdcard.faults['stop_ignored'] = 1
    a = f.read('BIG.BIN', 0, 512)
    T.check('READ fails (status %s)' % F.status_of(a), F.status_of(a) not in (None, 0), repr(a))
    T.check('both faults met', e.sdcard.faults['read_stall'] == 0 and e.sdcard.faults['stop_ignored'] == 0,
            repr(e.sdcard.faults))
    st3 = status(link, 3)
    T.check('STATUS 3 = 0x0401 (read, not back in the transfer state after CMD12): %r' % st3, st3 == 0x0401)
    regs = [status(link, i) for i in range(66, 70)]
    T.check('CMD12 answered: SD error 0, RESPCMD 12, R1 state data', regs[:2] == [0, 12] and None not in regs
            and (regs[2] | regs[3] << 16) >> 9 & 0xF == 5, repr(regs))

    print("R8 card reads in ST's order (D6, F-1.43: sd/sdcard.s sd_read_block)")
    card, sdio, ch4 = e.sdcard, e.sdio, e.dma2.ch[3]
    orig_cmd, orig_read = card._cmd, sdio.read
    seen, hold = [], {'armed': False, 'left': 0, 'done': 0}

    def cmd(i, arg):
        if i == 17:                                  # the CMD17 token has reached the card: the host's state now
            seen.append((sdio.dctrl & 8, sdio.mask & 0x32A, ch4.ccr & 1, ch4.cndtr))
            hold['armed'] = hold['left'] > 0
        return orig_cmd(i, arg)

    def read(off, size):
        v = orig_read(off, size)
        if off == 0x14 and hold['armed']:            # the firmware reads CMD17's answer (SDIO_RESP1): the CPU is
            hold['armed'] = False                    # held 1 ms (time passes, no instruction runs) while the card,
            hold['left'] -= 1                        # with read latency 0, sends its block
            hold['done'] += 1
            hold_cpu(e.m, int(e.m.cycles_per_us() * 1000))
        return v
    card._cmd, sdio.read = cmd, read
    try:
        cd0 = card.cmd13_in_data
        a = f.read('BIG.BIN', 0, 8192)
        T.check('READ 8192 bytes: status 0, CRC-32 equal',
                F.status_of(a) == 0 and btft.parse_read(a) == (8192, zlib.crc32(big[:8192])), repr(a))
        T.check('D8b: no CMD13 while the card sent a block (cmd13_in_data %d -> %d)' % (cd0, card.cmd13_in_data),
                card.cmd13_in_data == cd0)
        T.check('at every CMD17 (%d): DMAEN, MASK 0x32A, DMA2 channel 4 enabled with CNDTR 128' % len(seen),
                len(seen) > 0 and all(s == (8, 0x32A, 1, 128) for s in seen), repr(sorted(set(seen))))
        lat0, fails0 = card.read_latency_us, status(link, 2)
        card.read_latency_us = 0.0
        hold['left'] = 1
        a = f.read('BIG.BIN', 8192, 4096)
        card.read_latency_us = lat0
        T.check('read latency 0, the CPU held 1 ms at the answer of one CMD17 (%d): READ status 0, CRC-32 equal'
                % hold['done'], hold['done'] == 1 and F.status_of(a) == 0
                and btft.parse_read(a) == (4096, zlib.crc32(big[8192:12288])), repr(a))
        got = f.read_chunks(4096)
        T.check('the chunks equal the file', got == big[8192:12288], 'len %s' % (None if got is None else len(got)))
        T.check('no failed driver call (STATUS 2 %s -> %s)' % (fails0, status(link, 2)), status(link, 2) == fails0)
        card.faults['read_crc'] = 1
        a = f.read('BIG.BIN', 0, 512)
        T.check('a block with a CRC error met (READ status %s)' % F.status_of(a), card.faults['read_crc'] == 0,
                repr(card.faults))
        a = f.read('BIG.BIN', 0, 8192)
        T.check('the next READ: status 0, CRC-32 equal (no word of the errored block in it)',
                F.status_of(a) == 0 and btft.parse_read(a) == (8192, zlib.crc32(big[:8192])), repr(a))
        got = f.read_chunks(8192)
        T.check('the chunks equal the file', got == big[:8192], 'len %s' % (None if got is None else len(got)))
        fails0 = status(link, 2)
        card.faults['read_refused'] = 1                  # the card answers one CMD17 with ADDRESS_OUT_OF_RANGE
        a = f.read('BIG.BIN', 0, 512)
        st3 = status(link, 3)
        T.check('CMD17 refused by the card: READ fails, STATUS 3 = 0x0501 (read, reason 5): READ status %s, 0x%04X'
                % (F.status_of(a), st3 or 0), card.faults['read_refused'] == 0 and F.status_of(a) not in (None, 0)
                and st3 == 0x0501, repr(a))
        T.check('STATUS 2 one more (%s -> %s)' % (fails0, status(link, 2)), status(link, 2) == fails0 + 1)
        T.check('after it the SDIO interrupts masked, DMAEN 0, DMA2 channel 4 off (MASK 0x%X, DCTRL 0x%X, CCR 0x%X)'
                % (sdio.mask, sdio.dctrl, ch4.ccr), not sdio.mask & 0x32A and not sdio.dctrl & 8 and not ch4.ccr & 1)
        a = f.read('BIG.BIN', 0, 8192)
        T.check('the next READ: status 0, CRC-32 equal',
                F.status_of(a) == 0 and btft.parse_read(a) == (8192, zlib.crc32(big[:8192])), repr(a))
    finally:
        card._cmd, sdio.read = orig_cmd, orig_read

    print('R9 the card sends the block and stays in the data state (D8b, card fault read_hang)')
    stops0, rw0, fails0 = status(link, 56), status(link, 116), status(link, 2)
    card.faults['read_hang'] = 1
    a = f.read('BIG.BIN', 0, 8192)
    T.check('READ 8192 bytes: status 0, CRC-32 equal',
            F.status_of(a) == 0 and btft.parse_read(a) == (8192, zlib.crc32(big[:8192])), repr(a))
    got = f.read_chunks(8192)
    T.check('the chunks equal the file', got == big[:8192], 'len %s' % (None if got is None else len(got)))
    T.check('the fault read_hang was met', card.faults['read_hang'] == 0, repr(card.faults))
    stops1, rw1 = status(link, 56), status(link, 116)
    T.check('ended with CMD12 and read again: STATUS 56 %s -> %s' % (stops0, stops1),
            stops0 is not None and stops1 == stops0 + 1)
    T.check('the block ended in time (its end flags seen): STATUS 116 %s -> %s unchanged' % (rw0, rw1), rw1 == rw0)
    c13 = [status(link, i) for i in range(108, 116)]
    if None not in c13:
        print('    ' + btft.explain_c13(c13))
    por = (c13[0] | c13[1] << 16) if None not in c13[:2] else None
    T.check('the polling saw state data without an error bit (bits 31..19 clear) (0x%08X)' % (por or 0),
            por is not None and por >> 9 & 0xF == 5 and por >> 19 == 0, repr(c13))
    T.check('no failed driver call (STATUS 2 %s -> %s)' % (fails0, status(link, 2)), status(link, 2) == fails0)

    print('R7 STOP is not ended by EXTI line 16 left armed with its pending bit (D5 / D5b: brd/stop.s sd_pv_drop)')
    for _ in range(30):                              # an idle window open (sd_pv_idle): its line 16 is on
        if e.exti.imr >> 16 & 1:
            break
        e.advance(0.1)
    T.check('an idle window is open (EXTI IMR bit 16 set)', e.exti.imr >> 16 & 1 == 1, 'IMR 0x%X' % e.exti.imr)
    e.exti.pr |= 1 << 16                             # a dip latched in the open window
    e.m.uc.mem_write(ADDR_APO, struct.pack('<H', 3))
    e.advance(9.0)
    T.check('auto power-off reached STOP (MSI range 0)', e.m.rcc.msirange == 0, 'MSIRANGE %d' % e.m.rcc.msirange)
    e.advance(3.0)
    T.check('still in STOP 3 s later', e.m.rcc.msirange == 0, 'MSIRANGE %d' % e.m.rcc.msirange)
    T.check('EXTI line 16 off and its pending bit clear in STOP', not (e.exti.imr >> 16 & 1) and not (e.exti.pr >> 16 & 1),
            'IMR 0x%X PR 0x%X' % (e.exti.imr, e.exti.pr))


def main(argv):
    image = argv[0] if argv else os.path.join(T.ROOT, 'firmware', 'build', 'EEVBlog.bin')
    run_tests(image)
    print('RESULT', ('FAIL: ' + ', '.join(T.fails)) if T.fails else 'ALL PASS', flush=True)
    return 1 if T.fails else 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))

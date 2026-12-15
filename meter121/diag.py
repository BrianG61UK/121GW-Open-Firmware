"""Diagnosis values of the file transfer (STATUS requests, type 5, ble/bft.s bft_diag_tab) and their readable text.

The meter answers a STATUS request with one value in the "next" field of the answer, in any state of the page Ld
(ble/bft.s .Lpk_status).  The index range of the firmware (bft.s BFT_DIAG_N): 0..20 up to F-1.10, 0..25 from F-1.11 (the write
wait, IMP-40), 0..39 from F-1.12 (the first write timeout), 0..48 from F-1.15 (the extended link diagnosis, read by
app.py xdiag_collect), 0..55 from F-1.17 (the clock measurement), 0..56 from F-1.39 (56: card read stalls ended with
CMD12, STALL_INDEX), 0..69 from F-1.40 (57..69: the registers of the last read stall, REGS_INDEX), 0..107 from F-1.42 (70..107: supply
dips during card reads, writes and idle time, DIPS_INDEX), 0..115 from F-1.44 (108..115: the CMD13 polling of the last read
stall, C13_INDEX), 0..116 from F-1.45 (116: read blocks whose end did not come within 250 ms, RWAIT_INDEX); this module
handles 0..25, 56, 57..69, 70..107, 108..115 and 116.  The values (bft.s comment above bft_diag_tab): 0 failed card sessions of the
transfer, 1 last card failure (step << 8 | FatFs result), 2 failed disk_read / disk_write calls since power-on, 3 their op
(low byte) and reason (high byte), 4 SDIO_STA, 5 sd_transfer_error, 6 sd_wait_write result, 7 end flags (transfer end << 1
| DMA end), 8 DMA2 channel 4 flags, 9 CNDTR, 10 SDIO_DCOUNT, 11 SDIO_STA high half, 12 reads taken on the hardware
counters, 13 / 14 low / high half of the card status of the last CMD13 answer before the failure, 15 10 ms ticks of the
failed status polling, 16 failed card start-ups since power-on, 17 the sd_init error code of the last one, 18 SCR reads
since power-on, 19 / 20 of these the reads whose polling loop had read no word / one word when the block end was seen,
21 the write wait that last ran out, 22 its length in 10 ms ticks, 23 the last ACMD22 answer, 24 blocks ACMD22 confirmed,
25 blocks written again (F-1.11 on).

explain() is a copy of explain_diag / card_diag of the firmware repository's emulator/tools/btft.py (this program does
not depend on that repository).
"""
COUNT = 26                                         # STATUS 0..25: the values this module explains (firmware F-1.11 on)
BASE_COUNT = 21                                    # STATUS 0..20: what every firmware with the transfer answers (before F-1.11 it refuses the rest)
CARD_STEP = {1: 'open', 2: 'seek', 3: 'write', 4: 'short write (card full?)', 5: 'close', 6: 'read back'}


def card_diag(v):
    """Value 1: failed step << 8 | FatFs result of that step."""
    return 'step %s, FatFs result %d' % (CARD_STEP.get(v >> 8, v >> 8), v & 0xFF)


STALL_INDEX = 56                                   # STATUS 56 (F-1.39): card read stalls ended with CMD12 (sd/diskio.s, D1)
REGS_INDEX = 57                                    # STATUS 57..69 (F-1.40): the last read stall (sd/diskio.s sd_dg_stall_regs, D3)
REGS_COUNT = 13
DIPS_INDEX = 70                                    # STATUS 70..107 (F-1.42): supply dips (sd/diskio.s sd_pv_*, D5 / D5b)
DIPS_COUNT = 38
C13_INDEX = 108                                    # STATUS 108..115 (F-1.44): the CMD13 polling of the last read stall (D8)
C13_COUNT = 8
RWAIT_INDEX = 116                                  # STATUS 116 (F-1.45): read blocks without an end within 250 ms (D8b)
LEVELS = ('2.7', '2.9', '3.1')                     # PVD levels PLS 100 / 101 / 110 (RM0038 5.4.1), volts


def explain(values, stalls=None, regs=None, dips=None, c13=None, rwait=None):
    """Readable text for the STATUS values (0..6 at least; 7..25 add detail when present); `stalls` is STATUS 56 of
    F-1.39 and newer (the end-wait values 7..11 then hold the state of the last end-wait timeout or read stall); `regs`
    is STATUS 57..69 of F-1.40 and newer (explain_stall); `dips` is STATUS 70..107 of F-1.42 and newer (explain_dips);
    `c13` is STATUS 108..115 of F-1.44 and newer (explain_c13); `rwait` is STATUS 116 of F-1.45 and newer."""
    op, reason = values[3] & 0xFF, values[3] >> 8
    why = {(1, 1): 'read: card did not return to the transfer state (F-1.39 on: the same sector stalled twice)', (1, 2): 'read: SDIO error flag',
           (1, 4): 'read: card did not return to the transfer state after the CMD12 of a stall',
           (1, 5): 'read: the card refused the read command (error answer to CMD16 / CMD17, F-1.43 on)',
           (1, 3): 'read: data end / DMA end not seen in time', (2, 1): 'write: card did not return to the transfer state',
           (2, 2): 'write: the end-of-write wait ran out of polls (or CMD12 failed)', (2, 3): 'write: SDIO error code'}
    sta = values[4]
    flags = [n for b, n in ((1, 'DCRCFAIL'), (3, 'DTIMEOUT'), (4, 'TXUNDERR'), (5, 'RXOVERR'), (9, 'STBITERR')) if sta >> b & 1]
    text = ('%d failed card sessions in this transfer, last card failure %s; driver: %d failed calls since power-on, last %s,'
            ' SDIO_STA 0x%04X %s, transfer error %d, wait result %d'
            % (values[0], card_diag(values[1]), values[2], why.get((op, reason), 'op %d reason %d' % (op, reason)), sta,
               flags, values[5], values[6]))
    if len(values) >= 13:
        f = values[7]
        text += ('; at the last end-wait timeout: data end flag %d, DMA end flag %d, DMA ch4 flags 0x%X, DMA words left %d,'
                 ' SDIO bytes left %d, SDIO_STA high 0x%04X; %d reads taken on the hardware counters'
                 % (f >> 1 & 1, f & 1, values[8], values[9], values[10], values[11], values[12]))
    if len(values) >= 16:
        r1 = values[13] | values[14] << 16
        states = ('idle', 'ready', 'ident', 'stby', 'tran', 'data', 'rcv', 'prg', 'dis')
        if r1 == 0xFFFFFFFF:
            card = 'no CMD13 answer'
        else:
            st = r1 >> 9 & 0xF
            errs = [n for b, n in ((31, 'OUT_OF_RANGE'), (30, 'ADDRESS_ERROR'), (29, 'BLOCK_LEN_ERROR'),
                                   (28, 'ERASE_SEQ_ERROR'), (27, 'ERASE_PARAM'), (26, 'WP_VIOLATION'), (23, 'COM_CRC_ERROR'),
                                   (22, 'ILLEGAL_COMMAND'), (21, 'CARD_ECC_FAILED'), (20, 'CC_ERROR'), (19, 'ERROR'),
                                   (8, 'READY_FOR_DATA')) if r1 >> b & 1]
            card = 'card status 0x%08X: state %s %s' % (r1, states[st] if st < len(states) else st, errs)
        text += '; last CMD13 before the failure: %s; the polling lasted %d ticks of 10 ms' % (card, values[15])
    if len(values) >= 18:
        text += '; %d failed card start-ups since power-on, last sd_init error %d' % (values[16], values[17])
    if len(values) >= 21:
        text += ('; %d SCR reads since power-on, %d of them with no word and %d with one word read before the block end'
                 % (values[18], values[19], values[20]))
    if len(values) >= 26:
        phase = {0: 'none', 1: 'wait 1 (DMA / transfer end)', 2: "wait 2 (the card's busy)"}.get(values[21], values[21])
        a22 = values[23]
        ans = 'none' if not a22 & 0x8000 else 'SD error %d, %d block(s) written' % (a22 >> 8 & 0x7F, a22 & 0xFF)
        text += ('; last write wait that ran out: %s after %d ticks of 10 ms (the end-wait values above are from that moment);'
                 ' last ACMD22 answer: %s; %d late block(s) confirmed, %d block(s) written again'
                 % (phase, values[22], ans, values[24], values[25]))
    if stalls is not None:
        text += '; %d read stall(s) ended with CMD12 and the sector read again' % stalls
    if regs is not None and len(regs) >= REGS_COUNT:
        text += '; ' + explain_stall(regs)
    if dips is not None and len(dips) >= DIPS_COUNT:
        text += '; ' + explain_dips(dips)
    if c13 is not None and len(c13) >= C13_COUNT:
        text += '; ' + explain_c13(c13)
    if rwait is not None:
        text += '; %d read block(s) whose end did not come within 250 ms of the read command' % rwait
    return text


CARD_STATES = ('idle', 'ready', 'ident', 'stby', 'tran', 'data', 'rcv', 'prg', 'dis')
CARD_STATUS_BITS = ((31, 'OUT_OF_RANGE'), (30, 'ADDRESS_ERROR'), (29, 'BLOCK_LEN_ERROR'), (28, 'ERASE_SEQ_ERROR'),
                    (27, 'ERASE_PARAM'), (26, 'WP_VIOLATION'), (25, 'CARD_IS_LOCKED'), (24, 'LOCK_UNLOCK_FAILED'),
                    (23, 'COM_CRC_ERROR'), (22, 'ILLEGAL_COMMAND'), (21, 'CARD_ECC_FAILED'), (20, 'CC_ERROR'),
                    (19, 'ERROR'), (16, 'CSD_OVERWRITE'), (15, 'WP_ERASE_SKIP'), (14, 'CARD_ECC_DISABLED'),
                    (13, 'ERASE_RESET'), (8, 'READY_FOR_DATA'), (6, 'FX_EVENT'), (5, 'APP_CMD'),
                    (3, 'AKE_SEQ_ERROR'))       # PLS 6.00 4.10.1 Table 4-42


def card_status_text(s):
    """A card status word (R1): its CURRENT_STATE (bits 12:9) and every set bit by its PLS 6.00 Table 4-42 name (a copy
    of card_status_text of emulator/tools/btft.py)."""
    st = s >> 9 & 0xF
    return '0x%08X (state %s, %s)' % (s, CARD_STATES[st] if st < len(CARD_STATES) else st,
                                      ' '.join(n for b, n in CARD_STATUS_BITS if s >> b & 1) or 'no bit set')


def explain_c13(c):
    """Readable text for STATUS 108..115 (F-1.44, D8): of the CMD13 polling of the last stalled sector, 108 / 109 the OR
    of the card statuses, 110 / 111 the first of them, 112 polls with a CMD13 answer in the registers, 113 polls whose
    CMD13 failed (no answer, CRC, index or an error bit), 114 / 115 the sector (a copy of explain_c13 of
    emulator/tools/btft.py)."""
    if not (c[4] or c[5] or c[6] or c[7]):
        return 'CMD13 polling at the last read stall: none recorded'
    return ('CMD13 polling at the last read stall: sector %d, %d poll(s) with an answer, %d failed; OR of the card '
            'statuses %s; first %s' % (c[6] | c[7] << 16, c[4], c[5], card_status_text(c[0] | c[1] << 16),
                                       card_status_text(c[2] | c[3] << 16)))


CATEGORIES = ('card read, Bluetooth off', 'card read, Bluetooth on', 'card write, Bluetooth off',
              'card write, Bluetooth on', 'no card access (1 s windows), Bluetooth off',
              'no card access (1 s windows), Bluetooth on')   # sd/diskio.s D5b categories 0..5 (Bluetooth = PF15)


def explain_dips(d):
    """Readable text for STATUS 70..107 (F-1.42): since the meter's last reset, per category c (CATEGORIES) and PVD
    level l, 70 + 3c + l sectors or windows watched and 88 + 3c + l of them with a dip below the level; 106 the last
    stalled sector (level bits 1:0, category 4:2, dip 8, PVDO at its end 9, not watched 15, bit 14 set; 0 none); 107
    sectors not watched (a copy of explain_dips of emulator/tools/btft.py)."""
    parts = []
    for c, name in enumerate(CATEGORIES):
        watched, dipped = d[3 * c:3 * c + 3], d[18 + 3 * c:21 + 3 * c]
        if any(watched):
            parts.append('%s: %s' % (name, ', '.join('%s V %d of %d' % (LEVELS[l], dipped[l], watched[l])
                                                      for l in range(3))))
    snap = d[36]
    if not snap >> 14 & 1:
        last = 'no read stall since the reset'
    elif snap >> 15 & 1:
        last = 'the last stalled sector was not watched'
    else:
        cat = snap >> 2 & 7
        last = ('the last stalled sector (%s) was watched at %s V: %s, supply %s the level at its end'
                % (CATEGORIES[cat] if cat < len(CATEGORIES) else cat,
                   LEVELS[snap & 3] if snap & 3 < 3 else snap & 3, 'with a dip' if snap >> 8 & 1 else 'no dip',
                   'below' if snap >> 9 & 1 else 'above'))
    return ('supply dips since the reset (with a dip of those watched): %s; %s; %d sector(s) not watched'
            % ('; '.join(parts) or 'nothing watched yet', last, d[37]))


def explain_stall(r):
    """Readable text for STATUS 57..69 (F-1.40): the SDIO and DMA registers at the last read stall, before the abort,
    and the answer to the CMD12 that ended it (a copy of explain_stall of emulator/tools/btft.py)."""
    power, clkcr, dctrl, dlen, sta, fifocnt, mask, dtimhi, ccr, c12err, respcmd = r[:11]
    r1 = r[11] | r[12] << 16
    states = ('idle', 'ready', 'ident', 'stby', 'tran', 'data', 'rcv', 'prg', 'dis')
    st = r1 >> 9 & 0xF
    sta_bits = [n for b, n in ((1, 'DCRCFAIL'), (3, 'DTIMEOUT'), (5, 'RXOVERR'), (8, 'DATAEND'), (9, 'STBITERR'),
                               (10, 'DBCKEND'), (11, 'CMDACT'), (13, 'RXACT')) if sta >> b & 1]
    return ('at the last read stall: SDIO_POWER %d, CLKCR 0x%04X (CLKDIV %d, bus %s), DCTRL 0x%04X (DTEN %d, DMAEN %d),'
            ' DLEN %d, STA 0x%04X %s, FIFOCNT %d, MASK 0x%04X, DTIMER high 0x%04X, DMA2 ch4 CCR 0x%04X (EN %d);'
            ' CMD12: SD error %d, RESPCMD %d, R1 0x%08X (state %s)'
            % (power & 3, clkcr, clkcr & 0xFF, ('1 bit', '4 bit', '8 bit', 'reserved')[clkcr >> 11 & 3], dctrl, dctrl & 1,
               dctrl >> 3 & 1, dlen, sta, sta_bits, fifocnt, mask, dtimhi, ccr, ccr & 1, c12err, respcmd, r1,
               states[st] if st < len(states) else st))

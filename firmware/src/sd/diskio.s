@ diskio.s - SD module: the disk layer that FatFs calls, the card bring-up and the card power-off (DESIGN.md 6.23, W8)
@
@ The routines disk_initialize, disk_status, disk_read, disk_write, disk_ioctl and get_fattime are the FatFs low-level
@ interface (diskio) of drive 0, the SD card.  Sector size is 512 bytes; read and write address the card by byte address
@ (sector * 512, the SDHC conversion to block numbers is done by sd_read_block and sd_write_blocks).  Every transfer is
@ followed by polling the card state with CMD13 (sd_get_status) up to SD_STATUS_POLLS times (v2.05 20000, IMP-41) until
@ it is back in the transfer state; in the production build a read first waits for the block's end without any command
@ (sd_read_wait, D8b, F-1.45: at most 250 ms, STATUS 116 counts the blocks whose end did not come in that time: a card
@ that sends nothing, or a lost DATAEND / DMA end interrupt).
@ sd_bringup and sd_probe_mount are the "bring-up" that the log session and cal.bin run before opening files.
@
@ Deviation of this file: OF-42 (disk_read honours the sector count).
@

    .syntax unified
    .cpu cortex-m3
    .thumb
    .include "macros.inc"
    .include "hw.inc"
    .include "ram_v205.inc"
    .include "config.inc"

    .section .bss_port.sddiag, "aw", %nobits
    .balign 2
@ SD failure diagnosis (production image only, read by ble/bft.s over Bluetooth; owner SD): the last disk_read /
@ disk_write that returned an error and why.  Nothing reads it to decide anything.
    .global sd_dg_count, sd_dg_sta, sd_dg_op, sd_dg_reason, sd_dg_terr, sd_dg_wait
sd_dg_count:    .space 2                    @ failed disk_read / disk_write calls since power-on
sd_dg_sta:      .space 2                    @ SDIO_STA (low 16 bits) at the failure
sd_dg_op:       .space 1                    @ 1 disk_read, 2 disk_write
sd_dg_reason:   .space 1                    @ read: 1 no transfer state (CMD13 polls; D1: the same sector stalled twice),
                                            @ 2 SDIO error, 3 data end / DMA end not seen, 4 (D3, production build) not
                                            @ back in the transfer state after the CMD12 of a stall (bootloader build: 1),
                                            @ 5 (D6, production build) error answer to CMD16 / CMD17;
                                            @ write: 1 no transfer state, 2 sd_wait_write ran out of polls (4) or CMD12 failed,
                                            @ 3 SDIO error code (CRC status token, timeout, underrun)
sd_dg_terr:     .space 1                    @ sd_transfer_error at the failure
sd_dg_wait:     .space 1                    @ write: result of sd_wait_write
sd_dg_flags:    .space 1                    @ read, end wait ran out: sd_transfer_end << 1 | sd_dma_end
sd_dg_dmaisr:   .space 1                    @ DMA2_ISR channel 4 flags (bits 15..12 >> 12: TE HT TC GIF)
sd_dg_cndtr:    .space 2                    @ DMA2 channel 4 CNDTR (words still to move)
sd_dg_dcount:   .space 2                    @ SDIO_DCOUNT (bytes still to receive, low 16 bits)
sd_dg_stahi:    .space 2                    @ SDIO_STA bits 31..16 (FIFO state)
sd_dg_recov:    .space 2                    @ reads taken on the hardware counters after the end wait ran out
    .global sd_dg_stop
sd_dg_stop:     .space 2                    @ D1: read stalls ended with CMD12 whose sector was then read again (disk_read)
    .global sd_dg_late, sd_dg_wphase, sd_dg_wticks, sd_dg_a22, sd_dg_retry
sd_dg_late:     .space 2                    @ writes whose busy wait ran out but which ACMD22 confirmed as written (IMP-40)
    .equ SD_WR_TRIES, 3                     @ attempts of a block whose write wait ran out (IMP-40)
sd_dg_wticks:   .space 2                    @ last write wait that ran out: its length in 10 ms ticks
sd_dg_a22:      .space 2                    @ last ACMD22 answer: 0x8000 | SD error << 8 | count (low byte); 0 none yet
sd_dg_retry:    .space 2                    @ block writes repeated after a failed attempt (IMP-40)
sd_dg_wphase:   .space 1                    @ first write wait of this power-on that ran out: 1 DMA / transfer end, 2 busy
sd_wr_try:      .space 1                    @ failed attempts of the block being written
sd_dg_wtry:     .space 1                    @ that first timeout: which attempt of its block (0 the first)
    .balign 4
sd_cur_sec:     .space 4                    @ the block disk_write is writing: sector
sd_cur_buf:     .space 4                    @ ... and the address the DMA reads it from
    .global sd_dg_wsec, sd_dg_wbuf, sd_dg_wccr, sd_dg_wcmar, sd_dg_wdctrl, sd_dg_wdlen, sd_dg_wfifo, sd_dg_wsta, sd_dg_wtry
sd_dg_wsec:     .space 4                    @ first write timeout: the sector
sd_dg_wbuf:     .space 4                    @ ... the DMA source address
sd_dg_wcmar:    .space 4                    @ ... DMA2 channel 4 CMAR
sd_dg_wsta:     .space 4                    @ ... SDIO_STA
sd_dg_wccr:     .space 2                    @ ... DMA2 channel 4 CCR
sd_dg_wdctrl:   .space 2                    @ ... SDIO_DCTRL
sd_dg_wdlen:    .space 2                    @ ... SDIO_DLEN (low 16 bits)
sd_dg_wfifo:    .space 2                    @ ... SDIO_FIFOCNT (words still to go through the FIFO)
    .global sd_dg_wclkcr
sd_dg_wclkcr:   .space 2                    @ ... SDIO_CLKCR (WIDBUS bits 12:11, CLKDIV bits 7:0)
    .global sd_dg_flags, sd_dg_dmaisr, sd_dg_cndtr, sd_dg_dcount, sd_dg_stahi, sd_dg_recov
    .balign 4
sd_dg_r1:       .space 4                    @ card status of the last CMD13 answer before the failure (0xFFFFFFFF: no answer)
sd_last_r1:     .space 4                    @ card status of the last CMD13 answer (sd_get_state)
sd_dg_t0:       .space 2                    @ tick counter (v_20007FC6, 10 ms) when the status polling of the block began
sd_dg_ticks:    .space 2                    @ ticks from that start to the failure
sd_dg_icount:   .space 2                    @ failed card start-ups (disk_initialize: sd_init error) since power-on
sd_dg_ierr:     .space 2                    @ the sd_init error code of the last failed start-up
sd_dg_scrs:     .space 2                    @ SCR reads that ended without an error flag (sd_find_scr, IMP-34) since power-on
sd_dg_scr0:     .space 2                    @ of these: the polling loop had read no word when the block end was seen
sd_dg_scr1:     .space 2                    @ of these: the polling loop had read one word (the rest came from the FIFO afterwards)
    .global sd_dg_r1, sd_dg_ticks, sd_dg_icount, sd_dg_ierr, sd_dg_scrs, sd_dg_scr0, sd_dg_scr1
    .if !SD_READ_ONLY                       @ D3: production only, last in the section, so the bootloader's variables and
                                            @ its image stay as they were (bootloader.ld links .bss_port* in input order)
@ D3 (F-1.40): the SDIO and DMA state of the last read stall (disk_read, the CMD13 polls ran out with the card in the
@ data state), taken before sd_read_abort, and the answer to the CMD12 that ended it; page Ld STATUS 57 .. 69
    .global sd_dg_s_power, sd_dg_s_clkcr, sd_dg_s_dctrl, sd_dg_s_dlen, sd_dg_s_stalo, sd_dg_s_fifocnt, sd_dg_s_mask
    .global sd_dg_s_dtimhi, sd_dg_s_dmaccr, sd_dg_s_c12err, sd_dg_s_respcmd, sd_dg_s_r1lo, sd_dg_s_r1hi
sd_dg_s_power:  .space 2                    @ SDIO_POWER (PWRCTRL bits 1:0, 3 = on)
sd_dg_s_clkcr:  .space 2                    @ SDIO_CLKCR (CLKDIV 7:0, CLKEN 8, WIDBUS 12:11)
sd_dg_s_dctrl:  .space 2                    @ SDIO_DCTRL (DTEN 0, DTDIR 1, DMAEN 3, DBLOCKSIZE 7:4)
sd_dg_s_dlen:   .space 2                    @ SDIO_DLEN (low 16 bits)
sd_dg_s_stalo:  .space 2                    @ SDIO_STA bits 15..0 (error flags, CMDACT 11, RXACT 13)
sd_dg_s_fifocnt: .space 2                   @ SDIO_FIFOCNT (words still to go through the FIFO, low 16 bits)
sd_dg_s_mask:   .space 2                    @ SDIO_MASK (low 16 bits: the interrupt sources still enabled)
sd_dg_s_dtimhi: .space 2                    @ SDIO_DTIMER bits 31..16
sd_dg_s_dmaccr: .space 2                    @ DMA2 channel 4 CCR (EN 0, TCIE 1, TEIE 3, DIR 4)
sd_dg_s_c12err: .space 2                    @ SD error code of the CMD12 answer (sd_stop_transfer: 0 ok, 1 CRC, 3 timeout,
                                            @ 0x10 wrong command index, else an error bit of R1)
sd_dg_s_respcmd: .space 2                   @ SDIO_RESPCMD after CMD12 (the index of the last answer received: 12 = CMD12)
sd_dg_s_r1lo:   .space 2                    @ SDIO_RESP1 after CMD12, bits 15..0
sd_dg_s_r1hi:   .space 2                    @ ... bits 31..16
@ D8 (F-1.44): what the CMD13 polling of a block saw (sd_dg_p_*: the block being polled, cleared at its first poll;
@ sd_dg_s_p*: copied at a read stall, STATUS 108 .. 115).  sd_get_state keeps a card status only when CMD13's answer
@ has no error bit (sd_cmd_resp1_keep, mask 0xFDFFE008), and most error bits clear when read (PLS 6.00 Table 4-42,
@ condition C), so the answers are taken from SDIO_RESP1 at every poll whose SDIO_RESPCMD is 13 and ORed.  A CMD13
@ without an answer (CTIMEOUT) leaves RESPCMD / RESP1 of the previous answer: such a poll counts again in sd_dg_p_ans
@ and adds nothing new to the OR.  The order of the four is fixed (sd_dg_stall_regs copies them as one block).
    .global sd_dg_p_or, sd_dg_p_first, sd_dg_p_ans, sd_dg_p_bad
    .global sd_dg_s_por, sd_dg_s_pfirst, sd_dg_s_pans, sd_dg_s_pbad, sd_dg_s_sector
    .balign 4
sd_dg_p_or:     .space 4                    @ OR of RESP1 over the polls whose RESPCMD was 13
sd_dg_p_first:  .space 4                    @ RESP1 of the first such poll of the block
sd_dg_p_ans:    .space 2                    @ polls whose RESPCMD was 13 (saturating at 0xFFFF)
sd_dg_p_bad:    .space 2                    @ polls where sd_get_status returned 2 (CMD13 failed: no answer, CRC fail,
                                            @ wrong index or an error bit in the card status; saturating)
sd_dg_s_por:    .space 4                    @ at the last read stall: sd_dg_p_or (STATUS 108 / 109)
sd_dg_s_pfirst: .space 4                    @ ... sd_dg_p_first (110 / 111)
sd_dg_s_pans:   .space 2                    @ ... sd_dg_p_ans (112)
sd_dg_s_pbad:   .space 2                    @ ... sd_dg_p_bad (113)
sd_dg_s_sector: .space 4                    @ ... the sector that stalled (114 / 115)
@ D5 (F-1.42): supply dips during card reads.  The PVD compares VDD (the MCU supply VDD_P, also the card's supply) with
@ the PLS level of the sector (RM0038 5.4.1: 100 = 2.7 V, 101 = 2.9 V, 110 = 3.1 V; the levels rotate sector by
@ sector); a dip is EXTI_PR bit 16 (VDD fell below the level during the sector) or PVDO set at its start or end.
@ D5b: six categories, each counted per level: 0 card read with the Bluetooth module off, 1 card read with it on,
@ 2 card write off, 3 card write on, 4 no card access (1 s window) off, 5 no card access on; "on" = PF15 (BT_CTL, the
@ module supply switch) high in GPIOF_ODR.  Zero at every reset (.bss_port); page Ld STATUS 70 .. 107.
    .global sd_pv_reads, sd_pv_dips, sd_pv_snap, sd_pv_nw, sd_pv_lvl, sd_pv_st, sd_pv_dip, sd_pv_last, sd_pv_cat
    .global sd_pv_ist, sd_pv_itk, sd_pv_idip, sd_pv_ibt
sd_pv_reads:    .space 36                   @ watched sectors / windows, category c level l at 2 * (3c + l) (u16 each,
                                            @ saturating at 0xFFFF)
sd_pv_dips:     .space 36                   @ of these: with a dip (same layout, 36 bytes on, u16 each, saturating)
sd_pv_snap:     .space 2                    @ sd_pv_last at the last read stall (0: no stall since the reset)
sd_pv_nw:       .space 2                    @ sectors read or written while the PVD was not ready (not watched), saturating
sd_pv_last:     .space 2                    @ the last sector: level bits 1:0, category bits 4:2, dip bit 8, PVDO at its end
                                            @ bit 9, not watched bit 15, bit 14 always set (so 0 means none)
sd_pv_lvl:      .space 1                    @ level index 0..2 of the next watched sector or window
sd_pv_st:       .space 1                    @ 0 nothing armed, 1 the sector is watched, 2 the sector is not watched
sd_pv_dip:      .space 1                    @ PVDO at the start of the watched sector (0 / 1)
sd_pv_cat:      .space 1                    @ category 0..3 of the armed sector
sd_pv_ist:      .space 1                    @ idle window: 0 closed, 1 opens at the next 10 ms tick, 2 open
sd_pv_itk:      .space 1                    @ 10 ms ticks of the open idle window
sd_pv_idip:     .space 1                    @ PVDO at the start of the idle window
sd_pv_ibt:      .space 1                    @ PF15 at the start of the idle window
@ D8b (F-1.45): blocks whose end did not come within SD_READ_WAIT_TICKS of CMD17's answer (sd_read_wait), saturating;
@ zero at every reset; page Ld STATUS 116
    .global sd_dg_rwait
    .balign 2
sd_dg_rwait:    .space 2
    .endif                                  @ !SD_READ_ONLY
    .previous

@ OF-66: one sector for the DMA when the caller's buffer is not word aligned.  The SDIO DMA (DMA2 channel 4) moves words
@ and RM0038 11.4.5 / 11.4.6 align every access down to the item size ("access is automatically aligned"), so a transfer
@ to or from an address that is not a multiple of 4 lands 1..3 bytes off.  FatFs passes the caller's own buffer for
@ whole sectors (f_read / f_write of a run that starts or ends inside a sector: the middle part goes straight to
@ disk_read / disk_write), and nothing in FatFs or the API makes that buffer aligned.
    .section .bss_port.sdbounce, "aw", %nobits
    .balign 4
sd_bounce:      .space 512
    .previous

    .section .text.sd, "ax", %progbits

@ names of the v2.05 variables used in this file (addresses unchanged, DESIGN.md 5.1)
    .equ fat_fs_obj,              ff16_fatfs            @ FATFS work area of drive 0 (production: R0.16 exFAT FATFS, 572 bytes, in .bss_port, IMP-32; v2.05: 0x20006830)
    .equ SD_STATUS_POLLS,         160000                @ CMD13 / end-wait polls: v2.05 20000 at 4 MHz, x8 at 32 MHz (IMP-41)
    .equ SD_READ_WAIT_TICKS,      25                    @ D8b: 250 ms (10 ms ticks) for a block's end after CMD17's answer:
                                                        @ above the 100 ms SDHC / SDXC read access limit (PLS 6.00 4.6.2.1)
    .equ SD_READ_WAIT_POLLS,      400000                @ D8b: backstop when the tick counter does not run (half of
                                                        @ SD_WRITE_POLLS, sdcard.s:35, whose loop is of the same kind)
    .equ sd_card_info,            v_20007698            @ 0x20007698 card information record (sdcard.s): capacity u64 at +0x48
    .equ sd_stop_condition,       v_20007EF0            @ 0x20007EF0 1 = the running transfer is a multi-block write that needs CMD12; 0 = single block read
    .equ sd_transfer_end,         v_20007EF4            @ 0x20007EF4 set to 1 by the SDIO interrupt at the end of the data transfer
    .equ sd_dma_end,              v_20007EF8            @ 0x20007EF8 set to 1 by the DMA interrupt when the DMA transfer is complete
    .equ sd_transfer_error,       v_200080F7            @ 0x200080F7 error code set by the SDIO interrupt (0 none, 2 CRC fail, 4 timeout, 5 TX underrun, 6 RX overrun, 7 start bit error)

@ -----------------------------------------------------------------------------
@ sd_bringup_retry - bring the card up, repeating sd_bringup up to r0 times
@ Replaces  : 0x0801F84C FUN_0801F84C (v2.05), canonical symbol fn_0801F84C, called by log_session_once and by calbin_save / calbin_load (CAL)
@ In        : r0 = number of tries (u8; 10)
@ Out       : r0 = 0 ok (also when r0 tries = 0 and nothing was tried: the initial result 0), 1 or 2 = result of the last sd_bringup
@ Clobbers  : r0-r3, r12, flags (v2.05 regeffects.txt; r4-r11 preserved)
@ Context   : main only; the caller holds the card-session clock (sys_clock_select(1): PLL 32 MHz, IMP-41)
@ Spec      : v2.05 listing 0x0801F84C..0x0801F87D
@ Note      : because sd_bringup reports success even when no card answers (see sd_bringup), this routine returns 0 after the first
@             call in every case seen; the card is really tested by the first file call (fat_chk_mounted -> disk_initialize).
@ -----------------------------------------------------------------------------
FUNC sd_bringup_retry
    push    {r4, r5, r6, lr}                @ 0801F84C push {r4, r5, r6, lr}
    movs    r4, r0                          @ 0801F84E r4 = r0
    .if !SD_READ_ONLY
    bl      sd_pv_drop                      @ D5b: card start-up is card access, not an idle window
    .endif
    movs    r5, #0                          @ 0801F850 r5 = 0
    movs    r0, #0                          @ 0801F852 r0 = 0
    movs    r6, r0                          @ 0801F854 r6 = r0
.Lsd_bringup_retry_F856:                @ v2.05 0x0801F856, reached from 0x0801F876
    movs    r0, r6                          @ 0801F856 r0 = r6
    movs    r1, r4                          @ 0801F858 r1 = r4
    uxtb    r0, r0                          @ 0801F85A r0 = u8(r0)
    uxtb    r1, r1                          @ 0801F85C r1 = u8(r1)
    cmp     r0, r1                          @ 0801F85E compare r0 with r1
    bhs     .Lsd_bringup_retry_F878         @ 0801F860 if (r0 >=u r1) goto 0x801F878
    bl      sd_bringup                      @ 0801F862 call sd_bringup
    movs    r5, r0                          @ 0801F866 r5 = r0
    uxtb    r5, r5                          @ 0801F868 r5 = u8(r5)
    cmp     r5, #0                          @ 0801F86A compare r5 with 0
    bne     .Lsd_bringup_retry_F874         @ 0801F86C if (r5 != 0) goto 0x801F874
    movs    r0, r5                          @ 0801F86E r0 = r5
    uxtb    r0, r0                          @ 0801F870 r0 = u8(r0)
    b       .Lsd_bringup_retry_F87C         @ 0801F872 goto 0x801F87C
.Lsd_bringup_retry_F874:                @ v2.05 0x0801F874, reached from 0x0801F86C
    adds    r6, r6, #1                      @ 0801F874 r6 = r6 + 1
    b       .Lsd_bringup_retry_F856         @ 0801F876 goto 0x801F856
.Lsd_bringup_retry_F878:                @ v2.05 0x0801F878, reached from 0x0801F860
    movs    r0, r5                          @ 0801F878 r0 = r5
    uxtb    r0, r0                          @ 0801F87A r0 = u8(r0)
.Lsd_bringup_retry_F87C:                @ v2.05 0x0801F87C, reached from 0x0801F872
    pop     {r4, r5, r6, pc}                @ 0801F87C pop {r4, r5, r6, pc}
ENDFUNC sd_bringup_retry
    .global fn_0801F84C
    .thumb_set fn_0801F84C, sd_bringup_retry
    .ltorg

@ -----------------------------------------------------------------------------
@ sd_bringup - reset the SDIO block and probe the card, up to 0x301 times
@ Replaces  : 0x0801F87E FUN_0801F87E (v2.05), called by sd_bringup_retry
@ In        : -
@ Out       : r0 = 0 ok; 1 only if the probe succeeded exactly on the last pass (see Note); 2 if sd_detect were 0 (it never is)
@ Clobbers  : r0-r3, r12, flags (v2.05 regeffects.txt; r4-r11 preserved)
@ Context   : main only
@ Spec      : v2.05 listing 0x0801F87E..0x0801F8B9
@ Note      : each pass is sdio_gpio_deinit followed by sd_probe_mount; a pass that returns 0 ends the loop.  The failure test after
@             the loop looks at r6, the loop counter, which is decremented after the last failed pass (0x0801F898) and then holds
@             0xFFFFFFFF, so the test r6 == 0 at 0x0801F89E is true only if the probe succeeded exactly on the last pass.  After 0x301
@             failed passes the routine therefore returns 0 (the sd_detect test that follows is always true, sd_detect returns 1).
@             sd_probe_mount returns 0 whenever f_mount returns 0, which it always does (f_mount only registers the work area), so the
@             first pass ends the loop and the routine returns 0 without ever having tested the card.  Behaviour kept as v2.05.
@ -----------------------------------------------------------------------------
FUNC sd_bringup
    push    {r4, r5, r6, lr}                @ 0801F87E push {r4, r5, r6, lr}
    movs    r4, #0                          @ 0801F880 r4 = 0
    movs    r5, #0                          @ 0801F882 r5 = 0
    mov.w   r6, #0x300                      @ 0801F884 r6 = 0x300
    @ deinitialise the SDIO pins and block, then probe
.Lsd_bringup_F888:                      @ v2.05 0x0801F888, reached from 0x0801F89C
    bl      sdio_gpio_deinit                @ 0801F888 call sdio_gpio_deinit
    bl      sd_probe_mount                  @ 0801F88C call sd_probe_mount
    movs    r5, r0                          @ 0801F890 r5 = r0
    cmp     r5, #0                          @ 0801F892 compare r5 with 0
    beq     .Lsd_bringup_F89E               @ 0801F894 if (r5 == 0) goto 0x801F89E
    movs    r0, r6                          @ 0801F896 r0 = r6
    subs    r6, r0, #1                      @ 0801F898 r6 = r0 - 1
    cmp     r0, #0                          @ 0801F89A compare r0 with 0
    bne     .Lsd_bringup_F888               @ 0801F89C if (r0 != 0) goto 0x801F888
    @ r6 == 0 only when the probe succeeded exactly on the last of the 0x301 passes: return 1; otherwise sd_detect (always 1): return 0
.Lsd_bringup_F89E:                      @ v2.05 0x0801F89E, reached from 0x0801F894
    cmp     r6, #0                          @ 0801F89E compare r6 with 0
    bne     .Lsd_bringup_F8A8               @ 0801F8A0 if (r6 != 0) goto 0x801F8A8
    movs    r0, #1                          @ 0801F8A2 r0 = 1
    movs    r4, r0                          @ 0801F8A4 r4 = r0
    b       .Lsd_bringup_F8B4               @ 0801F8A6 goto 0x801F8B4
.Lsd_bringup_F8A8:                      @ v2.05 0x0801F8A8, reached from 0x0801F8A0
    bl      sd_detect                       @ 0801F8A8 call sd_detect
    cmp     r0, #0                          @ 0801F8AC compare r0 with 0
    bne     .Lsd_bringup_F8B4               @ 0801F8AE if (r0 != 0) goto 0x801F8B4
    movs    r0, #2                          @ 0801F8B0 r0 = 2
    movs    r4, r0                          @ 0801F8B2 r4 = r0
.Lsd_bringup_F8B4:                      @ v2.05 0x0801F8B4, reached from 0x0801F8A6, 0x0801F8AE
    movs    r0, r4                          @ 0801F8B4 r0 = r4
    uxtb    r0, r0                          @ 0801F8B6 r0 = u8(r0)
    pop     {r4, r5, r6, pc}                @ 0801F8B8 pop {r4, r5, r6, pc}
ENDFUNC sd_bringup
    .ltorg

@ -----------------------------------------------------------------------------
@ sd_probe_mount - try to initialise the card and register the file system work area
@ Replaces  : 0x0801F8BA FUN_0801F8BA (v2.05), called by sd_bringup
@ In        : -
@ Out       : r0 = 0 when f_mount returned 0 (always), 1 otherwise
@ Clobbers  : r0-r3, r12, flags (v2.05 regeffects.txt; r4-r11 preserved)
@ Context   : main only
@ RAM       : registers fat_fs_obj 0x20006830 as work area of drive 0
@ Spec      : v2.05 listing 0x0801F8BA..0x0801F8D5
@ Note      : the result of sd_init is not looked at; the card is initialised here (and again at the first file call, because the
@             mount is lazy and fs_type is 0 after f_mount).
@ -----------------------------------------------------------------------------
FUNC sd_probe_mount
    push    {r7, lr}                        @ 0801F8BA push {r7, lr}
    bl      sd_init                         @ 0801F8BC call sd_init
    ldr.w   r1, =fat_fs_obj                 @ 0801F8C0 r1 = &fat_fs_obj
    movs    r0, #0                          @ 0801F8C4 r0 = 0
    bl      fat_f_mount                     @ 0801F8C6 call fat_f_mount
    cmp     r0, #0                          @ 0801F8CA compare r0 with 0
    beq     .Lsd_probe_mount_F8D2           @ 0801F8CC if (r0 == 0) goto 0x801F8D2
    movs    r0, #1                          @ 0801F8CE r0 = 1
    b       .Lsd_probe_mount_F8D4           @ 0801F8D0 goto 0x801F8D4
.Lsd_probe_mount_F8D2:                  @ v2.05 0x0801F8D2, reached from 0x0801F8CC
    movs    r0, #0                          @ 0801F8D2 r0 = 0
.Lsd_probe_mount_F8D4:                  @ v2.05 0x0801F8D4, reached from 0x0801F8D0
    pop     {r1, pc}                        @ 0801F8D4 pop {r1, pc}
ENDFUNC sd_probe_mount
    .ltorg

@ -----------------------------------------------------------------------------
@ sd_get_status - card status for the polling loops: 0 transfer state, 1 busy, 2 error
@ Replaces  : 0x0802268A FUN_0802268A (v2.05), called by disk_read and disk_write
@ In        : -
@ Out       : r0 = 0 the card is in the transfer state (state 4), 2 the state could not be read (0xFF), 1 any other state
@ Clobbers  : r0-r3, flags (v2.05 regeffects.txt; r4-r11 preserved)
@ Context   : main only
@ Spec      : v2.05 listing 0x0802268A..0x080226AB (ST driver SD_GetStatus)
@ -----------------------------------------------------------------------------
FUNC sd_get_status
    push    {r4, lr}                        @ 0802268A push {r4, lr}
    movs    r4, #4                          @ 0802268C r4 = 4
    bl      sd_get_state                    @ 0802268E call sd_get_state
    movs    r4, r0                          @ 08022692 r4 = r0
    uxtb    r4, r4                          @ 08022694 r4 = u8(r4)
    cmp     r4, #4                          @ 08022696 compare r4 with 4
    bne     .Lsd_get_status_269E            @ 08022698 if (r4 != 4) goto 0x802269E
    movs    r0, #0                          @ 0802269A r0 = 0
    b       .Lsd_get_status_26AA            @ 0802269C goto 0x80226AA
.Lsd_get_status_269E:                   @ v2.05 0x0802269E, reached from 0x08022698
    uxtb    r4, r4                          @ 0802269E r4 = u8(r4)
    cmp     r4, #0xff                       @ 080226A0 compare r4 with 0xff
    bne     .Lsd_get_status_26A8            @ 080226A2 if (r4 != 0xff) goto 0x80226A8
    movs    r0, #2                          @ 080226A4 r0 = 2
    b       .Lsd_get_status_26AA            @ 080226A6 goto 0x80226AA
.Lsd_get_status_26A8:                   @ v2.05 0x080226A8, reached from 0x080226A2
    movs    r0, #1                          @ 080226A8 r0 = 1
.Lsd_get_status_26AA:                   @ v2.05 0x080226AA, reached from 0x0802269C, 0x080226A6
    pop     {r4, pc}                        @ 080226AA pop {r4, pc}
ENDFUNC sd_get_status
    .ltorg

@ -----------------------------------------------------------------------------
@ sd_get_state - current state field of the card status (CMD13)
@ Replaces  : 0x080226AC FUN_080226AC (v2.05), called by sd_get_status
@ In        : -
@ Out       : r0 = (card status >> 9) & 0xF (0 idle .. 4 transfer .. 7 programming), or 0xFF when the card is not present or CMD13 failed
@ Clobbers  : r0-r3, flags (v2.05 regeffects.txt; r4-r11 preserved)
@ Context   : main only
@ Spec      : v2.05 listing 0x080226AC..0x080226D5 (ST driver SD_GetState)
@ -----------------------------------------------------------------------------
FUNC sd_get_state
    push    {r7, lr}                        @ 080226AC push {r7, lr}
    ldr     r1, =sd_last_r1                 @ diagnosis: no answer unless CMD13 answers below
    mov     r2, #0xFFFFFFFF
    str     r2, [r1]
    movs    r0, #0                          @ 080226AE r0 = 0
    str     r0, [sp]                        @ 080226B0 u32 [sp] = r0
    bl      sd_detect                       @ 080226B2 call sd_detect
    cmp     r0, #1                          @ 080226B6 compare r0 with 1
    bne     .Lsd_get_state_26D2             @ 080226B8 if (r0 != 1) goto 0x80226D2
    mov     r0, sp                          @ 080226BA r0 = sp
    bl      sd_send_status                  @ 080226BC call sd_send_status
    cmp     r0, #0                          @ 080226C0 compare r0 with 0
    beq     .Lsd_get_state_26C8             @ 080226C2 if (r0 == 0) goto 0x80226C8
    movs    r0, #0xff                       @ 080226C4 r0 = 0xff
    b       .Lsd_get_state_26D4             @ 080226C6 goto 0x80226D4
.Lsd_get_state_26C8:                    @ v2.05 0x080226C8, reached from 0x080226C2
    ldr     r0, [sp]                        @ 080226C8 r0 = u32 [sp]
    ldr     r1, =sd_last_r1
    str     r0, [r1]                        @ diagnosis: the card status of this answer
    lsrs    r0, r0, #9                      @ 080226CA r0 = r0 >> 9
    ands    r0, r0, #0xf                    @ 080226CC r0 = r0 & 0xf
    b       .Lsd_get_state_26D4             @ 080226D0 goto 0x80226D4
.Lsd_get_state_26D2:                    @ v2.05 0x080226D2, reached from 0x080226B8
    movs    r0, #0xff                       @ 080226D2 r0 = 0xff
.Lsd_get_state_26D4:                    @ v2.05 0x080226D4, reached from 0x080226C6, 0x080226D0
    pop     {r1, pc}                        @ 080226D4 pop {r1, pc}
ENDFUNC sd_get_state
    .ltorg

@ -----------------------------------------------------------------------------
@ sd_detect - card detect: always present
@ Replaces  : 0x080226D6 FUN_080226D6 (v2.05), called by sd_get_state and sd_bringup
@ In        : -
@ Out       : r0 = 1
@ Clobbers  : r0, flags (v2.05 regeffects.txt; r4-r11 preserved)
@ Context   : main only
@ Spec      : v2.05 listing 0x080226D6..0x080226E5; the board has no card-detect contact
@ -----------------------------------------------------------------------------
FUNC sd_detect
    sub     sp, #4                          @ 080226D6 sp -= 4
    movs    r0, #1                          @ 080226D8 r0 = 1
    strb.w  r0, [sp]                        @ 080226DA u8 [sp] = r0
    ldrb.w  r0, [sp]                        @ 080226DE r0 = u8 [sp]
    add     sp, #4                          @ 080226E2 sp += 4
    bx      lr                              @ 080226E4 return
ENDFUNC sd_detect
    .ltorg

@ -----------------------------------------------------------------------------
@ sd_power_off - switch the SDIO block power off (the board has no switch for the card supply, so the card stays powered)
@ Replaces  : 0x08022932 FUN_08022932 (v2.05), canonical symbol fn_08022932, called by log_session_once, calbin_save, calbin_load and the main loop
@ In        : -
@ Out       : r0 = 0
@ Clobbers  : r0-r1, flags (v2.05 regeffects.txt; r4-r11 preserved)
@ Context   : main only
@ Spec      : v2.05 listing 0x08022932..0x08022941; SDIO_POWER = 0 (sdio_set_power_state(0))
@ -----------------------------------------------------------------------------
FUNC sd_power_off
    push    {r4, lr}                        @ 08022932 push {r4, lr}
    .if !SD_READ_ONLY
    bl      sd_pv_drop                      @ D5b: card power-off is card access, not an idle window
    .endif
    movs    r4, #0                          @ 08022934 r4 = 0
    movs    r0, #0                          @ 08022936 r0 = 0
    bl      sdio_set_power_state            @ 08022938 call sdio_set_power_state
    movs    r0, r4                          @ 0802293C r0 = r4
    uxtb    r0, r0                          @ 0802293E r0 = u8(r0)
    pop     {r4, pc}                        @ 08022940 pop {r4, pc}
ENDFUNC sd_power_off
    .global fn_08022932
    .thumb_set fn_08022932, sd_power_off
    .ltorg

@ -----------------------------------------------------------------------------
@ disk_initialize - initialise the card (FatFs disk_initialize)
@ Replaces  : 0x08023F5C FUN_08023F5C (v2.05), called by fat_chk_mounted
@ In        : r0 = drive (not used)
@ Out       : r0 = 0 the card is ready, 1 (STA_NOINIT) sd_init failed with any SD error code
@ Clobbers  : r0-r3, r12, flags (v2.05 regeffects.txt; r4-r11 preserved)
@ Context   : main only
@ Spec      : v2.05 listing 0x08023F5C..0x08023F6D (the constant 0x29 stored in r5 first is overwritten)
@ Deviation : OF-59 (ORIGINAL_FIRMWARE_ISSUES.md): v2.05 returns the sd_init code as the disk status; fat_chk_mounted takes only bit 0
@             (STA_NOINIT, 0x080217CE), so a failure with an even code (2 CRC fail, 4 timeout, 6, 0xE, 0x10, 0x26) counted as a
@             ready card and the volume was mounted from whatever the reads then returned.
@ -----------------------------------------------------------------------------
FUNC disk_initialize
    push    {r3, r4, r5, lr}                @ 08023F5C push {r3, r4, r5, lr}
    movs    r4, r0                          @ 08023F5E r4 = r0
    .if !SD_READ_ONLY
    bl      sd_pv_drop                      @ D5b: card start-up is card access, not an idle window
    .endif
    movs    r5, #0x29                       @ 08023F60 r5 = 0x29
    bl      sd_init                         @ 08023F62 call sd_init
    movs    r5, r0                          @ 08023F66 r5 = r0
    cbz     r5, 1f
    ldr     r1, =sd_dg_ierr                 @ diagnosis: the error code of this failed start-up
    strh    r5, [r1]
    ldr     r1, =sd_dg_icount
    ldrh    r2, [r1]
    adds    r2, r2, #1
    strh    r2, [r1]
1:  cmp     r5, #0
    ite     eq
    moveq   r0, #0                          @ sd_init ok: status 0 (ready)
    movne   r0, #1                          @ any SD error: STA_NOINIT (OF-59; v2.05 returns the error code itself, 0x08023F68,
                                            @ and fat_chk_mounted tests only bit 0, so the even codes passed as ready)
    pop     {r1, r4, r5, pc}                @ 08023F6C pop {r1, r4, r5, pc}
ENDFUNC disk_initialize
    .ltorg

@ -----------------------------------------------------------------------------
@ disk_status - disk status (FatFs disk_status)
@ Replaces  : 0x08023F6E FUN_08023F6E (v2.05), called by fat_validate and fat_chk_mounted
@ In        : r0 = drive
@ Out       : r0 = 0 for drive 0 (ready), 1 (STA_NOINIT) for any other drive
@ Clobbers  : r0-r1, flags (v2.05 regeffects.txt; r4-r11 preserved)
@ Context   : main only
@ Spec      : v2.05 listing 0x08023F6E..0x08023F7D; no card detect and no write protect switch exist on the board (the SD socket has none, emulator/emu/periph/sdio.py)
@ -----------------------------------------------------------------------------
FUNC disk_status
    movs    r1, r0                          @ 08023F6E r1 = r0
    uxtb    r1, r1                          @ 08023F70 r1 = u8(r1)
    cmp     r1, #0                          @ 08023F72 compare r1 with 0
    beq     .Ldisk_status_3F7A              @ 08023F74 if (r1 == 0) goto 0x8023F7A
    movs    r0, #1                          @ 08023F76 r0 = 1
    b       .Ldisk_status_3F7C              @ 08023F78 goto 0x8023F7C
.Ldisk_status_3F7A:                     @ v2.05 0x08023F7A, reached from 0x08023F74
    movs    r0, #0                          @ 08023F7A r0 = 0
.Ldisk_status_3F7C:                     @ v2.05 0x08023F7C, reached from 0x08023F78
    bx      lr                              @ 08023F7C return
ENDFUNC disk_status
    .ltorg

@ -----------------------------------------------------------------------------
@ disk_read - read r3 sectors from the SD card (FatFs disk_read)
@ Replaces : 0x08023F7E FUN_08023F7E (v2.05)
@ In       : r0 = drive (0), r1 = buffer, r2 = first sector number, r3 = sector count (strict image: u8, as the BYTE of
@            FatFs R0.08a; production image: the UINT of FatFs R0.16, IMP-29)
@ Out      : r0 = 0 ok, 2 the card did not return to the transfer state within SD_STATUS_POLLS status polls (v2.05:
@            20000 at 4 MHz; 160000 at 32 MHz, IMP-41) for the second time in one sector, or not after the CMD12 of the
@            first time (D1), 1 (RES_ERROR) the SDIO reported an error for the block or its data end / DMA end did not
@            come within SD_STATUS_POLLS polls (OF-59)
@ Clobbers : r1-r3, r12, flags (AAPCS)
@ Context  : main only
@ Spec     : v2.05 listing 0x08023F7E..0x08023FB7; the SD command sequence per sector (CMD16 512, CMD17 sector, then CMD13
@            polling) is sd_read_block + sd_get_status as in v2.05
@ Deviation: OF-42 (ORIGINAL_FIRMWARE_ISSUES.md).  v2.05 reads exactly one sector whatever r3 says: the routine keeps r3 in r6 and never uses it
@            (0x08023F8A..0x08023FB4).  FatFs passes a count greater than 1 when f_read has whole sectors for the caller
@            (0x08021E58..0x08021E80), and then only the first sector would arrive in the caller's buffer.  No v2.05 caller
@            asks for more than one sector (the log verification and cal.bin read 512 bytes per call, the FAT, directory and
@            window reads are single sectors), so no v2.05 behaviour is visible; with count = 1 this routine is the v2.05
@            routine.  The port reads the sectors one by one (sector s + i into buffer + 512 * i), like disk_write, and stops
@            at the first failure.  OF-57: the 64-bit byte address (v2.05: upper word 0, wrong past 4 GiB).  OF-59: each block
@            is taken only after the SDIO data end and the DMA end, and an SDIO error (sd_transfer_error) fails the read.
@            D1 (IMP-69, FEATURES.md 2.42): a sector whose status poll runs out (the card stays in the data state) is
@            ended with sd_read_abort (CMD12 and the SDIO / DMA state cleared), the card is polled back to the transfer
@            state and the sector is read once more (flag [sp + 4]); v2.05 returned 2 at once.
@ -----------------------------------------------------------------------------
@ -----------------------------------------------------------------------------
@ sd_dg_note - record a failed disk_read / disk_write (production image only, diagnosis)
@ In       : r0 = op << 8 | reason
@ Clobbers : r1, r2, flags (r0 kept)
@ -----------------------------------------------------------------------------
LFUNC sd_dg_note
    ldr r1, =sd_dg_op
    lsrs r2, r0, #8
    strb r2, [r1]
    ldr r1, =sd_dg_reason
    strb r0, [r1]
    ldr r1, =(SDIO_BASE + SDIO_STA)
    ldr r2, [r1]
    ldr r1, =sd_dg_sta
    strh r2, [r1]
    ldr r1, =sd_transfer_error
    ldrb r2, [r1]
    ldr r1, =sd_dg_terr
    strb r2, [r1]
    ldr r1, =sd_last_r1
    ldr r2, [r1]
    ldr r1, =sd_dg_r1
    str r2, [r1]                            @ the card status the polling saw last
    ldr r1, =v_20007FC6
    ldrh r2, [r1]
    ldr r1, =sd_dg_t0
    ldrh r1, [r1]
    subs r2, r2, r1
    ldr r1, =sd_dg_ticks
    strh r2, [r1]                           @ 10 ms ticks since the status polling of the block began
    ldr r1, =sd_dg_count
    ldrh r2, [r1]
    adds r2, r2, #1
    strh r2, [r1]
    bx lr
ENDFUNC sd_dg_note

    .if !SD_READ_ONLY                       @ the card write path (not in the read-only bootloader build)
@ sd_dg_wtimeout - diagnosis: a write wait of sd_wait_write ran out (r0 = 1 the DMA / transfer end, 2 the card's busy;
@ r3 = the tick when that wait began): its length, and the transfer state as sd_dg_end_state records it for a read
@ (end flags, DMA flags and CNDTR, DCOUNT, SDIO_STA high half: values 7 .. 11 of the Bluetooth diagnosis); clobbers r0-r3
FUNC sd_dg_wtimeout
    push {r4, lr}
    mov r4, r3                              @ r4 = the tick when the wait began (r0-r3 are used below)
    ldr r1, =sd_dg_wphase
    ldrb r2, [r1]
    cbnz r2, 9f                             @ only the first timeout of this power-on is kept (later attempts follow it)
    strb r0, [r1]
    ldr r1, =sd_wr_try
    ldrb r0, [r1]
    ldr r1, =sd_dg_wtry
    strb r0, [r1]
    ldr r1, =sd_cur_sec
    ldr r0, [r1]
    ldr r1, =sd_dg_wsec
    str r0, [r1]
    ldr r1, =sd_cur_buf
    ldr r0, [r1]
    ldr r1, =sd_dg_wbuf
    str r0, [r1]
    ldr r1, =(DMA2_BASE + DMA_CH4_CCR)
    ldr r0, [r1]
    ldr r2, =sd_dg_wccr
    strh r0, [r2]
    ldr r0, [r1, #12]                       @ CMAR (CCR + 0x0C: CNDTR + 4, CPAR + 8, CMAR + 12)
    ldr r2, =sd_dg_wcmar
    str r0, [r2]
    ldr r1, =SDIO_BASE
    ldr r0, [r1, #SDIO_DCTRL]
    ldr r2, =sd_dg_wdctrl
    strh r0, [r2]
    ldr r0, [r1, #SDIO_DLEN]
    ldr r2, =sd_dg_wdlen
    strh r0, [r2]
    ldr r0, [r1, #SDIO_FIFOCNT]
    ldr r2, =sd_dg_wfifo
    strh r0, [r2]
    ldr r0, [r1, #SDIO_STA]
    ldr r2, =sd_dg_wsta
    str r0, [r2]
    ldr r0, [r1, #SDIO_CLKCR]
    ldr r2, =sd_dg_wclkcr
    strh r0, [r2]
    ldr r1, =v_20007FC6
    ldrh r0, [r1]
    subs r0, r0, r4                         @ ticks since the wait began
    ldr r1, =sd_dg_wticks
    strh r0, [r1]
    bl sd_dg_end_state
9:  pop {r4, pc}
ENDFUNC sd_dg_wtimeout
    .endif                                  @ !SD_READ_ONLY

@ sd_dg_start - diagnosis: the status polling of a block begins now (tick counter v_20007FC6); clobbers r0, r1
LFUNC sd_dg_start
    ldr r0, =v_20007FC6
    ldrh r0, [r0]
    ldr r1, =sd_dg_t0
    strh r0, [r1]
    bx lr
ENDFUNC sd_dg_start

@ -----------------------------------------------------------------------------
@ sd_dg_end_state - record the transfer state after a read's end wait ran out, and tell whether the block is complete
@ Out      : r0 = 0 complete (DCOUNT 0, CNDTR 0, no data error flag), 1 not
@ Clobbers : r1-r3, flags
@ -----------------------------------------------------------------------------
LFUNC sd_dg_end_state
    ldr r1, =sd_transfer_end
    ldr r1, [r1]
    ldr r2, =sd_dma_end
    ldr r2, [r2]
    cmp r1, #0
    ite ne
    movne r3, #2
    moveq r3, #0
    cmp r2, #0
    it ne
    orrne r3, r3, #1
    ldr r1, =sd_dg_flags
    strb r3, [r1]
    ldr r1, =DMA2_BASE
    ldr r2, [r1]                            @ DMA2_ISR
    ubfx r2, r2, #12, #4
    ldr r3, =sd_dg_dmaisr
    strb r2, [r3]
    ldr r2, [r1, #DMA_CH4_CNDTR]
    ldr r3, =sd_dg_cndtr
    strh r2, [r3]
    ldr r1, =SDIO_BASE
    ldr r3, [r1, #SDIO_DCOUNT]
    ldr r0, =sd_dg_dcount
    strh r3, [r0]
    ldr r0, [r1, #SDIO_STA]
    lsrs r1, r0, #16
    ldr r3, =sd_dg_stahi
    strh r1, [r3]
    movw r1, #0x23a
    tst r0, r1
    bne 1f                                  @ a data error flag: not complete
    ldr r0, =sd_dg_cndtr
    ldrh r0, [r0]
    cbnz r0, 1f                             @ the DMA has words left
    ldr r1, =SDIO_BASE
    ldr r0, [r1, #SDIO_DCOUNT]
    cbnz r0, 1f                             @ bytes still to come
    movs r0, #0
    bx lr
1:  movs r0, #1
    bx lr
ENDFUNC sd_dg_end_state
    .ltorg

    .if !SD_READ_ONLY                       @ D3: production only
@ -----------------------------------------------------------------------------
@ sd_read_wait - D8b: wait for the end of the block CMD17 started, without sending a command
@ In       : -
@ Out      : -
@ Clobbers : r0-r3, flags
@ Note     : leaves when sd_transfer_end and sd_dma_end are both set (the SDIO data end and the DMA end, set by the
@            SDIO and DMA2 channel 4 handlers), or sd_transfer_error is set, or SDIO_STA has a data error flag (0x23A,
@            as .Ldr_end tests); or when SD_READ_WAIT_TICKS ticks of v_20007FC6 have passed or SD_READ_WAIT_POLLS polls
@            ran out: then sd_dg_rwait + 1 (saturating) and disk_read's CMD13 poll takes over as before (a card still
@            in the data state ends in the stall path with CMD12).  ST's stm32l152d_eval_sdio_sd.c V1.0.1 and
@            stm324xg_eval_sdio_sd.c V1.1.1 wait in SD_WaitReadOperation before the caller's SD_GetStatus (CMD13);
@            Linux does not poll CMD13 after a read (block.c mmc_blk_card_busy).  On F-1.44 CMD13 reached the card
@            while it sent the block (diskio.s disk_read before D8b).
@ -----------------------------------------------------------------------------
LFUNC sd_read_wait
    ldr r3, =v_20007FC6
    ldrh r3, [r3]                           @ r3 = tick at the start
    ldr r2, =SD_READ_WAIT_POLLS             @ r2 = backstop
1:  ldr r0, =sd_transfer_error
    ldrb r0, [r0]
    cbnz r0, 3f                             @ an SDIO data error: .Ldr_end reports it
    ldr r0, =(SDIO_BASE + SDIO_STA)
    ldr r0, [r0]
    movw r1, #0x23a
    tst r0, r1
    bne 3f                                  @ a data error flag in SDIO_STA
    ldr r0, =sd_transfer_end
    ldr r0, [r0]
    ldr r1, =sd_dma_end
    ldr r1, [r1]
    ands r0, r0, r1
    bne 3f                                  @ both ends seen: the block is in the buffer
    ldr r1, =v_20007FC6
    ldrh r0, [r1]
    subs r0, r0, r3
    uxth r0, r0                             @ ticks since the start (the counter wraps at 16 bits)
    cmp r0, #SD_READ_WAIT_TICKS
    bhs 2f
    subs r2, r2, #1
    bne 1b
2:  ldr r1, =sd_dg_rwait                    @ the end did not come in time
    ldrh r0, [r1]
    movw r2, #0xffff
    cmp r0, r2
    it ne
    addne r0, r0, #1
    strh r0, [r1]                           @ sd_dg_rwait + 1, saturating
3:  bx lr
ENDFUNC sd_read_wait
    .ltorg

@ -----------------------------------------------------------------------------
@ sd_dg_p_clear - D8: the polling of a block begins: sd_dg_p_or, _first, _ans, _bad set to 0
@ Clobbers : r0, r1
@ -----------------------------------------------------------------------------
LFUNC sd_dg_p_clear
    movs r0, #0
    ldr r1, =sd_dg_p_or
    str r0, [r1]                            @ sd_dg_p_or
    str r0, [r1, #4]                        @ sd_dg_p_first
    str r0, [r1, #8]                        @ sd_dg_p_ans, sd_dg_p_bad
    bx lr
ENDFUNC sd_dg_p_clear

@ -----------------------------------------------------------------------------
@ sd_dg_p_note - D8: one poll of the block done: keep what its CMD13 answer said
@ In       : r0 = result of sd_get_status (0 transfer state, 1 another state, 2 CMD13 failed)
@ Out      : r0 unchanged
@ Clobbers : r1-r3, flags
@ Note     : SDIO_RESPCMD bits 5:0 = index of the last answer received (RM0038 29.9.5); 13: RESP1 (29.9.6) is a CMD13
@            card status (or the one of an earlier poll when this CMD13 got none, see the variables).  The first poll of
@            a block follows CMD17's answer (index 17), so sd_dg_p_first is never an older block's.
@ -----------------------------------------------------------------------------
LFUNC sd_dg_p_note
    ldr r1, =SDIO_BASE
    ldr r2, [r1, #SDIO_RESPCMD]
    and r2, r2, #0x3f
    cmp r2, #13
    bne 2f                                  @ no CMD13 answer in the registers: nothing to keep
    ldr r2, [r1, #SDIO_RESP1]               @ r2 = card status
    ldr r1, =sd_dg_p_or
    ldr r3, [r1]
    orrs r3, r3, r2
    str r3, [r1]                            @ sd_dg_p_or |= status
    ldrh r3, [r1, #8]                       @ r3 = sd_dg_p_ans
    cbnz r3, 1f                             @ not the first answer
    str r2, [r1, #4]                        @ sd_dg_p_first = status
1:  movw r2, #0xffff
    cmp r3, r2
    it ne
    addne r3, r3, #1
    strh r3, [r1, #8]                       @ sd_dg_p_ans + 1, saturating
2:  cmp r0, #2
    bne 3f
    ldr r1, =sd_dg_p_bad
    ldrh r3, [r1]
    movw r2, #0xffff
    cmp r3, r2
    it ne
    addne r3, r3, #1
    strh r3, [r1]                           @ sd_dg_p_bad + 1, saturating
3:  bx lr
ENDFUNC sd_dg_p_note

@ -----------------------------------------------------------------------------
@ sd_dg_stall_regs - D3: record the SDIO and DMA registers at a read stall (disk_read, before sd_read_abort changes them)
@ In       : r0 = the sector that stalled (D8)
@ Out      : -
@ Clobbers : r0-r2, flags
@ Note     : reads only registers without a read side effect (RM0038 29.9: POWER, CLKCR, DTIMER, DLEN, DCTRL, STA,
@            MASK, FIFOCNT; 11.4.3 CCR); SDIO_FIFO (a read takes a word out) is not read.  Each value is stored as its
@            low 16 bits (DTIMER: bits 31..16), STATUS 57 .. 65.  D8: the sector and what the CMD13 polling of the
@            block saw (sd_dg_p_*), STATUS 108 .. 115.
@ -----------------------------------------------------------------------------
LFUNC sd_dg_stall_regs
    ldr r1, =sd_dg_s_por
    str r0, [r1, #12]                       @ sd_dg_s_sector
    ldr r2, =sd_dg_p_or
    ldr r0, [r2]
    str r0, [r1]                            @ sd_dg_s_por
    ldr r0, [r2, #4]
    str r0, [r1, #4]                        @ sd_dg_s_pfirst
    ldr r0, [r2, #8]
    str r0, [r1, #8]                        @ sd_dg_s_pans, sd_dg_s_pbad
    ldr r2, =SDIO_BASE
    ldr r0, [r2, #SDIO_POWER]
    ldr r1, =sd_dg_s_power
    strh r0, [r1]
    ldr r0, [r2, #SDIO_CLKCR]
    ldr r1, =sd_dg_s_clkcr
    strh r0, [r1]
    ldr r0, [r2, #SDIO_DCTRL]
    ldr r1, =sd_dg_s_dctrl
    strh r0, [r1]
    ldr r0, [r2, #SDIO_DLEN]
    ldr r1, =sd_dg_s_dlen
    strh r0, [r1]
    ldr r0, [r2, #SDIO_STA]
    ldr r1, =sd_dg_s_stalo
    strh r0, [r1]
    ldr r0, [r2, #SDIO_FIFOCNT]
    ldr r1, =sd_dg_s_fifocnt
    strh r0, [r1]
    ldr r0, [r2, #SDIO_MASK]
    ldr r1, =sd_dg_s_mask
    strh r0, [r1]
    ldr r0, [r2, #SDIO_DTIMER]
    lsrs r0, r0, #16
    ldr r1, =sd_dg_s_dtimhi
    strh r0, [r1]
    ldr r2, =(DMA2_BASE + DMA_CH4_CCR)
    ldr r0, [r2]
    ldr r1, =sd_dg_s_dmaccr
    strh r0, [r1]
    bx lr
ENDFUNC sd_dg_stall_regs
    .ltorg

@ -----------------------------------------------------------------------------
@ sd_pv_ready - D5: is the PVD ready to watch?
@ In       : -
@ Out      : r0 = 1 ready; 0 not ready (PVD was off: PLS of the current level and PVDE set now; or VREFINT not ready)
@ Clobbers : r0-r3, flags
@ Context  : main only
@ Note     : PVD off: power-on, or switched off before STOP by brd/stop.s.  VREFINT not ready: PWR_CSR VREFINTRDYF 0
@            (up to 3 ms after STOP with ULP set, RM0038 5.2.x).
@ -----------------------------------------------------------------------------
LFUNC sd_pv_ready
    ldr     r3, =PWR_CR
    ldr     r0, [r3]
    tst     r0, #PWR_CR_PVDE
    bne     1f
    bic     r0, r0, #0xe0                   @ PLS[2:0] (bits 7:5)
    ldr     r1, =sd_pv_lvl
    ldrb    r1, [r1]
    adds    r1, r1, #4                      @ level 0..2 = PLS 100 / 101 / 110 (2.7 / 2.9 / 3.1 V)
    orr     r0, r0, r1, lsl #5
    orr     r0, r0, #PWR_CR_PVDE
    str     r0, [r3]                        @ PVD on at the current level
    movs    r0, #0
    bx      lr
1:  ldr     r0, [r3, #4]                    @ PWR_CSR
    ubfx    r0, r0, #3, #1                  @ VREFINTRDYF (RM0038 5.4.2 bit 3)
    bx      lr
ENDFUNC sd_pv_ready

@ -----------------------------------------------------------------------------
@ sd_pv_open - D5: start watching: EXTI line 16 (the PVD output, RM0038 10.2.5) gets its rising edge (VDD falls below
@            the level) and its interrupt line, its pending bit cleared
@ In       : -
@ Out      : r0 = PVDO now (1 = VDD already below the level: a supply already below gives no edge)
@ Clobbers : r0-r2, flags
@ Context  : main only
@ Note     : the interrupt line is needed for the pending bit to latch a fall (RM0038 10.2.4: the pending bit is set
@            on the interrupt path); NVIC IRQ 1 stays disabled (sys/vectors.s: its vector is sys_fault_safe).
@ -----------------------------------------------------------------------------
LFUNC sd_pv_open
    ldr     r2, =EXTI_RTSR
    ldr     r1, [r2]
    orr     r1, r1, #0x10000
    str     r1, [r2]                        @ line 16: rising edge of the PVD output
    ldr     r2, =EXTI_IMR
    ldr     r1, [r2]
    orr     r1, r1, #0x10000
    str     r1, [r2]                        @ line 16 interrupt line on (its NVIC IRQ 1 stays off)
    ldr     r2, =EXTI_PR
    mov     r1, #0x10000
    str     r1, [r2]                        @ its pending bit cleared (write 1)
    ldr     r0, =PWR_CSR
    ldr     r0, [r0]
    ubfx    r0, r0, #2, #1                  @ PVDO now
    bx      lr
ENDFUNC sd_pv_open

@ -----------------------------------------------------------------------------
@ sd_pv_off - D5: stop watching: EXTI line 16 interrupt line off, its pending bit and NVIC IRQ 1 pending cleared (a
@            pending bit left with the line on would end the STOP wait of brd/stop.s at once)
@ In       : -
@ Out      : -
@ Clobbers : r1-r2
@ Context  : main only
@ -----------------------------------------------------------------------------
LFUNC sd_pv_off
    ldr     r2, =EXTI_IMR
    ldr     r1, [r2]
    bic     r1, r1, #0x10000
    str     r1, [r2]                        @ line 16 interrupt line off
    ldr     r2, =EXTI_PR
    mov     r1, #0x10000
    str     r1, [r2]                        @ its pending bit cleared
    ldr     r2, =NVIC_ICPR0
    movs    r1, #2
    str     r1, [r2]                        @ IRQ 1 (PVD) pending cleared in the NVIC
    bx      lr
ENDFUNC sd_pv_off

@ -----------------------------------------------------------------------------
@ sd_pv_drop - D5b: end any watch without counting it (an open idle window, an armed sector)
@ In       : -
@ Out      : -
@ Clobbers : flags only (r0-r2 saved)
@ Context  : main only: sd_pv_arm, sd_bringup_retry, sd_power_off, disk_initialize (card access that is not a sector),
@            fn_0801C522 (brd/stop.s: before STOP, also from sys_fault_safe)
@ -----------------------------------------------------------------------------
FUNC sd_pv_drop
    push    {r0, r1, r2, lr}
    movs    r0, #0
    ldr     r1, =sd_pv_st
    strb    r0, [r1]                        @ nothing armed
    ldr     r1, =sd_pv_ist
    strb    r0, [r1]                        @ idle window closed: the next opens two 10 ms ticks on at the earliest
    bl      sd_pv_off
    pop     {r0, r1, r2, pc}
ENDFUNC sd_pv_drop

@ -----------------------------------------------------------------------------
@ sd_pv_arm - D5 / D5b: watch the supply during the sector about to be read or written (disk_read before
@            sd_read_block, disk_write before sd_write_blocks)
@ In       : r0 = kind: 0 read, 1 write
@ Out      : -
@ Clobbers : r0-r3, flags
@ Context  : main only (disk_read, disk_write)
@ Note     : an open idle window ends uncounted first (sd_pv_drop).  Category = 2 * kind + PF15 (GPIOF_ODR bit 15,
@            BT_CTL: the Bluetooth module supply switched on; key_ble_on is not used, the heartbeat switches the
@            module off for 5 s with it still set, ble/heartbeat.s).  PVD not ready (sd_pv_ready): the sector is not
@            watched.  Else the watch starts (sd_pv_open) and PVDO at the start is kept.  The PLS of the level was
@            written at the end of the previous watched sector or window (sd_pv_close), so its settling falls between.
@ -----------------------------------------------------------------------------
LFUNC sd_pv_arm
    push    {r4, lr}
    bl      sd_pv_drop                      @ an open idle window ends uncounted: card access follows
    ldr     r1, =(GPIOF_BASE + GPIO_ODR)
    ldr     r1, [r1]
    ubfx    r1, r1, #15, #1                 @ PF15: the Bluetooth module supply on
    orr     r0, r1, r0, lsl #1              @ category 0..3
    ldr     r2, =sd_pv_cat
    strb    r0, [r2]
    bl      sd_pv_ready
    cbz     r0, 2f                          @ not ready: not watched
    bl      sd_pv_open
    ldr     r1, =sd_pv_dip
    strb    r0, [r1]                        @ PVDO at the start
    movs    r0, #1                          @ watched
    b       3f
2:  movs    r0, #2                          @ not watched
3:  ldr     r1, =sd_pv_st
    strb    r0, [r1]
    pop     {r4, pc}
ENDFUNC sd_pv_arm

@ -----------------------------------------------------------------------------
@ sd_pv_close - D5b: end a watched sector or window and count it
@ In       : r0 = PVDO at its start (0 / 1), r1 = category 0..5
@ Out      : r0 = dip (pending bit 16 | PVDO now | PVDO at the start), r1 = PVDO now, r2 = level index of the
@            sector or window
@ Clobbers : r0-r3, r12, flags
@ Context  : main only (sd_pv_disarm, sd_pv_idle)
@ Note     : the watch ends (sd_pv_off); sd_pv_reads and, with a dip, sd_pv_dips of category and level counted
@            (saturating); the next level written to PLS now, so that it settles before the next sector or window.
@ -----------------------------------------------------------------------------
LFUNC sd_pv_close
    push    {r4, r5, r6, lr}
    mov     r4, r1                          @ r4 = category
    ldr     r2, =EXTI_PR
    ldr     r3, [r2]
    ubfx    r3, r3, #16, #1                 @ a fall below the level during the sector or window
    orrs    r0, r0, r3
    ldr     r1, =PWR_CSR
    ldr     r1, [r1]
    ubfx    r6, r1, #2, #1                  @ r6 = PVDO now
    orr     r5, r0, r6                      @ r5 = dip
    bl      sd_pv_off
    ldr     r2, =sd_pv_lvl
    ldrb    r3, [r2]                        @ r3 = level
    add     r1, r4, r4, lsl #1
    add     r1, r1, r3                      @ r1 = 3 * category + level
    ldr     r2, =sd_pv_reads
    add     r2, r2, r1, lsl #1              @ this category's and level's counter
    ldrh    r1, [r2]
    adds    r1, r1, #1
    lsrs    r12, r1, #16
    it      eq
    strheq  r1, [r2]                        @ saturating at 0xFFFF
    cbz     r5, 1f                          @ no dip
    ldrh    r1, [r2, #36]                   @ sd_pv_dips of the same category and level (36 bytes on)
    adds    r1, r1, #1
    lsrs    r12, r1, #16
    it      eq
    strheq  r1, [r2, #36]
1:  mov     r4, r3                          @ r4 = level of this sector or window
    adds    r3, r3, #1                      @ the next level
    cmp     r3, #3
    it      eq
    moveq   r3, #0
    ldr     r2, =sd_pv_lvl
    strb    r3, [r2]
    ldr     r2, =PWR_CR
    ldr     r1, [r2]
    bic     r1, r1, #0xe0
    adds    r3, r3, #4
    orr     r1, r1, r3, lsl #5
    str     r1, [r2]                        @ its PLS now, so that it settles before the next sector or window
    mov     r0, r5
    mov     r1, r6
    mov     r2, r4
    pop     {r4, r5, r6, pc}
ENDFUNC sd_pv_close

@ -----------------------------------------------------------------------------
@ sd_pv_disarm - D5 / D5b: end the watch of the sector just read or written (success, error or stall) and count it
@ In       : -
@ Out      : -
@ Clobbers : r0-r3, r12, flags
@ Context  : main only (disk_read, disk_write)
@ Note     : nothing armed: returns at once.  Watched: counted by sd_pv_close in the category kept by sd_pv_arm;
@            sd_pv_last = level | category << 2 | dip << 8 | PVDO now << 9 | bit 14.  Not watched: sd_pv_nw counted,
@            sd_pv_last with bits 15 and 14.
@ -----------------------------------------------------------------------------
LFUNC sd_pv_disarm
    ldr     r3, =sd_pv_st
    ldrb    r0, [r3]
    cmp     r0, #0
    beq     9f
    movs    r1, #0
    strb    r1, [r3]                        @ nothing armed any more
    cmp     r0, #1
    beq     1f
    ldr     r1, =sd_pv_nw                   @ not watched
    ldrh    r0, [r1]
    adds    r0, r0, #1
    lsrs    r2, r0, #16
    it      eq
    strheq  r0, [r1]                        @ saturating at 0xFFFF
    movw    r0, #0xc000
    ldr     r2, =sd_pv_last
    strh    r0, [r2]                        @ not watched: bits 15 and 14
9:  bx      lr
1:  push    {r4, lr}
    ldr     r1, =sd_pv_cat
    ldrb    r4, [r1]                        @ r4 = category 0..3
    ldr     r0, =sd_pv_dip
    ldrb    r0, [r0]                        @ PVDO at the start
    mov     r1, r4
    bl      sd_pv_close                     @ r0 = dip, r1 = PVDO now, r2 = level
    lsls    r1, r1, #9
    orr     r1, r1, r0, lsl #8
    orr     r1, r1, #0x4000
    orr     r1, r1, r4, lsl #2
    orrs    r1, r1, r2
    ldr     r2, =sd_pv_last
    strh    r1, [r2]                        @ level, category, dip, PVDO now, bit 14
    pop     {r4, pc}
ENDFUNC sd_pv_disarm

@ -----------------------------------------------------------------------------
@ sd_pv_idle - D5b: one 10 ms tick of the watch while the card is not accessed (sys/main.s step 4, after the 10 ms
@            flag of sys_tim2_isr was consumed)
@ In       : -
@ Out      : -
@ Clobbers : r0-r3, r12, flags
@ Context  : main only
@ Note     : sd_pv_ist 0 (closed: after reset, card access, STOP preparation, or a window dropped): 1, so that a PLS
@            written by the last sector or window has one tick (10 ms) to settle.  1: the window opens when the PVD
@            is ready (sd_pv_ready; else again at the next tick), PVDO and PF15 kept, state 2.  2: after
@            SD_PV_TICKS ticks (1 s) the window closes: PF15 changed during it: dropped uncounted; else counted in
@            category 4 + PF15 (sd_pv_close, which writes the next PLS); state 1.  Card access in between drops the
@            window (sd_pv_drop), so a counted window held no card access.
@ -----------------------------------------------------------------------------
    .equ SD_PV_TICKS, 100                   @ 10 ms ticks of one idle window (1 s)
FUNC sd_pv_idle
    ldr     r3, =sd_pv_ist
    ldrb    r0, [r3]
    cmp     r0, #1
    beq     1f
    bhi     2f
    movs    r0, #1                          @ closed: the window opens at the next tick
    strb    r0, [r3]
    bx      lr
1:  push    {r4, lr}
    bl      sd_pv_ready
    cbz     r0, 8f                          @ PVD switched on now or VREFINT not ready: again at the next tick
    bl      sd_pv_open
    ldr     r1, =sd_pv_idip
    strb    r0, [r1]                        @ PVDO at the start
    ldr     r1, =(GPIOF_BASE + GPIO_ODR)
    ldr     r1, [r1]
    ubfx    r1, r1, #15, #1
    ldr     r2, =sd_pv_ibt
    strb    r1, [r2]                        @ PF15 at the start
    movs    r1, #0
    ldr     r2, =sd_pv_itk
    strb    r1, [r2]
    movs    r1, #2
    ldr     r2, =sd_pv_ist
    strb    r1, [r2]                        @ open
8:  pop     {r4, pc}
2:  ldr     r1, =sd_pv_itk
    ldrb    r0, [r1]
    adds    r0, r0, #1
    strb    r0, [r1]
    cmp     r0, #SD_PV_TICKS
    it      lo
    bxlo    lr                              @ the window goes on
    push    {r4, lr}
    movs    r0, #1
    strb    r0, [r3]                        @ closed: the next window opens at the next tick
    ldr     r1, =(GPIOF_BASE + GPIO_ODR)
    ldr     r1, [r1]
    ubfx    r1, r1, #15, #1                 @ PF15 now
    ldr     r2, =sd_pv_ibt
    ldrb    r2, [r2]
    cmp     r1, r2
    beq     3f
    bl      sd_pv_off                       @ the module was switched during the window: dropped uncounted
    pop     {r4, pc}
3:  adds    r1, r1, #4                      @ category 4 (Bluetooth off) / 5 (on)
    ldr     r0, =sd_pv_idip
    ldrb    r0, [r0]
    bl      sd_pv_close
    pop     {r4, pc}
ENDFUNC sd_pv_idle

@ -----------------------------------------------------------------------------
@ sd_pv_stall - D5: end the watch of a stalled sector and keep its result for the diagnosis (STATUS 106)
@ In       : -
@ Out      : -
@ Clobbers : r0-r3, r12, flags
@ Context  : main only (disk_read)
@ -----------------------------------------------------------------------------
LFUNC sd_pv_stall
    push    {r4, lr}
    bl      sd_pv_disarm
    ldr     r1, =sd_pv_last
    ldrh    r0, [r1]
    ldr     r1, =sd_pv_snap
    strh    r0, [r1]
    pop     {r4, pc}
ENDFUNC sd_pv_stall
    .ltorg
    .endif                                  @ !SD_READ_ONLY

@ -----------------------------------------------------------------------------
@ sd_read_abort - D1: end a single-block read the card has not finished (disk_read, the card still in the data state
@ when the CMD13 polls ran out)
@ In       : -
@ Out      : -
@ Clobbers : r0-r3, flags (r4 saved)
@ Context  : main only
@ Note     : order (design D1, critique 4): every SDIO interrupt source masked first, so that no flag of the aborted
@            transfer reaches the handler after the retry has unmasked its sources (the handler would find no flag and
@            mask everything, and the retry would end on the hardware counters); then the data path off (SDIO_DCTRL = 0,
@            RM0038 29.9.8) and DMA2 channel 4 off (CCR EN, RM0038 11.4.3) with its flags cleared (IFCR bits 15..12);
@            the receive FIFO emptied (SDIO_FIFO read while STA RXDAVL, at most 32 words, the FIFO depth); CMD12 STOP
@            (the card goes from data to tran, PLS 4.3.1; the error bits of its answer are not used: the caller's CMD13
@            poll decides; D3, production build: the answer is recorded for the diagnosis, STATUS 66 .. 69); then
@            every static SDIO flag (ICR 0x5FF) and a pending SDIO interrupt (IRQ45, NVIC ICPR1 bit 13) cleared.
@ -----------------------------------------------------------------------------
LFUNC sd_read_abort
    push    {r4, lr}
    movw    r0, #0xc33a
    movs    r1, #0
    bl      sdio_it_config                  @ every SDIO interrupt source masked (as the handler does at its end)
    ldr     r1, =SDIO_BASE
    movs    r0, #0
    str     r0, [r1, #SDIO_DCTRL]           @ data path state machine off
    ldr     r1, =(DMA2_BASE + DMA_CH4_CCR)
    ldr     r0, [r1]
    bic     r0, r0, #1
    str     r0, [r1]                        @ DMA2 channel 4 off
    ldr     r1, =(DMA2_BASE + DMA_IFCR)
    mov     r0, #0xf000
    str     r0, [r1]                        @ its flags TE HT TC GIF cleared
    movs    r4, #32                         @ at most 32 words (the receive FIFO)
1:  ldr     r1, =SDIO_BASE
    ldr     r0, [r1, #SDIO_STA]
    tst     r0, #0x200000                   @ RXDAVL: a word in the receive FIFO
    beq     2f
    ldr     r0, [r1, #SDIO_FIFO]            @ read and dropped
    subs    r4, r4, #1
    bne     1b
2:  bl      sd_stop_transfer                @ CMD12
    .if !SD_READ_ONLY                       @ D3: the CMD12 answer recorded (production only)
    ldr     r1, =sd_dg_s_c12err
    strh    r0, [r1]                        @ its SD error code
    ldr     r2, =SDIO_BASE
    ldr     r0, [r2, #SDIO_RESPCMD]
    ldr     r1, =sd_dg_s_respcmd
    strh    r0, [r1]                        @ index of the last answer received (RM0038 29.9.5)
    ldr     r0, [r2, #SDIO_RESP1]
    ldr     r1, =sd_dg_s_r1lo
    strh    r0, [r1]
    lsrs    r0, r0, #16
    ldr     r1, =sd_dg_s_r1hi
    strh    r0, [r1]                        @ its card status (stale when CMD12 got no answer: sd_dg_s_c12err tells)
    .endif                                  @ !SD_READ_ONLY
    ldr     r1, =(SDIO_BASE + SDIO_ICR)
    movw    r0, #0x5ff
    str     r0, [r1]                        @ every static flag of the aborted transfer cleared
    ldr     r1, =(NVIC_ICPR0 + 4)
    mov     r0, #0x2000
    str     r0, [r1]                        @ a pending SDIO interrupt (IRQ45 = ICPR1 bit 13) cleared
    pop     {r4, pc}
ENDFUNC sd_read_abort
    .ltorg

FUNC disk_read
    push    {r4, r5, r6, r7, r8, lr}
    sub     sp, sp, #8                      @ [sp] = byte count argument of sd_read_block (8-byte aligned frame)
    movs    r7, #0
    str     r7, [sp, #4]                    @ D1: [sp+4] = 1 while the current sector is read again after a stall
    movs    r4, r0                          @ r4 = drive (unused; r4 is the DMA buffer of the block below)
    mov     r8, r1                          @ r8 = buffer
    movs    r5, r2                          @ r5 = first sector
    mov     r6, r3                          @ r6 = sectors left (FatFs R0.16 passes the count as UINT, IMP-29)
.Ldr_next:
    cmp     r6, #0
    beq     .Ldr_done                       @ nothing left: success (the diagnosis code makes cbz too short)
    tst     r8, #3                          @ OF-66: the DMA needs a word-aligned buffer
    ite     eq
    moveq   r4, r8                          @ aligned: the block goes straight to the caller's buffer
    ldrne   r4, =sd_bounce                  @ not aligned: into sd_bounce, copied out below
    ldr     r7, =SD_STATUS_POLLS            @ r7 = status polls (v2.05 0x08023F8C: 20000; IMP-41: x8 for 32 MHz)
    .if !SD_READ_ONLY
    movs    r0, #0                          @ kind: read
    bl      sd_pv_arm                       @ D5: the supply watched during this sector (also its read after a stall)
    .endif
    movs    r0, #0x200
    str     r0, [sp]                        @ block length 0x200 (5th argument)
    lsls    r2, r5, #9                      @ r2:r3 = 64-bit byte address = sector * 512 (sd_read_block turns it into the block
    lsrs    r3, r5, #23                     @ number for SDHC cards); OF-57: v2.05 sets the upper word to 0 (0x08023F98)
    movs    r0, #0
    ldr     r1, =sd_dma_end
    str     r0, [r1]                        @ OF-59: the DMA end flag of this block (sd_read_block clears only the SDIO flags)
    movw    r0, #0x23a
    ldr     r1, =(SDIO_BASE + SDIO_ICR)
    str     r0, [r1]                        @ OF-59: data error flags of SDIO_STA cleared, so that the test after the block sees
                                            @ only this block's errors
    mov     r0, r4
    mov     r1, r4                          @ v2.05 passes the buffer twice (0x08023F9A); OF-66: the DMA buffer of this block
    bl      sd_read_block
    .if !SD_READ_ONLY
    cmp     r0, #0                          @ D6: an error answer to CMD16 / CMD17 (sd_read_block switched the
    bne     .Ldr_cmd_fail                   @ interrupts, data path and DMA off again): no block is coming
    bl      sd_read_wait                    @ D8b: no CMD13 while the block is coming (ST's SD_WaitReadOperation order)
    .endif
    bl      sd_dg_start                     @ diagnosis: the polling begins
    .if !SD_READ_ONLY
    bl      sd_dg_p_clear                   @ D8: what the polling of this block sees, from zero
    .endif
.Ldr_poll:
    bl      sd_get_status                   @ 0 = card in the transfer state
    .if !SD_READ_ONLY
    bl      sd_dg_p_note                    @ D8: keep this poll's CMD13 answer (r0 kept)
    .endif
    cmp     r0, #0
    beq     .Ldr_end
    subs    r7, r7, #1                      @ 0x08023FA8
    cmp     r7, #0                          @ 0x08023FAA: kept although subs set the flags, so that one poll takes the
                                            @ v2.05 instruction count and the number of CMD13 commands per sector is v2.05's
    bne     .Ldr_poll                       @ at most 20000 polls (0x08023FAC)
    @ D1 (2026-12-13, a meter: a 128 GB card answered CMD13 with state data for 2.68 s after CMD17 and the next card
    @ session failed at open): the card is still in the data state.  Record the transfer state (sd_dg_end_state:
    @ diagnosis values 7..11 then hold the state of this stall), stop the transfer (sd_read_abort: CMD12 takes the card
    @ from data to tran, PLS 4.3.1) and read the same sector once more.  A second stall of the sector ends the call as
    @ before (2), with the card stopped, so the next card session starts from the transfer state.
    bl      sd_dg_end_state                 @ result unused: only the recorded state counts here
    .if !SD_READ_ONLY
    bl      sd_pv_stall                     @ D5: the supply watch of this sector ended and kept (STATUS 76)
    mov     r0, r5                          @ D8: the sector
    bl      sd_dg_stall_regs                @ D3: the SDIO and DMA registers of this stall (a second stall of the sector
                                            @ replaces those of the first)
    .endif
    bl      sd_read_abort
    ldr     r0, [sp, #4]
    cmp     r0, #0
    bne     .Ldr_stall_fail                 @ this sector stalled twice
    ldr     r7, =SD_STATUS_POLLS
2:  bl      sd_get_status                   @ the card back in the transfer state?
    cmp     r0, #0
    beq     3f
    subs    r7, r7, #1
    bne     2b
    .if !SD_READ_ONLY
    movw    r0, #0x104                      @ D3: the card did not come back to the transfer state after CMD12
    bl      sd_dg_note                      @ (production build: its own reason 4; the bootloader keeps 0x101)
    movs    r0, #2
    b       .Ldr_ret
    .else
    b       .Ldr_stall_fail
    .endif
3:  movs    r0, #1
    str     r0, [sp, #4]                    @ the sector is read once more
    ldr     r1, =sd_dg_stop
    ldrh    r0, [r1]
    adds    r0, r0, #1
    strh    r0, [r1]
    b       .Ldr_next                       @ r5 (sector), r6 (count) and r8 (buffer) unchanged
.Ldr_stall_fail:
    movw    r0, #0x101
    bl      sd_dg_note                      @ diagnosis: read, no transfer state (the sector stalled twice; bootloader
                                            @ build: also not back in the transfer state after CMD12)
    movs    r0, #2                          @ timeout: 2 as v2.05 (FatFs takes any value but 0 as a disk error)
    b       .Ldr_ret
    @ OF-59: the card has sent the block; wait for the SDIO data end and the DMA end, or an SDIO error (v2.05 takes the
    @ buffer as soon as the card is back in the transfer state and never looks at sd_transfer_error)
.Ldr_end:
    ldr     r7, =SD_STATUS_POLLS            @ at most SD_STATUS_POLLS polls (v2.05 20000, IMP-41: x8)
1:  ldr     r0, =sd_transfer_error
    ldrb    r0, [r0]
    cmp     r0, #0
    bne     .Ldr_flag                       @ CRC fail, timeout, overrun or start bit error: the data is not valid
    ldr     r0, =(SDIO_BASE + SDIO_STA)
    ldr     r0, [r0]
    movw    r1, #0x23a
    tst     r0, r1
    bne     .Ldr_flag                       @ the same errors flagged in SDIO_STA (the handler serves DATAEND first and then
                                            @ masks all sources, so an error flagged with DATAEND appears only here)
    ldr     r0, =sd_transfer_end
    ldr     r0, [r0]
    ldr     r1, =sd_dma_end
    ldr     r1, [r1]
    ands    r0, r0, r1
    bne     .Ldr_ok                         @ both ends seen: the block is in the buffer
    subs    r7, r7, #1
    bne     1b
    @ the end wait ran out without an error: record the state, then take the block if the hardware counters show it
    @ complete: SDIO_DCOUNT = 0 (every byte received, RM0038 29.9.10) and DMA2 channel 4 CNDTR = 0 (every word moved to
    @ the buffer, RM0038 11.4.4), no data error flag in SDIO_STA.  On a meter this wait ran out with SDIO_STA = 0 and
    @ no error code (2026-11-04) while the file read back on a computer was intact.
    bl      sd_dg_end_state
    cbz     r0, .Ldr_ok_recov
    movw    r0, #0x103
    bl      sd_dg_note                      @ diagnosis: read, data end or DMA end not seen within the polls
    b       .Ldr_err
.Ldr_ok_recov:
    ldr     r1, =sd_dg_recov
    ldrh    r0, [r1]
    adds    r0, r0, #1
    strh    r0, [r1]
    b       .Ldr_ok
    .if !SD_READ_ONLY
.Ldr_cmd_fail:
    movw    r0, #0x105
    bl      sd_dg_note                      @ diagnosis: read, the card refused the read command (D6, reason 5)
    b       .Ldr_err
    .endif
.Ldr_flag:
    movw    r0, #0x102
    bl      sd_dg_note                      @ diagnosis: read, SDIO error
.Ldr_err:
    .if !SD_READ_ONLY
    bl      sd_pv_disarm                    @ D5: the supply watch of this sector ended and counted
    .endif
    movs    r0, #1                          @ RES_ERROR
    b       .Ldr_ret
.Ldr_ok:
    .if !SD_READ_ONLY
    bl      sd_pv_disarm                    @ D5: the supply watch of this sector ended and counted
    .endif
    movs    r0, #0
    str     r0, [sp, #4]                    @ D1: the retry flag is cleared for the next sector
    cmp     r4, r8
    beq     1f
    mov     r0, r8                          @ OF-66: the block came into sd_bounce: copy it to the caller's buffer
    mov     r1, r4
    bl      sd_copy512
1:  add     r8, r8, #0x200                  @ next 512 bytes of the buffer
    adds    r5, r5, #1                      @ next sector
    subs    r6, r6, #1
    b       .Ldr_next
.Ldr_done:
    movs    r0, #0
.Ldr_ret:
    add     sp, sp, #8
    pop     {r4, r5, r6, r7, r8, pc}
    .ltorg
ENDFUNC disk_read

    .if !SD_READ_ONLY                       @ the card write path (not in the read-only bootloader build)
@ -----------------------------------------------------------------------------
@ disk_write - write r3 sectors to the SD card (FatFs disk_write)
@ Replaces  : 0x08023FB8 FUN_08023FB8 (v2.05), called by fat_move_window, fat_f_read, fat_f_write, fat_f_sync, fat_f_lseek, fat_sync_fs
@ In        : r0 = drive, r1 = buffer, r2 = first sector number, r3 = sector count (strict image: u8, as the BYTE of
@             FatFs R0.08a; production image: the UINT of FatFs R0.16, IMP-29)
@ Out       : r0 = 0 ok, 2 the card did not return to the transfer state within 20000 CMD13 polls, 1 (RES_ERROR) the block was
@             rejected (OF-59)
@ Clobbers  : r0-r3, flags (v2.05 regeffects.txt; r4-r11 preserved)
@ Context   : main only
@ RAM       : uses the SD driver state (sd_stop_condition, sd_transfer_end, sd_dma_end, sd_transfer_error)
@ Spec      : v2.05 listing 0x08023FB8..0x0802402D
@ Note      : one sector at a time: sd_write_blocks (CMD16 512, CMD55, ACMD23 with one block, CMD25, data by DMA2 channel 4),
@             sd_wait_write (waits for the end of the data and sends CMD12), then CMD13 polling (sd_get_status).
@ Deviation : OF-57: the 64-bit byte address (v2.05 computes it in 32 bits, wrong past 4 GiB).  OF-59: v2.05 looks at neither the
@             SDIO error code (sd_transfer_error) nor the return value of sd_wait_write, so a block the card rejected (negative CRC
@             status token) counted as written and was only noticed, if at all, by the read-back verification of the log
@             (log_verify_file) or of cal.bin; the port keeps v2.05's sequence (the card is polled back to the transfer state) and
@             then returns RES_ERROR for such a block.
@ -----------------------------------------------------------------------------
FUNC disk_write
    push.w  {r4, r5, r6, r7, r8, r9, r10, r11, lr}@ 08023FB8 push {r4, r5, r6, r7, r8, r9, r10, r11, lr}
    sub     sp, #0xc                        @ 08023FBC sp -= 0xc
    mov     r11, r0                         @ 08023FBE r11 = r0
    mov     r10, r1                         @ 08023FC0 r10 = r1
    movs    r5, r2                          @ 08023FC2 r5 = r2
    movs    r6, r3                          @ 08023FC4 r6 = r3
    movs    r7, #0                          @ 08023FC6 r7 = 0
    movs.w  r8, #0                          @ 08023FC8 r8 = 0
    movs    r4, #0                          @ 08023FCC r4 = 0
    movs    r0, #0                          @ 08023FCE r0 = 0
    movs    r7, r0                          @ 08023FD0 r7 = r0
    ldr     r1, =sd_wr_try
    strb    r0, [r1]                        @ IMP-40: no failed attempt of this block yet
    @ loop over the sectors: buffer offset 512 * i, 64-bit byte address (first sector + i) * 512
.Ldisk_write_3FD2:                      @ v2.05 0x08023FD2, reached from 0x08024026
    cmp     r7, r6                          @ 08023FD4 compare r7 with r6
    bhs     .Ldisk_write_4028               @ 08023FD6 if (r7 >=u r6) goto 0x8024028
    mov.w   r0, #0x200                      @ 08023FD8 r0 = 0x200
    mul     r0, r0, r7                      @ 08023FDC r0 = r0 * r7
    add     r0, r10                         @ 08023FE0 r0 += r10
    mov     r8, r0                          @ 08023FE2 r8 = r0
    tst     r8, #3                          @ OF-66: the DMA needs a word-aligned buffer
    beq     2f
    ldr     r0, =sd_bounce                  @ not aligned: the sector is copied into sd_bounce and written from there
    mov     r1, r8
    bl      sd_copy512
    ldr     r8, =sd_bounce
2:
    movs    r0, #1                          @ kind: write
    bl      sd_pv_arm                       @ D5b: the supply watched during this block (also its repeat, IMP-40)
    adds    r1, r5, r7                      @ r1 = sector of this block (first sector + i)
    ldr     r0, =sd_cur_sec
    str     r1, [r0]                        @ diagnosis: the block and its DMA source (sd_dg_wtimeout)
    str     r8, [r0, #4]                    @ sd_cur_buf follows sd_cur_sec
    lsls    r4, r1, #9                      @ r4 = low word of the byte address sector * 512
    lsrs    r1, r1, #23                     @ r1 = upper word (OF-57: v2.05 computes (first << 9) + 512 * i in 32 bits,
                                            @ 0x08023FE4..0x08023FEA, and passes 0 as the upper word, 0x08023FFC)
    movs    r0, #1                          @ 08023FF0 r0 = 1
    str     r0, [sp, #4]                    @ 08023FF2 u32 [sp+0x4] = r0
    mov.w   r0, #0x200                      @ 08023FF4 r0 = 0x200
    str     r0, [sp]                        @ 08023FF8 u32 [sp] = r0
    movs    r2, r4                          @ 08023FFA r2 = r4
    movs    r3, r1                          @ r3 = upper word of the byte address (OF-57)
    mov     r0, r8                          @ 08023FFE r0 = r8
    @ start the write (CMD16, CMD55, ACMD23, CMD25) and the DMA
    bl      sd_write_blocks                 @ 08024000 call sd_write_blocks
    @ wait for the end of the transfer, send CMD12
    bl      sd_wait_write                   @ 08024004 call sd_wait_write
    ldr     r1, =sd_dg_wait
    strb    r0, [r1]                        @ diagnosis: result of the wait (4 = ran out of polls)
    ldr     r1, =sd_transfer_error
    ldrb    r1, [r1]
    orrs    r0, r0, r1
    str     r0, [sp, #8]                    @ OF-59: [sp+8] = non-zero when sd_wait_write failed or the SDIO reported an error
                                            @ (CRC status token negative, timeout, underrun); the card is still polled below
    bl      sd_dg_start                     @ diagnosis: the polling begins
    ldr     r0, =SD_STATUS_POLLS            @ 08024008 (v2.05 20000; IMP-41: x8 for the 32 MHz card-session clock)
    mov     r9, r0                          @ 0802400C r9 = r0
    @ poll the card state with CMD13 up to 20000 times: transfer state = ready
.Ldisk_write_400E:                      @ v2.05 0x0802400E, reached from 0x0802401E
    bl      sd_get_status                   @ 0802400E call sd_get_status
    cmp     r0, #0                          @ 08024012 compare r0 with 0
    beq     .Ldisk_write_4024               @ 08024014 if (r0 == 0) goto 0x8024024
    subs.w  r9, r9, #1                      @ 08024016 r9 = r9 - 1
    cmp.w   r9, #0                          @ 0802401A compare r9 with 0
    bne     .Ldisk_write_400E               @ 0802401E if (r9 != 0) goto 0x802400E
    bl      sd_pv_disarm                    @ D5b: the supply watch of this block ended and counted
    movw    r0, #0x201
    bl      sd_dg_note                      @ diagnosis: write, no transfer state
    movs    r0, #2                          @ 08024020 r0 = 2
    b       .Ldisk_write_402A               @ 08024022 goto 0x802402A
.Ldisk_write_4024:                      @ v2.05 0x08024024, reached from 0x08024014
    bl      sd_pv_disarm                    @ D5b: the supply watch of this block ended and counted (programming done)
    ldr     r0, [sp, #8]
    cbz     r0, 1f
    @ IMP-40: the busy wait only ran out of time (sd_wait_write 4: no SDIO error, CMD12 answered) and the card is back in
    @ the transfer state: a card may stay busy longer than the 600 ms wait (on a meter, 2026-11-05, a 32 GB card during
    @ f_mkfs: wait 4, then status 0x00000900 tran, READY_FOR_DATA; the format stopped and left the card without a file
    @ system).  ACMD22 tells whether the block was written; only 1 block written counts as done.
    ldr     r0, =sd_dg_wait
    ldrb    r0, [r0]
    cmp     r0, #4
    bne     3f
    ldr     r0, =sd_transfer_error
    ldrb    r0, [r0]
    cbnz    r0, 3f
    bl      sd_num_wr_blocks
    uxtb    r2, r1
    orr     r2, r2, r0, lsl #8
    orr     r2, r2, #0x8000                 @ marks an answer
    ldr     r3, =sd_dg_a22
    strh    r2, [r3]                        @ diagnosis: SD error << 8 | count
    cbnz    r0, 3f
    cmp     r1, #1
    bne     3f
    ldr     r1, =sd_dg_late
    ldrh    r0, [r1]
    adds    r0, r0, #1
    strh    r0, [r1]                        @ diagnosis: a late block confirmed by the card
    b       1f
3:  ldr     r0, =sd_dg_wait
    ldrb    r0, [r0]
    cmp     r0, #4
    bne     4f                              @ only a wait that ran out is repeated (a CRC error stays as before, OF-59)
    ldr     r0, =sd_transfer_error
    ldrb    r0, [r0]
    cbnz    r0, 4f
    ldr     r1, =sd_wr_try
    ldrb    r0, [r1]
    adds    r0, r0, #1
    strb    r0, [r1]
    cmp     r0, #SD_WR_TRIES
    bhs     4f
    @ IMP-40: the card is back in the transfer state (the polling above ended there): the same block is written again;
    @ writing a sector twice leaves what the second write wrote, and FatFs (f_mkfs above all) does not repeat a failed call
    ldr     r1, =sd_dg_retry
    ldrh    r0, [r1]
    adds    r0, r0, #1
    strh    r0, [r1]                        @ diagnosis: one more repeated block
    b       .Ldisk_write_3FD2
4:  ldr     r0, =sd_dg_wait
    ldrb    r0, [r0]
    cmp     r0, #0
    ite     ne
    movwne  r0, #0x202                      @ diagnosis: write, sd_wait_write ran out of polls or CMD12 failed
    movweq  r0, #0x203                      @ diagnosis: write, SDIO error code
    bl      sd_dg_note
    movs    r0, #1                          @ OF-59: the block was not written: RES_ERROR
    b       .Ldisk_write_402A
1:  adds    r7, r7, #1                      @ 08024024 r7 = r7 + 1
    movs    r0, #0
    ldr     r1, =sd_wr_try
    strb    r0, [r1]                        @ the next block starts without a failed attempt
    b       .Ldisk_write_3FD2               @ 08024026 goto 0x8023FD2
.Ldisk_write_4028:                      @ v2.05 0x08024028, reached from 0x08023FD6
    movs    r0, #0                          @ 08024028 r0 = 0
.Ldisk_write_402A:                      @ v2.05 0x0802402A, reached from 0x08024022
    pop.w   {r1, r2, r3, r4, r5, r6, r7, r8, r9, r10, r11, pc}@ 0802402A pop {r1, r2, r3, r4, r5, r6, r7, r8, r9, r10, r11, pc}
ENDFUNC disk_write
    .endif                                  @ !SD_READ_ONLY

@ -----------------------------------------------------------------------------
@ sd_copy512 - copy one sector (512 bytes) between any two addresses, byte by byte (OF-66)
@ In       : r0 = destination, r1 = source
@ Out      : -
@ Clobbers : r0-r3, flags
@ Context  : main only (disk_read, disk_write)
@ -----------------------------------------------------------------------------
LFUNC sd_copy512
    mov     r2, #512
1:  ldrb    r3, [r1], #1
    strb    r3, [r0], #1
    subs    r2, r2, #1
    bne     1b
    bx      lr
ENDFUNC sd_copy512
    .ltorg

    .if !SD_READ_ONLY                       @ get_fattime and disk_ioctl: only the write path
@ -----------------------------------------------------------------------------
@ get_fattime - time stamp of the file being created or written (FatFs get_fattime)
@ Replaces  : 0x0802402E FUN_0802402E (v2.05), called by fat_f_open and fat_f_sync
@ In        : -
@ Out       : r0 = FAT date << 16 | FAT time from the calendar copy of the clock chip: date = (year + 20) << 9 | month << 5 | day
@             (year counted from 1980, the copy from 2000), time = hour << 11 | minute << 5 | second / 2 (as log_set_file_time);
@             0x00210000 (1980-01-01 00:00:00, the first FAT date) while the copy holds no valid date (month 0 or above 12,
@             day 0 or above 31: the clock chip has not been read yet)
@ Clobbers  : r0, flags (r1-r3 kept: v2.05 regeffects.txt, the callers keep values in them)
@ Context   : main only
@ Spec      : v2.05 listing 0x0802402E..0x08024031 and literal 0x08024034; FatFs R0.08a get_fattime; FAT date / time format
@ Deviation : OF-58 (ORIGINAL_FIRMWARE_ISSUES.md): v2.05 returns the constant 0x3449B3C0 of FatFs's sample code (2006-02-09
@             22:30:00).  f_open writes it as the creation time of every file and f_sync as the modification time; log_set_file_time
@             corrects only the modification time after a log session, so every file showed a 2006 creation date, and a file
@             whose session ended without that correction (power cut) also a 2006 modification date.
@ -----------------------------------------------------------------------------
FUNC get_fattime
    push    {r1, r2, r3, lr}
    ldr     r3, =v_200080D7                 @ calendar copy: year (from 2000), month, day, hour, minute, second at +0..+5
    ldrb    r1, [r3, #1]                    @ month
    subs    r2, r1, #1
    cmp     r2, #11
    bhi     .Lgft_none                      @ month not 1..12
    ldrb    r2, [r3, #2]                    @ day
    subs    r0, r2, #1
    cmp     r0, #30
    bhi     .Lgft_none                      @ day not 1..31
    ldrb    r0, [r3, #0]                    @ year from 2000
    adds    r0, r0, #20                     @ from 1980
    lsls    r0, r0, #9
    orr     r0, r0, r1, lsl #5
    orrs    r0, r0, r2                      @ r0 = FAT date
    ldrb    r1, [r3, #3]                    @ hour
    ldrb    r2, [r3, #4]                    @ minute
    lsls    r1, r1, #11
    orr     r1, r1, r2, lsl #5
    ldrb    r2, [r3, #5]                    @ second
    orr     r1, r1, r2, lsr #1              @ r1 = FAT time
    orr     r0, r1, r0, lsl #16
    pop     {r1, r2, r3, pc}
.Lgft_none:
    mov     r0, #0x00210000                 @ 1980-01-01 00:00:00
    pop     {r1, r2, r3, pc}
ENDFUNC get_fattime
    .ltorg

@ -----------------------------------------------------------------------------
@ disk_ioctl - disk control (FatFs disk_ioctl)
@ Replaces  : 0x08024038 FUN_08024038 (v2.05), called by fat_sync_fs
@ In        : r0 = drive, r1 = command (0 sync, 1 sector count, 2 sector size, 3 erase block size), r2 = result pointer
@ Out       : r0 = 0
@ Clobbers  : r0-r1, r3, flags (v2.05 regeffects.txt; r4-r11 preserved)
@ Context   : main only
@ Spec      : v2.05 listing 0x08024038..0x08024073
@ Note      : command 0 does nothing; command 1 stores the card's sector count (IMP-32; v2.05: the constant 0x20000), command 2
@             the halfword 0x200, command 3 the word 0x20.
@ -----------------------------------------------------------------------------
FUNC disk_ioctl
    push    {r4}                            @ 08024038 push {r4}
    movs    r3, r0                          @ 0802403A r3 = r0
    movs    r0, #0                          @ 0802403C r0 = 0
    uxtb    r1, r1                          @ 0802403E r1 = u8(r1)
    cmp     r1, #1                          @ 08024040 compare r1 with 1
    beq     .Ldisk_ioctl_404E               @ 08024042 if (r1 == 1) goto 0x802404E
    blo     .Ldisk_ioctl_406E               @ 08024044 if (r1 <u 1) goto 0x802406E
    cmp     r1, #3                          @ 08024046 compare r1 with 3
    beq     .Ldisk_ioctl_4066               @ 08024048 if (r1 == 3) goto 0x8024066
    blo     .Ldisk_ioctl_405A               @ 0802404A if (r1 <u 3) goto 0x802405A
    b       .Ldisk_ioctl_406E               @ 0802404C goto 0x802406E
.Ldisk_ioctl_404E:                      @ v2.05 0x0802404E, reached from 0x08024042
    @ IMP-32: the card's sector count (capacity / 512 from sd_card_info, filled by sd_get_card_info at every bring-up):
    @ f_mkfs sizes the volume by it.  v2.05 stored the constant 0x20000 here (no caller of R0.08a used it).
    ldr     r4, =sd_card_info
    ldrd    r0, r4, [r4, #0x48]             @ capacity in bytes (u64)
    lsrs    r0, r0, #9
    orr     r4, r0, r4, lsl #23             @ sectors = capacity >> 9 (32 bits: up to 2 TiB, FF_LBA64 0)
    movs    r0, #0
    str     r4, [r2]                        @ u32 [r2] = sector count
    movs    r4, #0                          @ 08024054 r4 = 0
    movs    r0, r4                          @ 08024056 r0 = r4
    b       .Ldisk_ioctl_406E               @ 08024058 goto 0x802406E
.Ldisk_ioctl_405A:                      @ v2.05 0x0802405A, reached from 0x0802404A
    mov.w   r4, #0x200                      @ 0802405A r4 = 0x200
    strh    r4, [r2]                        @ 0802405E u16 [r2] = r4
    movs    r4, #0                          @ 08024060 r4 = 0
    movs    r0, r4                          @ 08024062 r0 = r4
    b       .Ldisk_ioctl_406E               @ 08024064 goto 0x802406E
.Ldisk_ioctl_4066:                      @ v2.05 0x08024066, reached from 0x08024048
    movs    r4, #0x20                       @ 08024066 r4 = 0x20
    str     r4, [r2]                        @ 08024068 u32 [r2] = r4
    movs    r4, #0                          @ 0802406A r4 = 0
    movs    r0, r4                          @ 0802406C r0 = r4
.Ldisk_ioctl_406E:                      @ v2.05 0x0802406E, reached from 0x08024044, 0x0802404C, 0x08024058, 0x08024064
    uxtb    r0, r0                          @ 0802406E r0 = u8(r0)
    pop     {r4}                            @ 08024070 pop {r4}
    bx      lr                              @ 08024072 return
ENDFUNC disk_ioctl
    .ltorg
    .endif



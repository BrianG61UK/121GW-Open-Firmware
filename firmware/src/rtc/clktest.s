@ =============================================================================
@ clktest.s - RTC: the clock chip test, run only when an app starts it (DESIGN.md 10 IMP-77, FEATURES.md 2.55,
@ GitHub issue 52)
@
@ Owner 2026-12-29: a Clock test button in the apps; the test also in the meter, "only gets activated when we run teh
@ test from teh comanion and test gets disabled after so we dont waste cpu cycles", "the full chiop test".
@
@ The chip.  The time is kept by the NJU6350 U7 with its own crystal X4 (32.768 kHz / 5 ppm, schematic "RTC Circuit");
@ U7 pin 1 FOUT is not connected (marked x), so its crystal cannot be timed directly.  The datasheet (inputs/docs)
@ says a write (RW = 1) stops the timer and clears the divider and a read does not, so this test only reads.
@
@ What the test does (meter API, ble/bfapi.s):
@   0x1D CLKTEST, payload 1 byte: 0 = start (a start while a test runs starts it again), 1 = stop.  Refused (status 3)
@        while logging: a card session switches the run clock and the TIM2 prescaler (sys/clock.s), which would
@        distort the time base.  Answer: status 0, field CT_VERSION, no data.
@   0x1E CLKRESULT, no payload.  Answer: status 0x20 (no data) when no test has run since power-on, status 0x26 with
@        field = steps counted so far while it runs, status 0 with field CT_VERSION and the result when it has ended.
@ At the start the seven registers (year 2, month 4, date 6, day of week 8, hour 10, minute 12, second 14) are read
@ twice; a pair that differs is read again once (a seconds rollover between the two reads gives one difference), a
@ pair that still differs counts as a mismatch, a value outside its range (BCD digits, the field's range) as invalid.
@ Day of week has 4 valid bits (DC W2 W1 W0): W 1..7, DC (bit 3) = the chip's low-supply flag, latched until its next
@ power-up or clock setting.
@ Then the speed: main.s step 4 reads the seconds register every 10 ms pass (fn_080100C4 -> rtc_sec_last); ct_step,
@ called right after it, takes a timestamp at each change: t = ct_ticks * 161 + TIM2_CNT (TIM2 PSC 260, ARR 160:
@ one count = 261 MSI cycles, sys/main.s sys_tim2_base).  ct_ticks is this module's own u32 tick counter, counted by
@ ct_tim_tick in sys_tim2_isr only while a test runs (the 10 ms counter v_20007FC6 is u16 and zeroed in CAP mode).
@ The first change starts the timing; each next one gives an interval, checked to be the next second, stored in ms.
@ Ends (ct_reason): 0 CT_STEPS steps; 1 no change for CT_EDGE_TICKS (stopped, or more than 5x slow); 2 CT_LIMIT_TICKS
@ since the start; 3 stopped by the app; 4 the run clock was switched (sys_clock_select); 5 the clock chip was written
@ (fn_0801016C: set-clock frame, date / time pages); 6 the meter went to STOP.  Then nothing runs any more.
@ Main loop stalls: the largest gap between two ct_step calls (ticks) is reported; a change seen after a gap of more
@ than CT_GAP_TICKS is not judged as a wrong step (a second that passes during the gap is not seen).
@ Accuracy: an edge is seen within one 10 ms pass, so the total of n steps is good to about 20 ms / n seconds; the
@ reference is the trimmed MSI frequency that sys/msical.s found against the HSE crystal at the last power-on or wake
@ (ck_hz, used when ck_status is OK or UNDO, else the nominal 4194304 Hz), whose temperature drift since then is not
@ known.
@
@ Result data (little-endian, at bfx_ans + 9): [0] CT_VERSION, [1] end reason, [2] n steps, [3] steps that were not
@ the next second, [4] steps longer than 1.5 s, [5] read mismatches, [6] invalid values, [7] DC, [8..14] the first
@ reads of registers 2, 4, 6, 8 (4 bits), 10, 12, 14 (raw BCD), [15] ck_status, [16..19] the MSI Hz used, [20..23]
@ the total of the n intervals in TIM2 counts, [24..25] longest interval ms, [26..27] shortest interval ms, [28..29]
@ largest gap between two passes in ticks, [30..] n intervals in ms (u16).  30 + 2 * CT_STEPS = 150 bytes at most.
@
@ Cost when no test runs: one load and compare in ct_step (each 10 ms pass) and in ct_tim_tick (each TIM2 tick).
@ Nothing is written to the NJU6350, the EEPROM or the flash; the variables are in .bss_port (from 0x20008100), clear of
@ the calibration, serial and option RAM.
@
@ Context: main only, except ct_tim_tick (TIM2 interrupt).
@ =============================================================================
    .syntax unified
    .cpu cortex-m3
    .thumb
    .include "macros.inc"
    .include "hw.inc"
    .include "ram_v205.inc"
    .include "config.inc"
    .include "key.inc"

    .equ rtc_sec_last,      v_2000023D      @ last seconds register value read by fn_080100C4 (rtc/nju6350.s)

    .equ CT_VERSION,        1
    .equ CT_STEPS,          60              @ seconds timed
    .equ CT_TIM_COUNTS,     161             @ TIM2 counts per tick (ARR 160)
    .equ CT_TIM_PSC1,       261             @ MSI cycles per TIM2 count (PSC 260)
    .equ CT_EDGE_TICKS,     499             @ 5 s at 99.81 ticks per second: no change for this long ends the test
    .equ CT_LIMIT_TICKS,    14972           @ 150 s: the whole test at most
    .equ CT_GAP_TICKS,      5               @ a pass gap above this: the change is not judged as a wrong step
    .equ CT_LONG_MS,        1500            @ a step longer than this is counted as long
    .equ CT_NOM_HZ,         4194304         @ MSI range 6 nominal
    .equ CT_ST_BUSY,        0x26            @ answer status while the test runs
    .equ CT_ST_NONE,        0x20            @ answer status before any test
    .equ CT_ST_NOTALLOWED,  3
    .equ CT_DATA_HEAD,      30              @ bytes before the intervals

    .equ CT_R_DONE,         0
    .equ CT_R_STALL,        1
    .equ CT_R_LIMIT,        2
    .equ CT_R_STOP,         3
    .equ CT_R_CLOCK,        4
    .equ CT_R_WRITE,        5
    .equ CT_R_SLEEP,        6

    .section .bss_port.clktest, "aw", %nobits
    .balign 4
    .global ct_ticks
ct_ticks:       .space 4                   @ TIM2 ticks since the start (ct_tim_tick, only while running)
ct_t_prev:      .space 4                    @ timestamp of the last change (TIM2 counts)
ct_total:       .space 4                    @ sum of the intervals (TIM2 counts)
ct_hz:          .space 4                    @ MSI Hz used for the ms values
ct_edge_tick:   .space 4                    @ ct_ticks at the last change (or at the start)
ct_pass_tick:   .space 4                    @ ct_ticks at the last ct_step call
ct_iv:          .space 2 * CT_STEPS         @ the intervals in ms
ct_max_ms:      .space 2
ct_min_ms:      .space 2
ct_maxgap:      .space 2                    @ largest gap between two ct_step calls (ticks)
    .global ct_state
ct_state:       .space 1                    @ 0 never run, 1 running, 2 ended
ct_reason:      .space 1
ct_n:           .space 1                    @ intervals stored
ct_wrong:       .space 1                    @ steps that were not the next second
ct_long:        .space 1                    @ steps longer than CT_LONG_MS
ct_mismatch:    .space 1
ct_invalid:     .space 1
ct_dc:          .space 1
ct_regs:        .space 7                    @ first reads of registers 2, 4, 6, 8, 10, 12, 14
ct_sec_last:    .space 1                    @ seconds value at the last change seen
ct_started:     .space 1                    @ 1 once the first change started the timing
ct_ckst:        .space 1                    @ ck_status at the start

    .section .rodata.clktest, "a", %progbits
@ register number, highest valid value (binary), lowest valid value; day of week (8) is handled on its own
ct_reg_tab:
    .byte 2, 99, 0
    .byte 4, 12, 1
    .byte 6, 31, 1
    .byte 8, 7, 1
    .byte 10, 23, 0
    .byte 12, 59, 0
    .byte 14, 59, 0

    .section .text.rtc.clktest, "ax", %progbits

@ -----------------------------------------------------------------------------
@ ct_tim_tick - count a TIM2 tick while a test runs
@ Context  : TIM2 interrupt (sys_tim2_isr)
@ Clobbers : r0, r1, flags
@ -----------------------------------------------------------------------------
FUNC ct_tim_tick
    ldr r0, =ct_state
    ldrb r0, [r0]
    cmp r0, #1
    bne 1f
    ldr r1, =ct_ticks
    ldr r0, [r1]
    adds r0, r0, #1
    str r0, [r1]
1:  bx lr
ENDFUNC ct_tim_tick

@ -----------------------------------------------------------------------------
@ ct_now - r0 = timestamp in TIM2 counts (ct_ticks * 161 + TIM2_CNT), r1 = ct_ticks as used
@ Clobbers : r0-r3, flags
@ Note     : CNT is read first; if the update flag is pending (the interrupt has not counted the tick yet) and CNT is
@            in the lower half, the tick has already passed: one tick more.
@ -----------------------------------------------------------------------------
LFUNC ct_now
    CRIT_ENTER r3
    ldr r2, =TIM2_BASE
    ldrh r0, [r2, #TIM_CNT]                 @ r0 = CNT
    ldrh r1, [r2, #TIM_SR]                  @ r1 = SR
    ldr r2, =ct_ticks
    ldr r2, [r2]                            @ r2 = ticks
    CRIT_EXIT r3
    tst r1, #TIM_SR_UIF
    beq 1f
    cmp r0, #(CT_TIM_COUNTS / 2)
    bhs 1f
    adds r2, r2, #1                         @ the tick has passed, the interrupt has not run yet
1:  mov r1, r2
    movs r3, #CT_TIM_COUNTS
    mla r0, r2, r3, r0                      @ r0 = ticks * 161 + CNT
    bx lr
ENDFUNC ct_now

@ -----------------------------------------------------------------------------
@ ct_end - end a running test with the reason r0
@ Clobbers : r1, r2, flags
@ -----------------------------------------------------------------------------
LFUNC ct_end
    ldr r1, =ct_reason
    strb r0, [r1]
    movs r1, #2
    ldr r2, =ct_state
    strb r1, [r2]
    bx lr
ENDFUNC ct_end

@ -----------------------------------------------------------------------------
@ ct_abort_clock / ct_abort_write / ct_abort_sleep - end a running test (reason 4 / 5 / 6); nothing when none runs
@ Clobbers : flags only (r0-r3, r12 saved: called at the entry of sys_clock_select, fn_0801016C, enter_stop_and_reinit)
@ -----------------------------------------------------------------------------
FUNC ct_abort_clock
    push {r0, r1, r2, r3, r12, lr}
    movs r0, #CT_R_CLOCK
    b ct_abort_common
ENDFUNC ct_abort_clock

FUNC ct_abort_write
    push {r0, r1, r2, r3, r12, lr}
    movs r0, #CT_R_WRITE
    b ct_abort_common
ENDFUNC ct_abort_write

FUNC ct_abort_sleep
    push {r0, r1, r2, r3, r12, lr}
    movs r0, #CT_R_SLEEP
    b ct_abort_common
ENDFUNC ct_abort_sleep

LFUNC ct_abort_common
    ldr r1, =ct_state
    ldrb r1, [r1]
    cmp r1, #1
    bne 1f
    bl ct_end
1:  pop {r0, r1, r2, r3, r12, pc}
ENDFUNC ct_abort_common

@ -----------------------------------------------------------------------------
@ ct_bcd_next - r0 = the BCD second after the BCD second r0 (0x59 -> 0x00)
@ Clobbers : r0, r1, flags
@ -----------------------------------------------------------------------------
LFUNC ct_bcd_next
    cmp r0, #0x59
    bne 1f
    movs r0, #0
    bx lr
1:  and r1, r0, #0x0F
    cmp r1, #9
    bne 2f
    adds r0, r0, #7                         @ x9 -> (x+1)0
    bx lr
2:  adds r0, r0, #1
    bx lr
ENDFUNC ct_bcd_next

@ -----------------------------------------------------------------------------
@ ct_bcd_value - r0 = binary value of the BCD byte r0, or 255 when a digit is above 9
@ Clobbers : r0, r1, flags
@ -----------------------------------------------------------------------------
LFUNC ct_bcd_value
    and r1, r0, #0x0F
    cmp r1, #9
    bhi 1f
    lsrs r0, r0, #4
    cmp r0, #9
    bhi 1f
    add r0, r0, r0, lsl #2                  @ r0 = tens * 5
    add r0, r1, r0, lsl #1                  @ r0 = tens * 10 + units
    bx lr
1:  movs r0, #255
    bx lr
ENDFUNC ct_bcd_value

@ -----------------------------------------------------------------------------
@ ct_read_twice - r0 = register r0 read; a second read must give the same value (once more on a difference)
@ Out      : r0 = value (first read of the agreeing pair, or of the last pair), ct_mismatch counted
@ Clobbers : r0-r3, r12, flags
@ -----------------------------------------------------------------------------
LFUNC ct_read_twice
    push {r4, r5, r6, lr}
    mov r4, r0                              @ r4 = register
    movs r6, #2                             @ r6 = pairs left
1:  mov r0, r4
    bl rtc_read_reg
    mov r5, r0                              @ r5 = first read
    mov r0, r4
    bl rtc_read_reg
    cmp r0, r5
    beq 2f                                  @ the pair agrees
    subs r6, r6, #1
    bne 1b                                  @ once more: a seconds rollover between the reads gives one difference
    ldr r1, =ct_mismatch
    ldrb r2, [r1]
    adds r2, r2, #1
    strb r2, [r1]
2:  mov r0, r5
    pop {r4, r5, r6, pc}
ENDFUNC ct_read_twice

@ -----------------------------------------------------------------------------
@ ct_regcheck - read and check the seven registers into ct_regs, ct_mismatch, ct_invalid, ct_dc
@ Clobbers : r0-r3, r12, flags
@ -----------------------------------------------------------------------------
LFUNC ct_regcheck
    push {r4, r5, r6, r7, lr}
    ldr r4, =ct_reg_tab
    ldr r5, =ct_regs
    movs r6, #7                             @ r6 = registers left
1:  ldrb r0, [r4]                           @ register number
    bl ct_read_twice
    ldrb r1, [r4]
    cmp r1, #8
    bne 2f
    and r0, r0, #0x0F                       @ day of week: 4 valid bits DC W2 W1 W0
    lsrs r2, r0, #3
    ldr r3, =ct_dc
    strb r2, [r3]                           @ DC: the low-supply flag
    strb r0, [r5]
    and r0, r0, #0x07                       @ W, binary
    b 3f
2:  strb r0, [r5]
    bl ct_bcd_value                         @ 255 for a digit above 9
3:  ldrb r1, [r4, #1]                       @ highest valid value
    cmp r0, r1
    bhi 4f
    ldrb r1, [r4, #2]                       @ lowest valid value
    cmp r0, r1
    bhs 5f
4:  ldr r1, =ct_invalid
    ldrb r2, [r1]
    adds r2, r2, #1
    strb r2, [r1]
5:  adds r4, r4, #3
    adds r5, r5, #1
    subs r6, r6, #1
    bne 1b
    pop {r4, r5, r6, r7, pc}
ENDFUNC ct_regcheck

@ -----------------------------------------------------------------------------
@ ct_start - clear the result, check the registers, start the timing
@ Clobbers : r0-r3, r12, flags
@ -----------------------------------------------------------------------------
LFUNC ct_start
    push {r4, lr}
    ldr r0, =ct_state
    movs r1, #0
    strb r1, [r0]                           @ not running while the variables are cleared
    ldr r0, =ct_ticks
    ldr r2, =(ct_ckst + 1)
1:  strb r1, [r0], #1                       @ every variable of the module to 0
    cmp r0, r2
    blo 1b
    ldr r0, =0xFFFF
    ldr r1, =ct_min_ms
    strh r0, [r1]                           @ shortest interval: none yet
    bl ct_regcheck
    @ the MSI frequency: the one sys/msical.s found when ck_status is OK or UNDO and it is not 0, else nominal
    ldr r0, =ck_status
    ldrb r0, [r0]
    ldr r1, =ct_ckst
    strb r0, [r1]
    ldr r2, =CT_NOM_HZ
    cmp r0, #CK_ST_OK
    beq 2f
    cmp r0, #CK_ST_UNDO
    bne 3f
2:  ldr r1, =ck_hz
    ldr r1, [r1]
    cmp r1, #0
    beq 3f
    mov r2, r1
3:  ldr r1, =ct_hz
    str r2, [r1]
    ldr r0, =rtc_sec_last
    ldrb r0, [r0]
    ldr r1, =ct_sec_last
    strb r0, [r1]                           @ the next change starts the timing
    ldr r0, =ct_state
    movs r1, #1
    strb r1, [r0]                           @ running: ct_tim_tick counts from here (ct_ticks = 0)
    pop {r4, pc}
ENDFUNC ct_start

@ -----------------------------------------------------------------------------
@ ct_step - one pass of a running test (main.s step 4, right after fn_080100C4); returns at once when none runs
@ Clobbers : r0-r3, r12, flags
@ -----------------------------------------------------------------------------
FUNC ct_step
    ldr r0, =ct_state
    ldrb r0, [r0]
    cmp r0, #1
    beq 1f
    bx lr
1:  push {r4, r5, r6, r7, lr}
    bl ct_now
    mov r4, r0                              @ r4 = timestamp
    mov r5, r1                              @ r5 = ticks
    @ the gap since the last pass
    ldr r1, =ct_pass_tick
    ldr r0, [r1]
    str r5, [r1]
    subs r6, r5, r0                         @ r6 = gap in ticks
    ldr r1, =ct_maxgap
    ldrh r0, [r1]
    cmp r6, r0
    bls 2f
    ldr r0, =0xFFFF
    cmp r6, r0
    it hi
    movhi r6, r0
    strh r6, [r1]
2:  ldr r0, =CT_LIMIT_TICKS
    cmp r5, r0
    blo 3f
    movs r0, #CT_R_LIMIT
    bl ct_end
    b .Lcs_ret
3:  ldr r0, =rtc_sec_last
    ldrb r7, [r0]                           @ r7 = seconds now
    ldr r0, =ct_sec_last
    ldrb r0, [r0]
    cmp r7, r0
    bne .Lcs_change
    ldr r0, =ct_edge_tick
    ldr r0, [r0]
    subs r0, r5, r0
    ldr r1, =CT_EDGE_TICKS
    cmp r0, r1
    blo .Lcs_ret
    movs r0, #CT_R_STALL
    bl ct_end
    b .Lcs_ret
.Lcs_change:
    ldr r1, =ct_edge_tick
    str r5, [r1]
    ldr r1, =ct_started
    ldrb r0, [r1]
    cmp r0, #0
    bne 4f
    movs r0, #1
    strb r0, [r1]                           @ the first change: the timing starts here
    b .Lcs_keep
4:  @ an interval: r3 = t - t_prev (TIM2 counts)
    ldr r1, =ct_t_prev
    ldr r0, [r1]
    subs r3, r4, r0
    ldr r1, =ct_total
    ldr r0, [r1]
    adds r0, r0, r3
    str r0, [r1]
    @ ms = interval * 261 / (Hz / 1000)
    movw r0, #CT_TIM_PSC1
    mul r3, r3, r0
    ldr r0, =ct_hz
    ldr r0, [r0]
    movw r1, #1000
    udiv r0, r0, r1
    udiv r3, r3, r0
    ldr r0, =0xFFFF
    cmp r3, r0
    it hi
    movhi r3, r0                            @ r3 = ms, at most 65535
    ldr r1, =ct_n
    ldrb r2, [r1]
    adds r0, r2, #1
    strb r0, [r1]
    ldr r1, =ct_iv
    strh r3, [r1, r2, lsl #1]
    ldr r1, =ct_max_ms
    ldrh r0, [r1]
    cmp r3, r0
    it hi
    strhhi r3, [r1]
    ldr r1, =ct_min_ms
    ldrh r0, [r1]
    cmp r3, r0
    it lo
    strhlo r3, [r1]
    movw r0, #CT_LONG_MS
    cmp r3, r0
    bls 5f
    ldr r1, =ct_long
    ldrb r0, [r1]
    adds r0, r0, #1
    strb r0, [r1]
5:  cmp r6, #CT_GAP_TICKS
    bhi .Lcs_keep                           @ the main loop was busy: a second that passed during the gap is not seen
    ldr r0, =ct_sec_last
    ldrb r0, [r0]
    bl ct_bcd_next
    cmp r0, r7
    beq .Lcs_keep
    ldr r1, =ct_wrong
    ldrb r0, [r1]
    adds r0, r0, #1
    strb r0, [r1]
.Lcs_keep:
    ldr r1, =ct_t_prev
    str r4, [r1]
    ldr r1, =ct_sec_last
    strb r7, [r1]
    ldr r1, =ct_n
    ldrb r0, [r1]
    cmp r0, #CT_STEPS
    blo .Lcs_ret
    movs r0, #CT_R_DONE
    bl ct_end
.Lcs_ret:
    pop {r4, r5, r6, r7, pc}
ENDFUNC ct_step

@ -----------------------------------------------------------------------------
@ ct_api_test - API type 0x1D: payload 0 = start, 1 = stop
@ Out      : r0 = status, r1 = field, r2 = 0 (no data)
@ Clobbers : r0-r3, r12, flags
@ Context  : main only (api_request, ble/bfapi.s)
@ -----------------------------------------------------------------------------
FUNC ct_api_test
    push {r4, lr}
    ldr r0, =key_logging
    ldrb r0, [r0]
    cmp r0, #0
    bne .Lct_refuse                         @ logging: card sessions switch the run clock
    ldr r0, =bft_pkt
    ldrb r1, [r0, #5]                       @ payload length
    cmp r1, #1
    bne .Lct_arg
    ldrb r1, [r0, #6]                       @ payload byte
    cmp r1, #0
    beq 1f
    cmp r1, #1
    bne .Lct_arg
    ldr r0, =ct_state
    ldrb r0, [r0]
    cmp r0, #1
    bne 2f
    movs r0, #CT_R_STOP
    bl ct_end
    b 2f
1:  bl ct_start
2:  movs r0, #0
    movs r1, #CT_VERSION
    movs r2, #0
    pop {r4, pc}
.Lct_arg:
    movs r0, #0x22                          @ a payload other than one byte 0 or 1
    movs r1, #0
    movs r2, #0
    pop {r4, pc}
.Lct_refuse:
    movs r0, #CT_ST_NOTALLOWED
    movs r1, #0
    movs r2, #0
    pop {r4, pc}
ENDFUNC ct_api_test

@ -----------------------------------------------------------------------------
@ ct_api_result - API type 0x1E: the result (data at bfx_ans + 9)
@ Out      : r0 = status, r1 = field, r2 = length of the data
@ Clobbers : r0-r3, r12, flags
@ Context  : main only (api_request, ble/bfapi.s)
@ -----------------------------------------------------------------------------
FUNC ct_api_result
    push {r4, r5, r6, lr}
    ldr r0, =ct_state
    ldrb r0, [r0]
    cmp r0, #0
    bne 1f
    movs r0, #CT_ST_NONE                    @ no test since power-on
    movs r1, #0
    movs r2, #0
    pop {r4, r5, r6, pc}
1:  cmp r0, #1
    bne 2f
    movs r0, #CT_ST_BUSY                    @ running: field = steps so far
    ldr r1, =ct_n
    ldrb r1, [r1]
    movs r2, #0
    pop {r4, r5, r6, pc}
2:  ldr r4, =(bfx_ans + 9)
    movs r0, #CT_VERSION
    strb r0, [r4, #0]
    ldr r1, =ct_reason
    ldrb r0, [r1]
    strb r0, [r4, #1]
    ldr r1, =ct_n
    ldrb r6, [r1]                           @ r6 = n
    strb r6, [r4, #2]
    ldr r1, =ct_wrong
    ldrb r0, [r1]
    strb r0, [r4, #3]
    ldr r1, =ct_long
    ldrb r0, [r1]
    strb r0, [r4, #4]
    ldr r1, =ct_mismatch
    ldrb r0, [r1]
    strb r0, [r4, #5]
    ldr r1, =ct_invalid
    ldrb r0, [r1]
    strb r0, [r4, #6]
    ldr r1, =ct_dc
    ldrb r0, [r1]
    strb r0, [r4, #7]
    ldr r1, =ct_regs
    movs r2, #0
3:  ldrb r0, [r1, r2]
    adds r3, r2, #8
    strb r0, [r4, r3]                       @ bytes 8 .. 14
    adds r2, r2, #1
    cmp r2, #7
    blo 3b
    ldr r1, =ct_ckst
    ldrb r0, [r1]
    strb r0, [r4, #15]
    ldr r1, =ct_hz
    ldr r0, [r1]
    str r0, [r4, #16]                       @ unaligned store: allowed on Cortex-M3 (CCR UNALIGN_TRP 0)
    ldr r1, =ct_total
    ldr r0, [r1]
    str r0, [r4, #20]
    ldr r1, =ct_max_ms
    ldrh r0, [r1]
    strh r0, [r4, #24]
    ldr r1, =ct_min_ms
    ldrh r0, [r1]
    cmp r6, #0
    it eq
    moveq r0, #0                            @ no interval: shortest 0
    strh r0, [r4, #26]
    ldr r1, =ct_maxgap
    ldrh r0, [r1]
    strh r0, [r4, #28]
    ldr r1, =ct_iv
    adds r5, r4, #CT_DATA_HEAD
    movs r2, #0
4:  cmp r2, r6
    bhs 5f
    ldrh r0, [r1, r2, lsl #1]
    strh r0, [r5, r2, lsl #1]
    adds r2, r2, #1
    b 4b
5:  movs r0, #0
    movs r1, #CT_VERSION
    movs r2, #CT_DATA_HEAD
    add r2, r2, r6, lsl #1                  @ length = 30 + 2n
    pop {r4, r5, r6, pc}
ENDFUNC ct_api_result

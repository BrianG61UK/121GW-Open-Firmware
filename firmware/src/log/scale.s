@ =============================================================================
@ scale.s - LOG: a logged main value on one scale for all ranges (production image only, FEATURES.md 2.56, IMP-78,
@ GitHub issue 53)
@
@ LOG module.  A record holds the reading as the display's digits.  With the page LAuto the range changes during a log,
@ so log/files.s log_track_max_main / log_track_min_main compare log_scaled of two records, not the digit counts.
@ Unit of the result: 1/10000 of the mode's smallest unit (Hz, ohm, nF, mVA or the mode's one unit).
@
@ Context: main only.
@ =============================================================================

    .syntax unified
    .cpu cortex-m3
    .thumb
    .include "macros.inc"

    .section .text.log.scale, "ax", %progbits

@ -----------------------------------------------------------------------------
@ log_scaled - value * 10^s as a signed 64-bit number, s = 4 - dp + p
@ Replaces : nothing in v2.05 (new, IMP-78)
@ In       : r0 = signed value (a value stored complemented is already turned back), r1 = flags byte of the reading
@            (bit 7 overload, bit 6 negative), r2 = function code (mode + 32 * range)
@ Out      : r1:r0 = the number (r1 high word); an overload saturates: 0x7FFFFFFF FFFFFFFF, negative 0x80000000 00000000
@ Clobbers : r0-r3, r12, flags (AAPCS)
@ Context  : main only
@ RAM      : decimal_position_for_mode_range reads 0x200080B3 (DIODE 15 V) for mode 11
@ Note     : dp = digits after the decimal point (mode/mode.s); p = the unit step of log_write_unit's table (log/csv.s):
@            FREQ (6) kHz from range 2: 3; OHM (9) kohm at ranges 2..4: 3, Mohm from range 5: 6; CAP (12) uF from
@            range 2: 3; modes 15 and 24 VA from range 2: 3; else 0.  s is 0..10 and a reading is below 2^21 in
@            magnitude, so the product fits.
@ -----------------------------------------------------------------------------
FUNC log_scaled
    push {r4, r5, r6, lr}
    lsls r3, r1, #24                        @ N = flags bit 7 (overload)
    bpl .Lls_value
    lsls r3, r1, #25                        @ N = flags bit 6 (negative)
    bmi .Lls_ol_neg
    mvn r0, #0
    mvn r1, #0x80000000
    b .Lls_ret
.Lls_ol_neg:
    movs r0, #0
    mov r1, #0x80000000
    b .Lls_ret
.Lls_value:
    mov r4, r0                              @ r4 = value
    and r5, r2, #0x1F                       @ r5 = mode
    ubfx r6, r2, #5, #3                     @ r6 = range
    mov r0, r5
    mov r1, r6
    bl decimal_position_for_mode_range      @ r0 = dp (clobbers r1, r2)
    rsb r3, r0, #4                          @ r3 = s = 4 - dp
    cmp r5, #6
    beq .Lls_kilo                           @ FREQ
    cmp r5, #12
    beq .Lls_kilo                           @ CAP
    cmp r5, #15
    beq .Lls_kilo                           @ AC VA
    cmp r5, #24
    beq .Lls_kilo                           @ DC VA
    cmp r5, #9
    bne .Lls_mult                           @ one unit in every range
    cmp r6, #5
    blo .Lls_kilo                           @ OHM below range 5: ohm or kohm
    adds r3, r3, #6                         @ Mohm
    b .Lls_mult
.Lls_kilo:
    cmp r6, #2
    blo .Lls_mult                           @ ranges 0 and 1: the smaller unit
    adds r3, r3, #3
.Lls_mult:
    mov r0, r4
    asr r1, r4, #31                         @ r1:r0 = value, sign extended
    movs r2, #10
.Lls_loop:
    cbz r3, .Lls_ret
    umull r0, r12, r0, r2                   @ low word * 10, carry into r12
    mla r1, r1, r2, r12                     @ high word * 10 + carry
    subs r3, r3, #1
    b .Lls_loop
.Lls_ret:
    pop {r4, r5, r6, pc}
ENDFUNC log_scaled

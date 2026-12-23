@ =============================================================================
@ ccdbg.s - BRD: the two-wire debug interface of the BLE112's CC2540 on the bodge pins (BW-3, BW-9)
@
@ Bodge (design.md "BW revised 2", owner 2026-12-15): BLE112 CN2-1 RESET -> PE14 (pin 67), CN2-4 DC (P2_2, debug
@ clock) -> PF12 (pin 50), CN2-5 DD (P2_1, debug data) -> PA0 (pin 34).  BW-9 (design.md "BW-9 revised", owner
@ 2026-12-17: "make it so you can switch the lines around on the fly"): the DC and DD roles may sit on any two of
@ these pins; brd_cc_select stores the ports and BSRR words of the chosen pins in cc_pin, and every routine here takes
@ them from there.  The bit timing needs direct GPIO stores (BSRR, IDR and the DD field of the DD port's MODER),
@ which belong in a BRD object (tools/check_gpio.py rule 3); the caller (ble/bledump.s; ble/blewrite.s through
@ bledump's bd_open in the build with BLE_BAUD_PROBE = 1, which also uses brd_cc_burst) configures the pins through
@ brd_gpio_init first (output type and speed of every pin written by each run) and returns them to analog afterwards.
@
@ Protocol (TI SWRU191D chapter 3, scratchpad cc254x/ug.txt): DD is set up by the host at the rising edge of DC and
@ sampled at the falling edge, MSB first (3.2); after the last input byte of a command the chip turns the DD pad at the
@ falling edge of DC and signals "not ready" with DD high, then the host gives exactly 8 clocks before it samples again
@ (figure 3-4).  The CC2540 debug clock may run up to 12 MHz with high and low pulses of at least 35 ns (SWRS084,
@ scratchpad research_dl/cc2540.txt "DEBUG INTERFACE AC CHARACTERISTICS"); every pulse here is a store and four nops,
@ above 150 ns at the 32 MHz card-session clock.
@ Context: main only.
@ =============================================================================

    .syntax unified
    .cpu cortex-m3
    .thumb
    .include "macros.inc"
    .include "hw.inc"
    .include "config.inc"                   @ BLE_BAUD_PROBE: brd_cc_burst (BM-1t)

    .equ CC_GPIO_BSRR,   0x18               @ 32-bit BSRR (RM0038 7.4.7)
    .equ CC_READY_TRIES, 64                 @ 8-clock waits before "no answer"

    @ cc_pin layout (words), filled by brd_cc_select
    .equ CP_DD_PORT,  0                     @ GPIO base of the DD pin
    .equ CP_DD_SET,   4                     @ BSRR word: DD high (1 << n)
    .equ CP_DD_RST,   8                     @ BSRR word: DD low (1 << (n + 16))
    .equ CP_DD_MASK,  12                    @ IDR mask of DD (1 << n)
    .equ CP_DD_BIT,   16                    @ DD pin number n
    .equ CP_DD_MCLR,  20                    @ MODER field of DD (3 << 2n)
    .equ CP_DD_MOUT,  24                    @ MODER value of DD as output (1 << 2n)
    .equ CP_DC_PORT,  28                    @ GPIO base of the DC pin
    .equ CP_DC_SET,   32                    @ BSRR word: DC high
    .equ CP_DC_RST,   36                    @ BSRR word: DC low
    .equ CP_SIZE,     40

    .section .bss_port.ccdbg, "aw", %nobits
    .balign 4
cc_pin:         .space CP_SIZE
    .global cc_first
cc_first:       .space 1                    @ DD level (0 / 1) at the first ready check of the last command

    .section .text.brd.ccdbg, "ax", %progbits

@ -----------------------------------------------------------------------------
@ brd_cc_select - the pins of DC and DD for the routines below
@ In       : r0 = DC port base, r1 = DC pin number, r2 = DD port base, r3 = DD pin number (pins 0..15)
@ Out      : -
@ Clobbers : r0-r3, r12, flags
@ -----------------------------------------------------------------------------
FUNC brd_cc_select
    push {r4, lr}
    ldr r12, =cc_pin
    movs r4, #1
    str r0, [r12, #CP_DC_PORT]
    lsl r0, r4, r1
    str r0, [r12, #CP_DC_SET]
    adds r1, r1, #16
    lsl r0, r4, r1
    str r0, [r12, #CP_DC_RST]
    str r2, [r12, #CP_DD_PORT]
    str r3, [r12, #CP_DD_BIT]
    lsl r0, r4, r3
    str r0, [r12, #CP_DD_SET]
    str r0, [r12, #CP_DD_MASK]
    adds r1, r3, #16
    lsl r0, r4, r1
    str r0, [r12, #CP_DD_RST]
    lsls r1, r3, #1                         @ 2n
    lsl r0, r4, r1
    str r0, [r12, #CP_DD_MOUT]              @ 1 << 2n: output mode
    movs r0, #3
    lsl r0, r0, r1
    str r0, [r12, #CP_DD_MCLR]              @ 3 << 2n
    pop {r4, pc}
ENDFUNC brd_cc_select
    .ltorg

@ -----------------------------------------------------------------------------
@ brd_cc_levels - the levels of the three bodge pins
@ Out      : r0 = bit 0 PE14, bit 1 PF12, bit 2 PA0 (IDR; analog pins read 0, RM0038 7.3.12), bit 3 set
@ Clobbers : r0-r2, flags
@ -----------------------------------------------------------------------------
FUNC brd_cc_levels
    ldr r1, =GPIOE_BASE
    ldr r0, [r1, #GPIO_IDR]
    ubfx r0, r0, #14, #1
    ldr r1, =GPIOF_BASE
    ldr r2, [r1, #GPIO_IDR]
    ubfx r2, r2, #12, #1
    orr r0, r0, r2, lsl #1
    ldr r1, =GPIOA_BASE
    ldr r2, [r1, #GPIO_IDR]
    and r2, r2, #1
    orr r0, r0, r2, lsl #2
    orr r0, r0, #8
    bx lr
ENDFUNC brd_cc_levels
    .ltorg

@ -----------------------------------------------------------------------------
@ cc_out - send one byte on DD, MSB first; optionally turn DD to input right after the last falling DC edge
@ In       : r0 = byte, r1 = 0, or the DD port's MODER value with DD input (written after the last bit)
@ Clobbers : r0-r3, r12, flags
@ Note     : every port and BSRR word is in a register before the bit loop.  Per bit: DD level, one nop, DC high
@            (the chip takes the level set up before the rising edge), four nops, DC low (sampled).  The chip drives
@            DD from the last falling edge (figure 3-4); the MODER store follows that edge by four instructions
@            (lsls, subs, bne, cbz), so the DD pin and the chip drive DD together for those instructions: at least
@            about 1 us on MSI 4.194 MHz (GET_CHIP_ID, READ_STATUS), about 125 ns at 32 MHz (the card session);
@            the emulator test bounds it at 16 core cycles.  r1 = 0 means "no turn": a DD-port MODER value of 0
@            does not occur (ports A, E, F always hold pins in other modes: PA13 / PA14 SWD AF, PE0..PE3 LCD AF11,
@            PF15 output).
@ -----------------------------------------------------------------------------
LFUNC cc_out
    push {r4, r5, r6, r7, r8, r9, r10, lr}
    ldr r12, =cc_pin
    ldr r4, [r12, #CP_DD_PORT]
    ldr r5, [r12, #CP_DD_SET]
    ldr r6, [r12, #CP_DD_RST]
    ldr r2, [r12, #CP_DC_PORT]
    ldr r7, [r12, #CP_DC_SET]
    ldr r8, [r12, #CP_DC_RST]
    movs r3, #8
1:  tst r0, #0x80
    ite ne
    movne r12, r5
    moveq r12, r6
    str r12, [r4, #CC_GPIO_BSRR]            @ DD level
    nop
    str r7, [r2, #CC_GPIO_BSRR]             @ DC high
    nop
    nop
    nop
    nop
    str r8, [r2, #CC_GPIO_BSRR]             @ DC low: the chip samples DD
    lsls r0, r0, #1
    subs r3, r3, #1
    bne 1b
    cbz r1, 2f
    str r1, [r4, #GPIO_MODER]               @ DD input: the chip owns DD now
2:  nop
    nop
    nop
    nop
    pop {r4, r5, r6, r7, r8, r9, r10, pc}
ENDFUNC cc_out
    .ltorg

@ -----------------------------------------------------------------------------
@ cc_in - read one byte from DD, MSB first (DD input)
@ Out      : r0 = byte
@ Clobbers : r0-r3, r12, flags
@ Note     : DC high (the chip puts the bit out at the rising edge, at most 30 ns later, t8), four nops, DD read
@            (IDR shifted right by the DD pin number), DC low.
@ -----------------------------------------------------------------------------
LFUNC cc_in
    push {r4, r5, r6, lr}
    ldr r12, =cc_pin
    ldr r1, [r12, #CP_DD_PORT]
    ldr r4, [r12, #CP_DD_BIT]
    ldr r2, [r12, #CP_DC_PORT]
    ldr r5, [r12, #CP_DC_SET]
    ldr r6, [r12, #CP_DC_RST]
    movs r3, #8
    movs r0, #0
1:  str r5, [r2, #CC_GPIO_BSRR]             @ DC high
    nop
    nop
    nop
    nop
    ldr r12, [r1, #GPIO_IDR]
    lsr r12, r12, r4
    and r12, r12, #1
    orr r0, r12, r0, lsl #1                 @ next bit in
    str r6, [r2, #CC_GPIO_BSRR]             @ DC low
    nop
    nop
    nop
    nop
    subs r3, r3, #1
    bne 1b
    pop {r4, r5, r6, pc}
ENDFUNC cc_in
    .ltorg

@ -----------------------------------------------------------------------------
@ brd_cc_cmd - one debug command: input bytes, wait for ready, output bytes
@ In       : r0 = command (count of input bytes, then the bytes), r1 = bits 7:0 output bytes (1 or 2), bits 31:8 the
@            ready budget in 8-clock waits (0: CC_READY_TRIES; ble/blewrite.s gives its FCTL commands a longer one)
@ Out      : r0 = output bytes (the first in the high byte), r1 = 0 done, 1 DD never ready; cc_first = DD level at
@            the first ready check
@ Clobbers : r0-r3, r12, flags
@ Note     : interrupts are masked from the DD port's MODER read until the input bytes are out, so no handler can
@            change that MODER or run between the last DC falling edge (the chip drives DD from there) and the DD
@            turn to input in cc_out
@ Spec     : ug.txt 3.2, figure 3-4
@ -----------------------------------------------------------------------------
FUNC brd_cc_cmd
    push {r4, r5, r6, r7, r8, r9, r10, lr}
    mov r4, r0
    ldrb r5, [r4]                           @ input bytes
    mov r6, r1
    ldr r10, =cc_pin
    ldr r7, [r10, #CP_DD_PORT]
    mrs r9, primask
    cpsid i                                 @ no interrupt between the last DC falling edge and the DD turn
    ldr r0, [r7, #GPIO_MODER]
    ldr r1, [r10, #CP_DD_MCLR]
    bic r8, r0, r1                          @ r8 = MODER with DD input
    ldr r1, [r10, #CP_DD_MOUT]
    orr r0, r8, r1
    str r0, [r7, #GPIO_MODER]               @ DD output
1:  ldrb r0, [r4, #1]!
    subs r5, r5, #1
    ite eq
    moveq r1, r8                            @ last byte: DD to input after it
    movne r1, #0
    bl cc_out
    cmp r5, #0
    bne 1b
    msr primask, r9                         @ the chip owns DD: interrupts as before
    ldr r9, [r10, #CP_DD_MASK]
    ldr r0, [r7, #GPIO_IDR]
    tst r0, r9
    ite ne
    movne r1, #1
    moveq r1, #0
    ldr r2, =cc_first
    strb r1, [r2]                           @ DD at the first ready check
    lsrs r5, r6, #8                         @ r5 = ready budget, r1 bits 31:8
    it eq
    moveq r5, #CC_READY_TRIES               @ 0: the standard budget
    uxtb r6, r6                             @ r6 = output bytes
2:  ldr r0, [r7, #GPIO_IDR]
    tst r0, r9
    beq 3f                                  @ DD low: ready
    bl cc_in                                @ not ready: exactly 8 clocks, then sample again
    subs r5, r5, #1
    bne 2b
    movs r0, #0
    movs r1, #1
    pop {r4, r5, r6, r7, r8, r9, r10, pc}
3:  movs r4, #0
4:  bl cc_in
    orr r4, r0, r4, lsl #8
    subs r6, r6, #1
    bne 4b
    mov r0, r4
    movs r1, #0
    pop {r4, r5, r6, r7, r8, r9, r10, pc}
ENDFUNC brd_cc_cmd
    .ltorg

@ -----------------------------------------------------------------------------
@ brd_cc_dc_pulse - one DC pulse (high, low) for the debug-mode entry
@ Clobbers : r0-r2
@ -----------------------------------------------------------------------------
FUNC brd_cc_dc_pulse
    ldr r2, =cc_pin
    ldr r1, [r2, #CP_DC_PORT]
    ldr r0, [r2, #CP_DC_SET]
    ldr r2, [r2, #CP_DC_RST]
    str r0, [r1, #CC_GPIO_BSRR]
    nop
    nop
    nop
    nop
    str r2, [r1, #CC_GPIO_BSRR]
    nop
    nop
    nop
    nop
    bx lr
ENDFUNC brd_cc_dc_pulse
    .ltorg

.if BLE_BAUD_PROBE
@ -----------------------------------------------------------------------------
@ brd_cc_burst - BM-1t: one debug command followed by a data block, one output byte (BURST_WRITE for ble/blewrite.s)
@ In       : r0 = command (count of command bytes, then the bytes; ble/blewrite.s checks them at assembly time),
@            r1 = data, r2 = data bytes (1 or more)
@ Out      : r0 = the output byte, r1 = 0 done, 1 DD never ready; cc_first = DD level at the first ready check
@ Clobbers : r0-r3, r12, flags
@ Stack    : 40 bytes (r3-r11, lr) and 32 in cc_out / 16 in cc_in
@ RAM      : reads cc_pin; writes cc_first
@ Context  : main only
@ Note     : brd_cc_cmd with the data bytes sent after the command bytes and the DD turn to input after the last data
@            byte.  Interrupts are masked from the DD port's MODER read until the last data byte is out, for the same
@            reason as in brd_cc_cmd (no handler between the last DC falling edge and the DD turn, no handler writing
@            that MODER in between).  BURST_WRITE: "1000 0kkk", count b10..b0 in kkk and the next byte, then the data
@            bytes, one output byte, the debug status (SWRU191F Table 3-1, scratchpad research_dl/swru191f.txt
@            l.3005-3016, figure 3-5 l.3027-3031).
@ Spec     : SWRU191F 3.2 figure 3-4 and the wait rule (l.2873-2928)
@ -----------------------------------------------------------------------------
FUNC brd_cc_burst
    push {r3, r4, r5, r6, r7, r8, r9, r10, r11, lr}
    mov r4, r0
    ldrb r5, [r4]                           @ r5 = command bytes
    mov r6, r1                              @ r6 = data
    mov r11, r2                             @ r11 = data bytes left
    ldr r10, =cc_pin
    ldr r7, [r10, #CP_DD_PORT]
    mrs r9, primask
    cpsid i                                 @ no interrupt between the last DC falling edge and the DD turn
    ldr r0, [r7, #GPIO_MODER]
    ldr r1, [r10, #CP_DD_MCLR]
    bic r8, r0, r1                          @ r8 = MODER with DD input
    ldr r1, [r10, #CP_DD_MOUT]
    orr r0, r8, r1
    str r0, [r7, #GPIO_MODER]               @ DD output
1:  ldrb r0, [r4, #1]!
    movs r1, #0                             @ data bytes follow: DD stays an output
    bl cc_out
    subs r5, r5, #1
    bne 1b
2:  ldrb r0, [r6], #1
    subs r11, r11, #1
    ite eq
    moveq r1, r8                            @ last data byte: DD to input after it
    movne r1, #0
    bl cc_out
    cmp r11, #0
    bne 2b
    msr primask, r9                         @ the chip owns DD: interrupts as before
    ldr r9, [r10, #CP_DD_MASK]
    ldr r0, [r7, #GPIO_IDR]
    tst r0, r9
    ite ne
    movne r1, #1
    moveq r1, #0
    ldr r2, =cc_first
    strb r1, [r2]                           @ DD at the first ready check
    movs r5, #CC_READY_TRIES
3:  ldr r0, [r7, #GPIO_IDR]
    tst r0, r9
    beq 4f                                  @ DD low: ready
    bl cc_in                                @ not ready: exactly 8 clocks, then sample again
    subs r5, r5, #1
    bne 3b
    movs r0, #0
    movs r1, #1
    pop {r3, r4, r5, r6, r7, r8, r9, r10, r11, pc}
4:  bl cc_in                                @ the output byte
    movs r1, #0
    pop {r3, r4, r5, r6, r7, r8, r9, r10, r11, pc}
ENDFUNC brd_cc_burst
    .ltorg
.endif

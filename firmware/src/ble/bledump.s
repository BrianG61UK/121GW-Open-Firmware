@ =============================================================================
@ bledump.s - BLE: read the BLE112 module's flash over its debug interface and write it to the card (BW-3)
@
@ Needs the bodge of design.md "BW revised 2" (owner 2026-12-15): BLE112 CN2-1 RESET -> PE14 (pin 67), CN2-4 DC
@ (P2_2, debug clock) -> PF12 (pin 50), CN2-5 DD (P2_1, debug data) -> PA0 (pin 34); no resistors.  Started by the key
@ code 0xB3 (F4 42 33 42 33, ble/commands.s) while the Bluetooth link is on and the page Ld is not shown.  The bit
@ level of the debug interface is brd/ccdbg.s (brd_cc_cmd, brd_cc_dc_pulse).
@
@ Read only.  Commands sent (TI SWRU191D table 3-1, scratchpad cc254x/ug.txt): GET_CHIP_ID 0x68 first ("CHIP_ERASE ...
@ If any other command except READ_STATUS is issued, then the use of CHIP_ERASE is disabled": the first command is 4
@ bits away from CHIP_ERASE 00010xxx and disables it until the next reset, critique B1), READ_STATUS 0x34, DEBUG_INSTR
@ 0x55 / 0x57 (01010Xyy, yy = instruction bytes).  The 8051 instructions run in the halted CPU: MOV DPTR,#data16
@ (0x90), MOVX A,@DPTR (0xE0), MOV direct,#data (0x75) to FMAP (SFR 0x9F, the 32 KB bank seen at CODE 0x8000..0xFFFF,
@ ug.txt 2.2), CLR A (0xE4), MOVC A,@A+DPTR (0x93), INC DPTR (0xA3).  None writes the flash: the flash is written only
@ through the flash controller (ug.txt 3.4), which is not touched.  The command bytes are constants checked at assembly
@ time (no 00010xxx CHIP_ERASE, 00011xxx WR_CONFIG or 1000xxxx BURST_WRITE); that check covers the command bytes
@ only, the instruction bytes after them are the list above, reviewed by hand (none is MOVX @DPTR,A 0xF0).  Bank 0
@ is read from the common area CODE 0x0000-0x7FFF without FMAP, banks 1.. through FMAP at 0x8000.
@ Role map (BW-9, design.md "BW-9 revised", owner 2026-12-17: "make it so you can switch the lines around on the fly
@ to test which ones work"): the roles RESET, DC, DD go to the pins 0 = PE14, 1 = PF12, 2 = PA0 by the map of the key
@ code: 0xB3 and 0xB6 map 0 (RESET PE14, DC PF12, DD PA0: the wiring of the drawing), 0xB7 map 1 (PE14, PA0, PF12),
@ 0xB8 map 2 (PF12, PE14, PA0), 0xB9 map 3 (PF12, PA0, PE14), 0xBA map 4 (PA0, PE14, PF12), 0xBB map 5 (PA0, PF12,
@ PE14).  Every pin is set by brd_gpio_init with its output type and speed in each run: RESET open drain only (never
@ driven high), DC push-pull, DD push-pull low first (OTYPER 0, OSPEEDR 40 MHz) and then input with pull-up.
@ Steps: the link is stopped (usart2_deinit_pf15_low), PD4 low (the module's CTS), RESET low, DC low, DD input with
@ pull-up; module supply on (PF15), 20 ms; two DC pulses (ug.txt 3.1: two falling edges on DC while RESET_N is low);
@ RESET released (R60 pulls RESET up: debug mode, CPU halted), 1 ms, levels (bd_lv nibble 0); GET_CHIP_ID (nibble 1:
@ DD at its first ready check; stop unless CHIPID = 0x8D, CC2540, ug.txt CHIPID); READ_STATUS (stop when bit 2
@ DEBUG_LOCKED is set, ug.txt table 3-3); card session: CHIPINFO0 (XDATA 0x6276, FLASHSIZE bits 6:4: 1 = 32 KB ..
@ 4 = 256 KB), every 32 KB bank read byte by byte into 0:BLE112.BIN.  End: RESET low, 1 ms, DC and DD inputs with
@ pull-down, 1 ms, levels (nibble 2); RESET pin input with pull-down too (released: the module runs its firmware, every
@ bodge pin an input), 5 ms, levels (nibble 3); RESET low, 1 ms, DC and DD analog, supply off 100 ms, RESET analog,
@ and the link started again (usart2_init_pf15_high): the module starts from a power-on reset, outside debug
@ mode.  Reading nibbles 2 / 3: a pin on R60 (1k to the module supply) reads 1 against the 30..60 kOhm pull-down
@ (STM32L152 datasheet RPD, VIH 0.7 VDD), an open wire reads 0, a CC2540 pin with its 20 kOhm pull-up either level.
@ When the chip does not answer, DC gives 8 + 64 x 8 clocks and DD is driven for the 8 bits of GET_CHIP_ID only.
@ An unmodified meter: the DD pin open with its pull-up reads DD high = never ready: GET_CHIP_ID times out (result
@ 5), nothing else is sent.  PE14 / PF12 / PA0 are open pins there.
@ Result (bd_result low byte, page Ld STATUS 120 low byte; the high byte counts the runs, BM-1e C5'): 0 never run, 1 file written, 2 the chip ID is not a CC2540, 3 debug locked,
@ 4 card error, 5 no answer (DD never ready), 6 refused (link off or page Ld shown), 7 unknown flash size, 8 refused
@ in the build with BLE_BAUD_PROBE = 1: a write marker (0:BLEF.RUN or 0:BLEW.RUN, ble/blewrite.s bw_marker_any) is on
@ the card, or the card could not be read to show none is, so 0:BLE112.BIN (the reference of an unfinished write) is
@ not overwritten; the link is started again.
@ STATUS 121 the GET_CHIP_ID answer (CHIPID << 8 | CHVER), 122 CHIPINFO0, 123 bd_lv (nibble k: bit 0 PE14, bit 1
@ PF12, bit 2 PA0, bit 3 taken), 124 bd_map (the map of the last run).  bd_lv and bd_map are written at each start.
@ Context: main only.
@ =============================================================================

    .syntax unified
    .cpu cortex-m3
    .thumb
    .include "macros.inc"
    .include "hw.inc"
    .include "ff16x.inc"
    .include "config.inc"                   @ BLE_BAUD_PROBE: bd_link_stop, bd_open, bd_close (BM-1t)

    .equ BD_C_GETID,     0x68               @ GET_CHIP_ID   01101xxx, 2 output bytes
    .equ BD_C_STATUS,    0x34               @ READ_STATUS   00110xxx, 1 output byte
    .equ BD_C_INSTR1,    0x55               @ DEBUG_INSTR   01010x01: one instruction byte, output A
    .equ BD_C_INSTR3,    0x57               @ DEBUG_INSTR   01010x11: three instruction bytes, output A
    .irp c, BD_C_GETID, BD_C_STATUS, BD_C_INSTR1, BD_C_INSTR3
    .if ((\c & 0xF0) == 0x10) || ((\c & 0xF0) == 0x80)
    .error "bledump: a command byte is CHIP_ERASE, WR_CONFIG or BURST_WRITE"
    .endif
    .endr
    .equ BD_CHIPID_CC2540, 0x8D             @ ug.txt CHIPID (0x624A): "CC2540: 0x8D"
    .equ BD_ST_LOCKED,   0x04               @ READ_STATUS bit 2 DEBUG_LOCKED
    .equ BD_CHUNK,       256                @ bytes per f_write
    .equ BD_BANK,        32768              @ bytes per flash bank

    .equ BD_R_DONE,      1
    .equ BD_R_NOTCC,     2
    .equ BD_R_LOCKED,    3
    .equ BD_R_CARD,      4
    .equ BD_R_NOANSWER,  5
    .equ BD_R_REFUSED,   6
    .equ BD_R_SIZE,      7
    .equ BD_R_MARKER,    8                  @ BLE_BAUD_PROBE = 1 only: a write marker on the card (design.md BM-2w R18)

    .section .bss_port.bledump, "aw", %nobits
    .balign 4
bd_buf:         .space BD_CHUNK             @ bytes read, written to the card per BD_CHUNK
bd_bw:          .space 4                    @ f_write: bytes written
bd_c_fmap:      .space 8                    @ the FMAP command, built per bank: 4, 0x57, 0x75, 0x9F, bank
    .global bd_result, bd_chipid, bd_info, bd_lv, bd_map
bd_result:      .space 2                    @ page Ld STATUS 120: low byte the last result (BD_R_*), high byte bd_runs,
                                            @ the count of read-outs (0xB3, 0xB6..0xBB) and whole-image writes (0xBC,
                                            @ bw_boot) started, wrapping at 256 (BM-1e C5': an app sees that its step ran)
bd_chipid:      .space 2                    @ GET_CHIP_ID answer, STATUS 121
bd_info:        .space 2                    @ CHIPINFO0, STATUS 122
bd_lv:          .space 2                    @ pin levels, four nibbles (BW-9), STATUS 123
bd_map:         .space 2                    @ role map of the last run (BW-9), STATUS 124

    .section .rodata.bledump, "a", %progbits
@ commands: count of input bytes, then the bytes (the command byte first)
bd_c_getid:     .byte 1, BD_C_GETID
bd_c_status:    .byte 1, BD_C_STATUS
bd_c_dptr_inf:  .byte 4, BD_C_INSTR3, 0x90, 0x62, 0x76      @ MOV DPTR,#0x6276 (CHIPINFO0)
bd_c_movx:      .byte 2, BD_C_INSTR1, 0xE0                  @ MOVX A,@DPTR
bd_c_dptr_bank: .byte 4, BD_C_INSTR3, 0x90, 0x80, 0x00      @ MOV DPTR,#0x8000 (start of the bank area)
bd_c_dptr_zero: .byte 4, BD_C_INSTR3, 0x90, 0x00, 0x00      @ MOV DPTR,#0x0000 (common area: bank 0)
bd_c_clra:      .byte 2, BD_C_INSTR1, 0xE4                  @ CLR A
bd_c_movc:      .byte 2, BD_C_INSTR1, 0x93                  @ MOVC A,@A+DPTR
bd_c_incdptr:   .byte 2, BD_C_INSTR1, 0xA3                  @ INC DPTR
bd_name:        .asciz "0:BLE112.BIN"
    .balign 4
@ role maps (BW-9): RESET pin, DC pin, DD pin, padding; pins 0 = PE14, 1 = PF12, 2 = PA0
bd_maps:        .byte 0, 1, 2, 0,  0, 2, 1, 0,  1, 0, 2, 0,  1, 2, 0, 0,  2, 0, 1, 0,  2, 1, 0, 0
    .balign 4
@ pins: GPIO base, pin number
bd_pins:        .word GPIOE_BASE, 14, GPIOF_BASE, 12, GPIOA_BASE, 0
@ pin descriptors per pin and kind (macros.inc GPIO_DESC; brd_pin_policy allows each, brd/gpio.s): RESET low (open
@ drain), RESET released (open drain, ODR 1: not driven), push-pull low 40 MHz (DC; DD before its input mode), input
@ with pull-up (DD), input with pull-down (the level probe), analog
    .macro BD_DESCS p, mask
bd_d_\p\()_rlow:
    GPIO_DESC \mask, GPIO_MODE_OUT, GPIO_SPEED_400K, GPIO_OT_OD, GPIO_PUPD_NONE, 0, BRD_LEVEL_LOW
bd_d_\p\()_rhigh:
    GPIO_DESC \mask, GPIO_MODE_OUT, GPIO_SPEED_400K, GPIO_OT_OD, GPIO_PUPD_NONE, 0, BRD_LEVEL_HIGH
bd_d_\p\()_pp:
    GPIO_DESC \mask, GPIO_MODE_OUT, GPIO_SPEED_40M, GPIO_OT_PP, GPIO_PUPD_NONE, 0, BRD_LEVEL_LOW
bd_d_\p\()_pu:
    GPIO_DESC \mask, GPIO_MODE_IN, GPIO_SPEED_40M, GPIO_OT_PP, GPIO_PUPD_UP, 0, BRD_LEVEL_HIGH
bd_d_\p\()_pd:
    GPIO_DESC \mask, GPIO_MODE_IN, GPIO_SPEED_400K, GPIO_OT_PP, GPIO_PUPD_DOWN, 0, BRD_LEVEL_KEEP
bd_d_\p\()_an:
    GPIO_DESC \mask, GPIO_MODE_AN, GPIO_SPEED_400K, GPIO_OT_PP, GPIO_PUPD_NONE, 0, BRD_LEVEL_KEEP
    .endm
    BD_DESCS e, 0x4000
    BD_DESCS f, 0x1000
    BD_DESCS a, 0x0001

    .section .text.bledump, "ax", %progbits

@ -----------------------------------------------------------------------------
@ bd_delay_ms - busy wait of at least r0 milliseconds on MSI 4.194304 MHz
@ In       : r0 = milliseconds
@ Clobbers : r0-r2, flags
@ Note     : fn_0800ECF6 runs cmp, bcs, nop, adds, b per iteration, at least 6 cycles: 840 iterations last at least
@            5040 / 4194304 Hz = 1.2 ms.  Used only on MSI (outside the card session).
@ -----------------------------------------------------------------------------
LFUNC bd_delay_ms
    movw r1, #840
    mul r0, r0, r1
    b fn_0800ECF6
ENDFUNC bd_delay_ms

@ -----------------------------------------------------------------------------
@ bd_pin - configure one bodge pin for a role (BW-9)
@ In       : r0 = pin (0 PE14, 1 PF12, 2 PA0), r1 = kind (BD_K_*)
@ Out      : r0 = brd_gpio_init's answer (0 done, 1 refused), 1 for a pin or kind out of range
@ Clobbers : r0-r3, r12, flags
@ Note     : one constant port base and descriptor per call of brd_gpio_init (tools/check_gpio.py decodes each)
@ -----------------------------------------------------------------------------
    .equ BD_K_RLOW,  0                      @ RESET low (open drain)
    .equ BD_K_RHIGH, 1                      @ RESET released (open drain, not driven)
    .equ BD_K_PP,    2                      @ push-pull low, 40 MHz (DC; DD before its input mode)
    .equ BD_K_PU,    3                      @ input with pull-up (DD)
    .equ BD_K_PD,    4                      @ input with pull-down (level probe)
    .equ BD_K_AN,    5                      @ analog
    .macro BD_CASE idx, port, desc
    cmp r12, #\idx
    bne 1f
    ldr r0, =\port
    ldr r1, =\desc
    bl brd_gpio_init
    pop {r4, pc}
1:
    .endm
LFUNC bd_pin
    push {r4, lr}
    movs r2, #6
    mla r12, r0, r2, r1                     @ r12 = pin * 6 + kind
    cmp r1, #BD_K_AN
    bhi 2f
    BD_CASE 0, GPIOE_BASE, bd_d_e_rlow
    BD_CASE 1, GPIOE_BASE, bd_d_e_rhigh
    BD_CASE 2, GPIOE_BASE, bd_d_e_pp
    BD_CASE 3, GPIOE_BASE, bd_d_e_pu
    BD_CASE 4, GPIOE_BASE, bd_d_e_pd
    BD_CASE 5, GPIOE_BASE, bd_d_e_an
    BD_CASE 6, GPIOF_BASE, bd_d_f_rlow
    BD_CASE 7, GPIOF_BASE, bd_d_f_rhigh
    BD_CASE 8, GPIOF_BASE, bd_d_f_pp
    BD_CASE 9, GPIOF_BASE, bd_d_f_pu
    BD_CASE 10, GPIOF_BASE, bd_d_f_pd
    BD_CASE 11, GPIOF_BASE, bd_d_f_an
    BD_CASE 12, GPIOA_BASE, bd_d_a_rlow
    BD_CASE 13, GPIOA_BASE, bd_d_a_rhigh
    BD_CASE 14, GPIOA_BASE, bd_d_a_pp
    BD_CASE 15, GPIOA_BASE, bd_d_a_pu
    BD_CASE 16, GPIOA_BASE, bd_d_a_pd
    BD_CASE 17, GPIOA_BASE, bd_d_a_an
2:  movs r0, #1
    pop {r4, pc}
ENDFUNC bd_pin
    .ltorg

@ -----------------------------------------------------------------------------
@ bd_nibble - store the levels of the bodge pins as nibble k of bd_lv
@ In       : r0 = k (0..3)
@ Clobbers : r0-r3, flags
@ -----------------------------------------------------------------------------
LFUNC bd_nibble
    push {r4, lr}
    lsls r4, r0, #2                         @ 4k
    bl brd_cc_levels
    lsl r0, r0, r4
    ldr r1, =bd_lv
    ldrh r2, [r1]
    orrs r2, r2, r0
    strh r2, [r1]
    pop {r4, pc}
ENDFUNC bd_nibble
    .ltorg

@ -----------------------------------------------------------------------------
@ bd_flush - wait (at most 200 ms) until the echo of the key code has been sent
@ Clobbers : r0-r3, r12, flags
@ -----------------------------------------------------------------------------
LFUNC bd_flush
    push {r4, lr}
    movs r4, #200
1:  ldr r0, =ble_txq_head
    ldrb r0, [r0]
    ldr r1, =ble_txq_tail
    ldrb r1, [r1]
    cmp r0, r1
    bne 2f                                  @ queue not empty
    bl ble_tx_idle
    cmp r0, #0
    bne 3f                                  @ queue empty and the transmitter idle
2:  movs r0, #1
    bl bd_delay_ms
    subs r4, r4, #1
    bne 1b
3:  pop {r4, pc}
ENDFUNC bd_flush
    .ltorg

@ -----------------------------------------------------------------------------
@ bd_read_flash - the card session: CHIPINFO0, every bank into 0:BLE112.BIN
@ Out      : r0 = BD_R_DONE, BD_R_CARD, BD_R_NOANSWER or BD_R_SIZE
@ Clobbers : r0-r3, r12, flags
@ -----------------------------------------------------------------------------
LFUNC bd_read_flash
    push {r4, r5, r6, r7, r8, r9, r10, lr}
    movs r4, #BD_R_CARD                     @ r4 = result
    movs r0, #1
    bl sys_clock_select                     @ card clock (PLL 32 MHz, or HSE)
    movs r0, #10
    bl fn_0801F84C                          @ card bring-up, 10 tries
    cmp r0, #0
    bne .Lbr_off
    ldr r1, =ff16_fatfs
    movs r0, #0
    bl fn_08021B80                          @ f_mount(0, fs)
    ldr r0, =ff16_fil_a
    ldr r1, =bd_name
    movs r2, #(FA_WRITE | FA_CREATE_ALWAYS)
    bl fn_08021BCC                          @ f_open
    cmp r0, #0
    bne .Lbr_off
    movs r4, #BD_R_NOANSWER
    ldr r0, =bd_c_dptr_inf
    movs r1, #1
    bl brd_cc_cmd
    cmp r1, #0
    bne .Lbr_close
    ldr r0, =bd_c_movx
    movs r1, #1
    bl brd_cc_cmd
    cmp r1, #0
    bne .Lbr_close
    ldr r1, =bd_info
    strh r0, [r1]
    movs r4, #BD_R_SIZE
    ubfx r0, r0, #4, #3                     @ FLASHSIZE: 1 = 32 KB .. 4 = 256 KB
    subs r0, r0, #1
    cmp r0, #3
    bhi .Lbr_close
    movs r5, #1
    lsl r5, r5, r0                          @ r5 = banks
    movs r6, #0                             @ r6 = bank
    ldr r0, =bd_c_fmap
    ldr r1, =(0x9F750004 | (BD_C_INSTR3 << 8))  @ 4, 0x57, 0x75, 0x9F (little endian); the command byte is
                                            @ BD_C_INSTR3, under the assembly check above
    str r1, [r0]
.Lbr_bank:
    movs r4, #BD_R_NOANSWER
    ldr r0, =bd_c_dptr_zero                 @ bank 0: the common area 0x0000-0x7FFF, always bank 0, also on 32 KB
    cmp r6, #0                              @ chips, whose bank area reads 0x00 (ug.txt 2.2.2 "CODE memory space")
    beq 2f
    ldr r0, =bd_c_fmap
    strb r6, [r0, #4]                       @ MOV 0x9F,#bank (FMAP)
    movs r1, #1
    bl brd_cc_cmd
    cmp r1, #0
    bne .Lbr_close
    ldr r0, =bd_c_dptr_bank
2:  movs r1, #1
    bl brd_cc_cmd
    cmp r1, #0
    bne .Lbr_close
    mov r7, #BD_BANK                        @ r7 = bytes left in the bank
    movs r8, #0                             @ r8 = bytes in bd_buf
    ldr r9, =bd_buf
.Lbr_byte:
    ldr r0, =bd_c_clra
    movs r1, #1
    bl brd_cc_cmd
    mov r10, r1
    ldr r0, =bd_c_movc
    movs r1, #1
    bl brd_cc_cmd
    orr r10, r10, r1
    strb r0, [r9, r8]                       @ the flash byte
    ldr r0, =bd_c_incdptr
    movs r1, #1
    bl brd_cc_cmd
    orrs r10, r10, r1
    bne .Lbr_close                          @ a command got no answer
    add r8, r8, #1
    cmp r8, #BD_CHUNK
    bne 1f
    movs r4, #BD_R_CARD
    ldr r3, =bd_bw
    mov r2, #BD_CHUNK
    mov r1, r9
    ldr r0, =ff16_fil_a
    bl fn_08021F60                          @ f_write
    cmp r0, #0
    bne .Lbr_close
    ldr r0, =bd_bw
    ldr r0, [r0]
    cmp r0, #BD_CHUNK
    bne .Lbr_close                          @ short write: card full
    movs r8, #0
    movs r4, #BD_R_NOANSWER                 @ the chunk is on the card: a command failing from here is no answer
1:  subs r7, r7, #1
    bne .Lbr_byte
    adds r6, r6, #1
    cmp r6, r5
    bne .Lbr_bank
    movs r4, #BD_R_DONE
.Lbr_close:
    ldr r0, =ff16_fil_a
    bl fn_0802224C                          @ f_close
    cmp r0, #0
    it ne
    movne r4, #BD_R_CARD                    @ the directory entry was not written
.Lbr_off:
    bl fn_08022932                          @ card off
    movs r0, #0
    bl sys_clock_select                     @ run clock
    mov r0, r4
    pop {r4, r5, r6, r7, r8, r9, r10, pc}
ENDFUNC bd_read_flash
    .ltorg

@ -----------------------------------------------------------------------------
@ bd_run - BW-3 / BW-9: the whole read-out with one role map (key codes 0xB3, 0xB6..0xBB)
@ In       : r0 = map (0..5, bd_maps)
@ Out      : - (bd_result, bd_lv, bd_map)
@ Clobbers : r0-r3, r12, flags
@ Context  : main only (ble/commands.s key code dispatch)
@ -----------------------------------------------------------------------------
FUNC bd_run
    push {r4, r5, r6, r7, r8, lr}
    ldr r1, =bd_result
    ldrb r2, [r1, #1]
    adds r2, r2, #1
    strb r2, [r1, #1]                       @ BM-1e C5': bd_runs (STATUS 120 high byte) + 1 at every run, wrapping
    movs r4, #BD_R_REFUSED
    ldr r1, =bd_map
    strh r0, [r1]
    ldr r1, =bd_lv
    movs r2, #0
    strh r2, [r1]                           @ no levels yet
    cmp r0, #5
    bhi .Lbd_store                          @ no such map
    ldr r1, =bd_maps
    add r1, r1, r0, lsl #2
    ldrb r6, [r1]                           @ r6 = RESET pin
    ldrb r7, [r1, #1]                       @ r7 = DC pin
    ldrb r8, [r1, #2]                       @ r8 = DD pin
    ldr r0, =bft_active
    ldrb r0, [r0]
    cmp r0, #0
    bne .Lbd_store                          @ the page Ld owns the link
    ldr r0, =ble_usart_on
    ldrb r0, [r0]
    cmp r0, #0
    beq .Lbd_store                          @ Bluetooth off: nothing to read from
    bl bd_flush                             @ the echo of the key code first
    bl usart2_deinit_pf15_low               @ link down, module supply off, PD3..PD5 analog
.if BLE_BAUD_PROBE
    bl bw_marker_any                        @ a write unfinished: its reference 0:BLE112.BIN must stay
    movs r4, #BD_R_MARKER
    cmp r0, #0
    beq 1f
    bl usart2_init_pf15_high                @ module on from a power-on reset, link up again
    b .Lbd_store
1:
.endif
    ldr r0, =GPIOD_BASE
    ldr r1, =ble_desc_usart_rts_low
    bl brd_gpio_init                        @ PD4 low: the module's CTS does not float
    mov r0, r7
    movs r1, #BD_K_PP
    bl bd_pin                               @ DC low (push-pull, 40 MHz) before RESET goes low: this edge is not one
                                            @ of the two falling DC edges of the entry, should the module still be
                                            @ powered from its capacitors
    mov r0, r8
    movs r1, #BD_K_PP
    bl bd_pin                               @ DD: output type push-pull and speed 40 MHz written, low
    mov r0, r8
    movs r1, #BD_K_PU
    bl bd_pin                               @ DD input with pull-up
    mov r0, r6
    movs r1, #BD_K_RLOW
    bl bd_pin                               @ RESET low (open drain)
    ldr r12, =bd_pins
    add r3, r12, r8, lsl #3
    ldr r2, [r3]                            @ DD port
    ldr r3, [r3, #4]                        @ DD pin number
    add r12, r12, r7, lsl #3
    ldr r0, [r12]                           @ DC port
    ldr r1, [r12, #4]                       @ DC pin number
    bl brd_cc_select
    mov r0, #0x8000
    ldr r1, =(GPIOF_BASE + GPIO_BSRRL)
    strh r0, [r1]                           @ PF15 high: module supply on, held in reset
    movs r0, #20
    bl bd_delay_ms
    bl brd_cc_dc_pulse                      @ two falling edges on DC with RESET low (ug.txt 3.1)
    bl brd_cc_dc_pulse
    mov r0, r6
    movs r1, #BD_K_RHIGH
    bl bd_pin                               @ RESET released: R60 pulls RESET up, debug mode
    movs r0, #1
    bl bd_delay_ms
    movs r0, #0
    bl bd_nibble                            @ levels 0: after the release
    movs r4, #BD_R_NOANSWER
    ldr r0, =bd_c_getid
    movs r1, #2
    bl brd_cc_cmd                           @ GET_CHIP_ID first: CHIP_ERASE is disabled from here on
    ldr r2, =bd_chipid
    strh r0, [r2]
    ldr r2, =cc_first
    ldrb r2, [r2]
    lsl r2, r2, r8                          @ DD level at the DD pin's bit (bit = pin index)
    orr r2, r2, #8
    ldr r3, =bd_lv
    ldrh r12, [r3]
    orr r12, r12, r2, lsl #4
    strh r12, [r3]                          @ levels 1: DD at the first ready check
    cmp r1, #0
    bne .Lbd_end
    movs r4, #BD_R_NOTCC
    lsrs r0, r0, #8
    cmp r0, #BD_CHIPID_CC2540
    bne .Lbd_end
    movs r4, #BD_R_NOANSWER
    ldr r0, =bd_c_status
    movs r1, #1
    bl brd_cc_cmd
    cmp r1, #0
    bne .Lbd_end
    movs r4, #BD_R_LOCKED
    tst r0, #BD_ST_LOCKED
    bne .Lbd_end
    bl bd_read_flash
    mov r4, r0
.Lbd_end:
    mov r0, r6
    movs r1, #BD_K_RLOW
    bl bd_pin                               @ RESET low again
    movs r0, #1
    bl bd_delay_ms
    mov r0, r7
    movs r1, #BD_K_PD
    bl bd_pin                               @ DC input with pull-down
    mov r0, r8
    movs r1, #BD_K_PD
    bl bd_pin                               @ DD input with pull-down
    movs r0, #1
    bl bd_delay_ms
    movs r0, #2
    bl bd_nibble                            @ levels 2: RESET low, DC and DD pulled down
    mov r0, r6
    movs r1, #BD_K_PD
    bl bd_pin                               @ RESET pin input with pull-down: released, every bodge pin an input
    movs r0, #5
    bl bd_delay_ms
    movs r0, #3
    bl bd_nibble                            @ levels 3: all three pulled down
    mov r0, r6
    movs r1, #BD_K_RLOW
    bl bd_pin                               @ RESET low
    movs r0, #1
    bl bd_delay_ms
    mov r0, r7
    movs r1, #BD_K_AN
    bl bd_pin                               @ DC analog: no drive into the module once unpowered
    mov r0, r8
    movs r1, #BD_K_AN
    bl bd_pin                               @ DD analog: its pull off before the supply goes (BW revised 3 item 6)
    mov r0, #0x8000
    ldr r1, =(GPIOF_BASE + GPIO_BSRRH)
    strh r0, [r1]                           @ module supply off
    movs r0, #100
    bl bd_delay_ms
    mov r0, r6
    movs r1, #BD_K_AN
    bl bd_pin                               @ RESET pin analog: RESET free
    bl usart2_init_pf15_high                @ module on from a power-on reset, link up again
.Lbd_store:
    ldr r0, =bd_result
    strb r4, [r0]                           @ the result in the low byte; the high byte is bd_runs (BM-1e C5')
    pop {r4, r5, r6, r7, r8, pc}
ENDFUNC bd_run
    .ltorg

.if BLE_BAUD_PROBE
@ -----------------------------------------------------------------------------
@ BM-1t (design.md "BM-1t revised", build switch BLE_BAUD_PROBE): the steps of bd_run that ble/blewrite.s shares, with
@ the role map 0 only (RESET PE14, DC PF12, DD PA0: the wiring of the drawing).  bd_run itself is unchanged.
@ -----------------------------------------------------------------------------

@ -----------------------------------------------------------------------------
@ bd_link_stop - the link stop of bd_run: refused while the page Ld owns the link or Bluetooth is off
@ In       : -
@ Out      : r0 = 0 the link is down (echo of the key code sent first, module supply off, PD3..PD5 analog),
@            1 refused (nothing changed)
@ Clobbers : r0-r3, r12, flags
@ Stack    : 8 bytes (r4, lr), and what bd_flush / usart2_deinit_pf15_low use
@ RAM      : reads bft_active, ble_usart_on
@ Context  : main only (ble/blewrite.s bw_run)
@ -----------------------------------------------------------------------------
FUNC bd_link_stop
    push {r4, lr}
    ldr r0, =bft_active
    ldrb r0, [r0]
    cbnz r0, 1f                             @ the page Ld owns the link
    ldr r0, =ble_usart_on
    ldrb r0, [r0]
    cbz r0, 1f                              @ Bluetooth off
    bl bd_flush                             @ the echo of the key code first
    bl usart2_deinit_pf15_low               @ link down, module supply off, PD3..PD5 analog
    movs r0, #0
    pop {r4, pc}
1:  movs r0, #1
    pop {r4, pc}
ENDFUNC bd_link_stop
    .ltorg

@ -----------------------------------------------------------------------------
@ bd_open - debug mode with map 0: the steps of bd_run from PD4 low to READ_STATUS, without the level nibbles
@ In       : - (the link is down: bd_link_stop, or not started since the reset); system clock MSI (bd_delay_ms)
@ Out      : r0 = 0 in debug mode with the CPU halted and debug not locked, else BD_R_NOANSWER, BD_R_NOTCC or
@            BD_R_LOCKED; r1 = the GET_CHIP_ID answer (CHIPID << 8 | CHVER, 0 when none); r2 = the READ_STATUS byte
@            (0 when not read)
@ Clobbers : r0-r3, r12, flags
@ Stack    : 16 bytes (r4-r6, lr), and what brd_gpio_init / brd_cc_cmd use
@ RAM      : writes cc_pin (brd_cc_select), cc_first
@ Context  : main only (ble/blewrite.s bw_run, bb_probe)
@ Note     : PD4 low (the module's CTS), DC low push-pull, DD push-pull low then input with pull-up, RESET low (open
@            drain); module supply on (PF15), 20 ms; two DC pulses with RESET low (ug.txt 3.1); RESET released, 1 ms;
@            GET_CHIP_ID first (CHIP_ERASE is disabled from here until the next reset, SWRU191F Table 3-1 l.2941-2943),
@            then READ_STATUS (SWRU191F Table 3-3 l.3073-3118: bit 2 DEBUG_LOCKED, bit 1 OSCILLATOR_STABLE).
@ -----------------------------------------------------------------------------
FUNC bd_open
    push {r4, r5, r6, lr}
    ldr r0, =GPIOD_BASE
    ldr r1, =ble_desc_usart_rts_low
    bl brd_gpio_init                        @ PD4 low: the module's CTS does not float
    movs r0, #1
    movs r1, #BD_K_PP
    bl bd_pin                               @ DC (PF12) low, push-pull, 40 MHz, before RESET goes low
    movs r0, #2
    movs r1, #BD_K_PP
    bl bd_pin                               @ DD (PA0): output type push-pull and speed 40 MHz written, low
    movs r0, #2
    movs r1, #BD_K_PU
    bl bd_pin                               @ DD input with pull-up
    movs r0, #0
    movs r1, #BD_K_RLOW
    bl bd_pin                               @ RESET (PE14) low (open drain)
    ldr r0, =GPIOF_BASE
    movs r1, #12
    ldr r2, =GPIOA_BASE
    movs r3, #0
    bl brd_cc_select                        @ DC PF12, DD PA0
    mov r0, #0x8000
    ldr r1, =(GPIOF_BASE + GPIO_BSRRL)
    strh r0, [r1]                           @ PF15 high: module supply on, held in reset
    movs r0, #20
    bl bd_delay_ms
    bl brd_cc_dc_pulse                      @ two falling edges on DC with RESET low (ug.txt 3.1)
    bl brd_cc_dc_pulse
    movs r0, #0
    movs r1, #BD_K_RHIGH
    bl bd_pin                               @ RESET released: R60 pulls RESET up, debug mode
    movs r0, #1
    bl bd_delay_ms
    movs r4, #BD_R_NOANSWER                 @ r4 = result
    movs r5, #0                             @ r5 = GET_CHIP_ID answer
    movs r6, #0                             @ r6 = status byte
    ldr r0, =bd_c_getid
    movs r1, #2
    bl brd_cc_cmd                           @ GET_CHIP_ID first: CHIP_ERASE is disabled from here on
    cmp r1, #0
    bne 9f
    mov r5, r0
    movs r4, #BD_R_NOTCC
    lsrs r0, r0, #8
    cmp r0, #BD_CHIPID_CC2540
    bne 9f
    movs r4, #BD_R_NOANSWER
    ldr r0, =bd_c_status
    movs r1, #1
    bl brd_cc_cmd
    cmp r1, #0
    bne 9f
    mov r6, r0
    movs r4, #BD_R_LOCKED
    tst r0, #BD_ST_LOCKED
    bne 9f
    movs r4, #0
9:  mov r0, r4
    mov r1, r5
    mov r2, r6
    pop {r4, r5, r6, pc}
ENDFUNC bd_open
    .ltorg

@ -----------------------------------------------------------------------------
@ bd_close - leave debug mode by a power cycle, RESET held low until the module supply is off (no level steps)
@ In       : - (bd_open ran); system clock MSI (bd_delay_ms)
@ Out      : - (module unpowered, PE14 / PF12 / PA0 analog; the link is not started)
@ Clobbers : r0-r3, r12, flags
@ Stack    : 8 bytes (r4, lr), and what bd_pin uses
@ Context  : main only (ble/blewrite.s bw_run, bb_probe)
@ Note     : RESET low, 1 ms; DC and DD analog (no drive into the module once unpowered, BW revised 3 item 6); supply
@            off with RESET still low, 100 ms; RESET pin analog.  The module never leaves reset between the debug
@            session and the power-off, so it does not run its firmware in debug mode.
@ -----------------------------------------------------------------------------
FUNC bd_close
    push {r4, lr}
    movs r0, #0
    movs r1, #BD_K_RLOW
    bl bd_pin                               @ RESET low
    movs r0, #1
    bl bd_delay_ms
    movs r0, #1
    movs r1, #BD_K_AN
    bl bd_pin                               @ DC analog
    movs r0, #2
    movs r1, #BD_K_AN
    bl bd_pin                               @ DD analog: its pull off before the supply goes
    mov r0, #0x8000
    ldr r1, =(GPIOF_BASE + GPIO_BSRRH)
    strh r0, [r1]                           @ module supply off, RESET still low
    movs r0, #100
    bl bd_delay_ms
    movs r0, #0
    movs r1, #BD_K_AN
    bl bd_pin                               @ RESET pin analog: RESET free
    pop {r4, pc}
ENDFUNC bd_close
    .ltorg
.endif

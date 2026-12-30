@ =============================================================================
@ lrng.s - SET: SETUP page LrnG / LAuto, autorange while logging (production image only, FEATURES.md 2.56, IMP-78,
@ GitHub issue 53)
@
@ SET module.  The page (item 50, in the measurement walk after tr, and after Ch with tr-Ch) chooses the range of a log:
@ "LrnG " (default, as v2.05: the log keeps the range it starts on) or "LAuto" (a log started while the meter shows
@ AUTO keeps autoranging).  log/log.s log_start reads set_lrng_saved.
@ The page uses the sub display only (like btOn): long SETUP starts the edit (the sub display blinks), REL or PEAK
@ switches, long SETUP again saves, SETUP short leaves without a save; an edit that times out re-reads the EEPROM
@ (fn_0800D190), and outside an edit the page always shows the saved value (set_lrng_draw).
@ Storage: EEPROM 0x2D9 (EEPROM_MAP.md 4.1), 1 = on; any other value (0, an erased 0xFF) reads as off and the byte is
@ left as found.  The byte is written only here (and by a cal.bin restore).
@
@ Context: main only.
@ =============================================================================

    .syntax unified
    .cpu cortex-m3
    .thumb
    .include "macros.inc"
    .include "hw.inc"
    .include "ram_v205.inc"
    .include "config.inc"

    .equ SET_LRNG_EEPROM,     0x2D9         @ EEPROM offset of the setting (EEPROM_MAP.md 4.1)
    .equ SET_LRNG_ITEM,       50            @ the page LrnG / LAuto (set/setup.s SET_ITEM_LRNG)
    .equ set_lrng_redraw,     v_20008062    @ sub display redraw request
    .equ set_lrng_commit,     v_2000805B    @ LCD commit request
    .equ set_lrng_item,       v_20008037    @ set_item
    .equ set_lrng_edit_on,    v_2000806E    @ set_edit

    .section .bss_port.set, "aw", %nobits
@ set_lrng_on: the page's value, 0 = off, 1 = on (the value being edited while the page is in edit mode, else the
@ saved value, which set_lrng_draw copies here; written by the page and by ble/bftset.s PUT)
@ set_lrng_saved: the value in the EEPROM (set by set_lrng_load and by the save); read by log/log.s log_start and by
@ ble/bftset.s GET
    .global set_lrng_on, set_lrng_saved
set_lrng_on:    .space 1
set_lrng_saved: .space 1

    .section .rodata.set.lrng, "a", %progbits
@ set_lrng_texts: the page text per value, five characters each
set_lrng_texts:
    .ascii "LrnG "
    .ascii "LAuto"
    .size set_lrng_texts, . - set_lrng_texts

    .section .text.set.lrng, "ax", %progbits

@ -----------------------------------------------------------------------------
@ set_lrng_load - the setting from EEPROM 0x2D9
@ Replaces : nothing in v2.05 (new: EEPROM 0x2D9 is not accessed by v2.05)
@ In/Out   : - / -
@ Clobbers : r0-r3, r12, flags (AAPCS)
@ Context  : main only (set_state_reset at boot and after a STOP wake; fn_0800D190 when an edit of the page times out)
@ RAM      : writes set_lrng_on, set_lrng_saved
@ Spec     : EEPROM_MAP.md 4.1 (only 1 reads as on; 0, 0xFF and any other value read as off; the byte is left as found)
@ -----------------------------------------------------------------------------
FUNC set_lrng_load
    push {r4, lr}
    movw r0, #SET_LRNG_EEPROM
    bl eeprom_read_u8                       @ r0 = EEPROM byte 0x2D9 (cache or EEPROM, NVM reader)
    cmp r0, #1
    it ne
    movne r0, #0                            @ not 1 (an erased 0xFF included): off, the byte is left as found
    ldr r1, =set_lrng_on
    strb r0, [r1]
    ldr r1, =set_lrng_saved
    strb r0, [r1]
    pop {r4, pc}
ENDFUNC set_lrng_load

@ -----------------------------------------------------------------------------
@ set_lrng_edit - edit action of the page (setup item 50)
@ Replaces : nothing in v2.05 (new; model: set_btpon_edit, a two-value toggle)
@ In       : r0 = action: 1 up, 2 down, 100 save
@ Out      : -
@ Clobbers : r0-r3, r12, flags (AAPCS)
@ Context  : main only (fn_080165F4; bftset.s with action 100 after a Bluetooth PUT)
@ RAM      : reads and writes set_lrng_on; the save writes set_lrng_saved; writes the sub display redraw request
@ Note     : up and down both switch between off and on; save writes EEPROM 0x2D9 through set_nvm_store (class
@            SETTINGS; NVM skips a byte that does not change) and makes the value the saved one.  It acts at the next
@            log start.
@ -----------------------------------------------------------------------------
FUNC set_lrng_edit
    push {r4, lr}
    uxtb r4, r0                             @ action
    ldr r1, =set_lrng_on
    ldrb r0, [r1]
    cmp r4, #100
    beq .Llr_save
    eor r0, r0, #1                          @ up or down: the other value
    strb r0, [r1]
    b .Llr_redraw
.Llr_save:
    mov r4, r0                              @ r4 = the value to save
    mov r1, r0                              @ value
    movw r0, #SET_LRNG_EEPROM
    movs r2, #1                             @ one byte
    bl set_nvm_store                        @ r0 = status
    cbnz r0, .Llr_redraw                    @ refused (battery under 4.1 V) or failed: the saved value stays the EEPROM's
    ldr r2, =set_lrng_saved
    strb r4, [r2]                           @ written: the saved value is the new one
.Llr_redraw:
    movs r0, #1
    ldr r1, =set_lrng_redraw
    strb r0, [r1]                           @ redraw the sub display
    pop {r4, pc}
ENDFUNC set_lrng_edit

@ -----------------------------------------------------------------------------
@ set_lrng_draw - draw the page: "LrnG " or "LAuto" on the sub display
@ Replaces : nothing in v2.05 (new; fn_0801797C calls it for item 50)
@ In/Out   : - / -
@ Clobbers : r0-r3, r12, flags (AAPCS)
@ Context  : main only (fn_0801797C)
@ RAM      : reads set_edit, set_item, set_lrng_saved; reads and writes set_lrng_on; writes lcd_shadow (sub minus and
@            decimal points off, five characters), commit request
@ Note     : outside an edit of this page set_lrng_saved is copied to set_lrng_on first, so an edit left without a
@            save (SETUP short, the dial, a mode change) is not shown, sent or saved later.
@ -----------------------------------------------------------------------------
FUNC set_lrng_draw
    push {r4, lr}
    ldr r4, =set_lrng_on
    ldr r0, =set_lrng_edit_on
    ldrb r0, [r0]
    cbz r0, 1f                              @ no edit: show the saved value
    ldr r0, =set_lrng_item
    ldrb r0, [r0]
    cmp r0, #SET_LRNG_ITEM
    beq 2f                                  @ this page being edited: show the edit value
1:  ldr r0, =set_lrng_saved
    ldrb r0, [r0]
    strb r0, [r4]                           @ the saved value is also the start value of the next edit
2:  ldr r0, =lcd_shadow
    ldr r1, [r0, #0x10]
    bic r1, r1, #0x20000000                 @ sub minus sign off
    str r1, [r0, #0x10]
    movs r0, #0                             @ decimal point code 0: none
    bl fn_08017FB4                          @ clear the sub display decimal points
    ldrb r0, [r4]
    and r0, r0, #1                          @ 0 or 1 (the mask keeps the index in the table)
    add r0, r0, r0, lsl #2                  @ value * 5
    ldr r1, =set_lrng_texts
    add r1, r1, r0                          @ r1 = text of the value
    movs r0, #1                             @ sub display
    bl lcd_draw_5char
    movs r0, #1
    ldr r1, =set_lrng_commit
    strb r0, [r1]                           @ commit the shadow
    pop {r4, pc}
ENDFUNC set_lrng_draw

    .ltorg

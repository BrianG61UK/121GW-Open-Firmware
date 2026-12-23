@ =============================================================================
@ blewrite.s - BLE: the BLE112 module's UART baud (read at power-on) and the write of its flash pages 62 / 63
@ (BM-1t, BM-1n)
@
@ Built only with the build switch BLE_BAUD_PROBE = 1 (src/inc/config.inc; design.md "BM-1t revised", owner
@ 2026-12-18: "Build switch, my meter"): the image for the owner's meter with the debug bodge of design.md "BW revised 2"
@ (BLE112 CN2-1 RESET -> PE14, CN2-4 DC -> PF12, CN2-5 DD -> PA0).  With the switch 0 this file assembles to nothing.
@ Every step uses the role map 0 of ble/bledump.s (RESET PE14, DC PF12, DD PA0) through bd_open / bd_close there, and
@ the bit level of brd/ccdbg.s (brd_cc_cmd, brd_cc_burst).
@
@ CC2540 facts used here, all from TI SWRU191F (scratchpad research_dl/swru191f.txt, line numbers l.):
@   debug commands Table 3-1 l.2941-3016: CHIP_ERASE 0001 0xxx, WR_CONFIG 0001 1xxx (1 input byte, 1 output byte),
@   READ_STATUS 0011 0xxx, DEBUG_INSTR 0101 0xyy (yy = instruction bytes, output A), BURST_WRITE 1000 0kkk + 1 byte
@   (11-bit count b10..b0, then the data bytes, 1 output byte; figure 3-5 l.3027-3031);
@   debug configuration Table 3-2 l.3042-3062: bit 5 SOFT_POWER_MODE, bit 2 DMA_PAUSE ("The DMA registers must not be
@   accessed while this bit is set"), bit 1 TIMER_SUSPEND; debug status Table 3-3 l.3073-3118: bit 1
@   OSCILLATOR_STABLE ("required for debug commands ... DEBUG_INSTR", l.3070-3071), bit 2 DEBUG_LOCKED;
@   8051 opcodes Table 2-3: 0x90 MOV DPTR,#data16 (l.2117), 0xE0 MOVX A,@DPTR (l.2121), 0xF0 MOVX @DPTR,A (l.2123),
@   0x74 MOV A,#data (l.2105), 0x75 MOV direct,#data (l.2113), 0xE5 MOV A,direct (l.2103), 0x44 ORL A,#data (l.2074),
@   0xE4 CLR A (l.2094), 0x93 MOVC A,@A+DPTR (l.2118), 0xA3 INC DPTR (l.2056); the byte order of 0x90 and 0x75 is the
@   one of ble/bledump.s (bd_c_dptr_inf, bd_c_fmap);
@   XDATA: SRAM 0x0000..SRAM_SIZE-1 (l.1462), SRAM_SIZE 8 KB on the CC2540 (l.708), the DATA space in its upper 256
@   bytes 0x1F00..0x1FFF (l.1486-1487); XREG DBGDATA 0x6260, FCTL 0x6270, FADDRL 0x6271, FADDRH 0x6272, FWDATA 0x6273,
@   CHIPINFO0 0x6276 (l.1750-1758; registers l.3232, 4157-4218, 3257); SFR FMAP 0x9F (l.1640, 1864), CLKCONSTA 0x9E
@   (l.1653, 3754), DMAIRQ 0xD1, DMA1CFGL / H 0xD2 / 0xD3, DMA0CFGL / H 0xD4 / 0xD5, DMAARM 0xD6 (l.1594-1600,
@   5502-5590);
@   CHIPINFO0 bits 6:4 FLASHSIZE, 011 = 128 KB (l.3257-3262); FMAP selects the 32 KB bank seen at CODE 0x8000 (l.1864);
@   flash: 2048-byte pages, 32-bit words, FADDRH:FADDRL = word address, page erase addresses FADDRH[7:1] on the CC2540
@   (l.3923-3931); write procedure, 20 us per word, CLKCONSTA.CLKSPD 000 or 001 while writing (l.3945-3972); DMA flash
@   write: single mode, byte, source increment 1, destination FWDATA fixed, trigger FLASH 18, high priority, armed
@   before FCTL.WRITE is set (l.4027-4083, 4137-4145); page erase by FCTL.ERASE, poll BUSY (l.4089-4128; TI's example
@   l.4121-4126 sets ERASE as FCTL |= 0x01); FCTL bits BUSY 7, FULL 6, ABORT 5 (set when the page is locked), CM 3:2,
@   WRITE 1, ERASE 0 (l.4157-4199);
@   DMA: arming takes nine system clocks (l.5039), single mode "On a trigger, a single DMA transfer occurs, and the DMA
@   channel awaits the next trigger.  After the number of transfers specified by the transfer count is completed ...
@   the DMA channel is disarmed" (l.5275-5277); high priority "DMA access always prevails over CPU access" (l.5291);
@   DMAIRQ flag set on channel completion whatever IRQMASK is (l.5347-5349); descriptor Table 8-2 (l.5418-5490), big
@   endian (l.5359-5360); triggers FLASH 18 (l.5398), DBG_BW 31 (l.5412); DMAARM / DMAIRQ bits (l.5502-5590);
@   DBGDATA is updated by each BURST_WRITE data byte and each update is a DBG_BW trigger (l.3005-3007, 3232-3237).
@
@ Command guard (design.md "BM-1t revised"): every command is a constant of the table below, checked at assembly time.
@ BB_CMD (the power-on read and every read of the write command): the full guard of ble/bledump.s (no 00010xxx
@ CHIP_ERASE, 00011xxx WR_CONFIG, 1000xxxx BURST_WRITE; DEBUG_INSTR only) and no MOVX @DPTR,A / @Ri,A instruction.
@ BW_CMD (the write steps only): DEBUG_INSTR 0x55..0x57, WR_CONFIG only as 0x1D 0x22, BURST_WRITE only as 0x81 0x00;
@ CHIP_ERASE never.  The two commands built in RAM (MOV A,#data and MOV FMAP,#bank) take their command byte from
@ BW_C_INSTR2 / BW_C_INSTR3 under the same check.
@
@ D1 (bb_probe, design.md "BM-1t revised" D1, "BM-1t code revised" m1): once after the reset (sys/main.s), the
@ module's two UART set-up records 0x1FF07..0x1FF09 and 0x1FF31..0x1FF33 (U1UCR, BAUD_E, BAUD_M each; design.md
@ "BM-1t design" A) are read: BAUD_E / BAUD_M of both records 0B D8 -> 115200 (SWRU191F Table 17-1: BAUD_M 216,
@ BAUD_E 11), both 09 3B -> 19200, any other pair or any failure -> 19200.  RESET stays low from the read to the
@ power-off (bd_close), no level steps.  ble_baud_fast holds the answer for usart2_init_pf15_high (ble/usart.s); a wake
@ from auto power-off keeps the RAM and does not read again.
@
@ Write (bw_run, key code 0xB4, design.md "BM-1t revised" order, "BM-1t code revised", "BM-1n design"): every page
@ among 62 (0x1F000..0x1F7FF, GATT data and script) and 63 (0x1F800..0x1FFFF, hardware / device data) that differs
@ between the module and 0:BLEW.BIN is written, page 62 first, each with the same sequence (CC2540 RAM load in bursts
@ and read back, FADDR = page << 1 : 0x00, erase, poll, DMA write, poll, ABORT 0, DMAIRQ channel 1); link stop, debug entry
@ (bd_open, OSCILLATOR_STABLE), then in one card session: f_mount answered 0, 0:BLE112.BIN (the 0xB3 read-out of this
@ module) is 131072 bytes and its 0x1FFC0..0x1FFFF are kept in bw_ref (the file stays open in ff16_fil_b to the end of
@ the session); 0:BLEW.BIN is 131072 bytes, CHIPINFO0 says 128 KB, the file's 0x1FFF0..0x1FFFF are all 0xFF, the
@ file's 0x1FFC0..0x1FFFF equal bw_ref, 0:BLE112.BIN equal to 0:BLEW.BIN over 0x00000..0x18FFF (bw_ref_same: card
@ file against card file, so with the module compare below the reference is this chip's read-out; page 62 is left out
@ because 0:BLEW.BIN may change it, pages 50..61 as in bw_verify), the battery rule of bft_install (low-battery flag clear, at least 4.80 V,
@ ble/bft.s:101, 878), the module's whole flash against the file (no byte below page 62 different, pages 50..61 store
@ band not compared; page 62 any difference; in 0x1FFC0..0x1FFFF each module byte equal to the file byte or a state on
@ the way to it, (module AND file) = file, as flash writes only clear bits and an erased byte is 0xFF, SWRU191F 6.2;
@ page 62 or 63 different, bw_page bits 7:6 = which), CLKCONSTA.CLKSPD 000 or 001, WR_CONFIG 0x22 (SOFT_POWER_MODE 1,
@ DMA_PAUSE 0, TIMER_SUSPEND 1), the two DMA descriptors written into the CC2540 RAM and read back, DMA0CFG / DMA1CFG,
@ then the RAM load (bw_load) of the first page to write (62 when it differs, else 63): DMAIRQ cleared, channel 0
@ armed, the file's page sent in 8 BURST_WRITE commands of 256 bytes into the CC2540 RAM (one 2048-transfer
@ single-mode channel), DMAIRQ channel 0 done, the CC2540 RAM read back with MOVX against the file; card off, MSI: 20
@ new battery readings (adc_ch5_process, they replace its whole 20-entry history) and the battery rule again, once,
@ before the first erase; the marker file 0:BLEW.RUN created and found present by f_stat (bw_mark 1; else result 4,
@ nothing erased); per page (bw_flash): FADDR page << 1 : 0x00, page erase (FCTL ERASE, first poll after
@ bw_delay_ms(25), poll BUSY, ABORT 0), FADDR again, DMAIRQ cleared, channel 1 armed, FCTL WRITE (first poll after
@ bw_delay_ms(15), poll WRITE / BUSY, ABORT 0, DMAIRQ channel 1 done); when page 62 was written and page 63 differs, a
@ card session loads page 63 the same way (bw_load), checks the CC2540 RAM 0x07C0..0x07FF (the page's last 64 bytes)
@ equal to bw_ref with its last 16 bytes 0xFF (bw_tail_ram), then 20 new battery readings and the rule again, before
@ its bw_flash; a last card session reads the whole flash back against the file; on result 1 or 13 0:BLEW.RUN is
@ deleted (bw_mark 2); the D1 state: from the module's records read by the read-back (result 1) or, when page 63's
@ erase command was not sent, by the last whole-flash read (bw_raw [6] = 1), else 19200 once an erase was sent; power
@ cycle (bd_close) and the link up again.  The key code starts it (bw_run); in this build bw_boot (sys/main.s, after
@ bb_probe at power-on) starts it without the link when 0:BLEW.RUN exists, so a write stopped by a power loss or a
@ fault is repeated with the same file at the next power-on.  The routine blocks the main loop to its end, so no key
@ and no auto power-off (main loop step 14, pwr/poweroff.s) is acted on during the erases and writes.
@ The tail rule and bw_ref: a key or address that is not this module's is never written; after a failed erase or write
@ (results 19..25 or 28, or power lost) the tail holds 0xFF or part-written bytes of the file, which pass, and page 62
@ has no tail rule, so the same file (the a1 / a2 image or the backup) written again repairs pages 62 and 63.
@ 0:BLE112.BIN stays on the card for that.
@ Way back: the backup of the module (0:BLE112.BIN read by key 0xB3) copied to the card as BLEW.BIN, the same key.
@ FCTL commands: the two that set ERASE / WRITE and every FCTL poll read wait for DD ready up to BW_READY_TRIES 8-clock
@ waits (brd_cc_cmd r1 bits 31:8), the other commands up to CC_READY_TRIES (brd/ccdbg.s).  One wait of the loop in
@ brd_cc_cmd runs 80 instructions other than NOP (ldr, tst, beq, bl, subs, bne there; push, 6 ldr, 2 movs, 8 x 8 bit
@ instructions, pop in cc_in), at least one cycle each; MSI is at most 4194304 Hz + 6 % (CK_RANGE_HZ, sys/msical.s:59-60)
@ = 4445962 Hz, so 3072 waits last at least 3072 x 80 / 4445962 s = 55.2 ms.
@ Interrupts: brd_cc_burst masks them from its first command byte to the last data byte, 258 bytes (2064 DC clocks)
@ per burst, 8 bursts per write, at the card clock SYSCLK 32 MHz (sys/clock.s sys_pll_session; MSI when that failed,
@ slower).  Lower bound per burst from brd/ccdbg.s cc_out, each instruction at least one cycle, IT not counted and of
@ movne / moveq only one: per bit tst, movne or moveq, str, nop, str, 4 nop, str, lsls, subs, bne = 13; per call
@ outside the bit loop push, 7 ldr, movs, cbz, 4 nop, pop = 15 (the conditional MODER str not counted); per byte
@ 8 x 13 + 15 = 119; 258 x 119 = 30702 cycles / 32000000 Hz = 0.959 ms masked per burst at least (brd_cc_burst's own
@ instructions not counted).
@
@ Results (bw_result, page Ld STATUS 125 low byte; high byte bw_page: bits 7:6 the pages found different by the
@ check, bit 6 page 62, bit 7 page 63 (0 when the checks stopped before or at the whole-flash compare); bits 5:0 the
@ 2 KB page of the difference that stopped it (11, 12, 18, 24, 27), else the page last worked on by bw_flash or the
@ page 63 load (1, 5 from bw_flash, 19..23, 25, 26, 28), else 0): 0 never run, 1 written and read back equal to the file, 2 not a
@ CC2540, 3 debug locked, 4 card error, 5 no answer (DD never ready), 6 refused (page Ld shown or Bluetooth off),
@ 7 flash size not 128 KB, 8 oscillator not stable, 9 file not 131072 bytes, 10 file 0x1FFF0..0x1FFFF not all 0xFF,
@ 11 a module byte in 0x1FFC0..0x1FFFF has a bit 0 where the file's byte has a 1, 12 a byte below page 62 differs
@ (outside pages 50..61), 13 the file equals the module in pages 62 and 63 (nothing written), 14 battery (before the compare, or after the new readings before the erase), 15 CLKCONSTA.CLKSPD above
@ 001, 16 descriptors read back wrong, 17 DMA channel 0 not done after the bursts, 18 CC2540 RAM differs from the file,
@ 26 FCTL BUSY before the erase (no erase sent), 27 0:BLE112.BIN missing (f_open FR_NO_FILE / FR_NO_PATH; other f_open
@ errors 4) or not 131072 bytes, or its 0x1FFC0..0x1FFFF differ from the file's, or it differs from the file in
@ 0x00000..0x18FFF (bw_page set) or a read of that compare failed.  14 also when an ADC end-of-conversion wait of the 20
@ new readings timed out (brd/adc.s brd_adc_eoc_late).  2..18, 26 and 27: the module's flash not touched.  19..25: an
@ erase command was sent (bw_page bits 5:0 the page of the failing step for 19..23): 19 erase not done (BUSY / ERASE
@ not clear within BW_POLLS polls, or no answer), 20 erase aborted (ABORT), 21 write not done, 22 write aborted, 23 DMA
@ channel 1 not done, 24 the read-back differs from the file, 25 the read-back did not finish (card error or no
@ answer).  28: page 62 written (ABORT 0, channel 1 done), then page 63's CC2540 RAM load (card error, no answer,
@ DMA channel 0, RAM differs), its RAM tail check (bw_tail_ram), the battery (bw_bat_fresh) or the FCTL steps of
@ bw_flash before its erase command failed; page 63 not erased.  4 also when 0:BLEW.RUN could not be created or was
@ not found after creation (nothing erased).
@ Whole-image write (bwf_run, key code 0xBC; bwf_core; design.md "BM-2w design" and "BM-2w revised" R1-R18): the
@ module's pages 0..62 written from 0:BLEF.BIN, page 63 (0x1F800..0x1FFFF: licence block, device address, lock bits)
@ never erased or written.  Marker 0:BLEF.RUN, repeated at power-on by bw_boot (which looks for 0:BLEF.RUN first; both
@ markers present: result 37, nothing run).  bw_run refuses while 0:BLEF.RUN exists and bwf_core while 0:BLEW.RUN exists
@ (37).  Order: key mode bd_link_stop (6), power-on mode 20 battery readings (14); bd_open (2, 3, 5); bw_chip_ok (8
@ oscillator, 7 not 128 KB); card session (bwf_session 5): 0:BLEF.BIN 131072 bytes (31; other f_open errors 4),
@ 0:BLE112.BIN 131072 bytes (27), the file's 0x1FFF0..0x1FFFF all 0xFF (10), the module's 0x1FFF0..0x1FFFF all 0xFF
@ (35: a page lock or the debug lock, SWRU191F l.1515-1517, 3174-3186), page 63 of the file equal to page 63 of
@ 0:BLE112.BIN and to the module's (29), the whole module against the file (equal: 34, marker deleted, nothing
@ erased; a difference: the write goes on); bw_page cleared; bw_dma_prep (15, 16, 5); battery (14); 0:BLEF.RUN created
@ and found (4); bw_page bit 6 set (bits 5:0 hold a page from here on).  Step 1: page 0 erased and written with the
@ halt image `80 FE FF FF` + 2044 x 0xFF (SJMP to itself at the reset vector, SWRU191F l.2137, :3820-3823) and read
@ back against it; step 2: pages 1..62 from the file, each loaded (bwf_session 3), erased and written (bwf_flash_pg),
@ read back (bwf_session 4), 20 battery readings and the rule before pages 8, 16, .. 56; step 3: battery, page 0 from
@ the file; end: the whole module against the file (bwf_session 6).  Per page: 17, 18, 4, 5 (load), 19..23, 26, 36,
@ 38 (bw_flash and its guards), 30 (read-back differs, bw_page = the page), 25 (read-back did not finish).  32 written
@ and read back equal (marker deleted, D1 from the read-back); after a failure with an erase sent the module stays
@ unpowered (both modes) and D1 is 19200 (bb_fail 9).  Guards: bwf_flash_pg refuses a page above BWF_LAST = 62 (36),
@ checked at assembly time; bw_flash reads FADDRL / FADDRH back before the erase and before the write command and
@ refuses (38) when they are not (0, page << 1), and in whole mode when FADDRH is 0x7E or 0x7F (page 63).
@ STATUS 125 in whole mode: low byte the result, high byte bit 6 = bits 5:0 hold a page (set at step 1), bits 5:0 the
@ page.
@ D1 results (bb_result, STATUS 126 low byte; high byte bb_ucr = the byte at 0x1FF07; STATUS 127 bb_baud = 0x1FF08 << 8
@ | 0x1FF09): 0 not run, 1 both records 0B D8: 115200, 2 not a CC2540, 3 debug locked, 4 both records 09 3B: 19200, 5
@ no answer, 6 other bytes or the records differ: 19200, 7 flash size not 128 KB, 8 oscillator not stable, 9 the write
@ command failed after its erase command and the records were not read from the module after that failure: 19200.
@ Context: main only.
@ =============================================================================

    .syntax unified
    .cpu cortex-m3
    .thumb
    .include "macros.inc"
    .include "hw.inc"
    .include "ram_v205.inc"
    .include "ff16x.inc"
    .include "config.inc"

.if BLE_BAUD_PROBE

@ debug command bytes (SWRU191F Table 3-1)
    .equ BW_C_INSTR1,   0x55                @ DEBUG_INSTR 0101 0x01: one instruction byte (l.2983)
    .equ BW_C_INSTR2,   0x56                @ DEBUG_INSTR 0101 0x10: two instruction bytes
    .equ BW_C_INSTR3,   0x57                @ DEBUG_INSTR 0101 0x11: three instruction bytes
    .equ BW_C_WRCFG,    0x1D                @ WR_CONFIG 0001 1xxx (l.2946)
    .equ BW_CFG,        0x22                @ SOFT_POWER_MODE 1 (bit 5), DMA_PAUSE 0 (bit 2), TIMER_SUSPEND 1 (bit 1)
    .equ BW_C_BURST,    0x81                @ BURST_WRITE 1000 0kkk, kkk = b10..b8 = 001 (l.3005, figure 3-5)
    .equ BW_BURST_LO,   0x00                @ b7..b0: count 0x100 = 256 data bytes
    .irp c, BW_C_INSTR1, BW_C_INSTR2, BW_C_INSTR3, BW_C_WRCFG, BW_C_BURST
    .if ((\c) & 0xF8) == 0x10
    .error "blewrite: a command byte is CHIP_ERASE"
    .endif
    .endr
    .if ((BW_C_WRCFG & 0xF8) != 0x18) || ((BW_C_BURST & 0xF8) != 0x80) || ((((BW_C_BURST & 7) << 8) | BW_BURST_LO) != 256)
    .error "blewrite: WR_CONFIG / BURST_WRITE bytes"
    .endif

@ CC2540 addresses (XDATA / SFR) and bits
    .equ CC_DBGDATA,    0x6260
    .equ CC_FCTL,       0x6270
    .equ CC_FADDRL,     0x6271
    .equ CC_FWDATA,     0x6273
    .equ CC_CHIPINFO0,  0x6276
    .equ CC_FMAP,       0x9F
    .equ CC_CLKCONSTA,  0x9E
    .equ CC_DMAIRQ,     0xD1
    .equ CC_DMA1CFGL,   0xD2
    .equ CC_DMA1CFGH,   0xD3
    .equ CC_DMA0CFGL,   0xD4
    .equ CC_DMA0CFGH,   0xD5
    .equ CC_DMAARM,     0xD6
    .equ CC_FCTL_BUSY,  0x80
    .equ CC_FCTL_ABORT, 0x20
    .equ CC_FCTL_WRITE, 0x02
    .equ CC_FCTL_ERASE, 0x01
    .equ CC_ST_OSC,     0x02                @ READ_STATUS bit 1 OSCILLATOR_STABLE
    .equ CC_SIZE_128K,  3                   @ CHIPINFO0 FLASHSIZE 011

@ the page and the CC2540 RAM used for it
    .equ BW_FLASH,      131072              @ module flash and file size (128 KB)
    .equ BW_BANK,       32768               @ one bank, read through FMAP at CODE 0x8000 (bank 0: common area 0x0000)
    .equ BW_BANKS,      4
    .equ BW_PAGE,       2048                @ one flash page
    .equ BW_P62,        0x1F000             @ page 62 (2048 x 62): GATT data and script (design.md "BM-1n design")
    .equ BW_P63,        0x1F800             @ page 63, the last page (2048 x 63)
    .equ BW_PG62,       (BW_P62 >> 11)      @ page numbers: bw_flash / bw_faddr argument, bw_page bits 5:0
    .equ BW_PG63,       (BW_P63 >> 11)
    .equ BW_F62,        0x40                @ bw_page bit 6: page 62 differs (bw_verify mode 0 r1 bit 0, shifted by 6)
    .equ BW_F63,        0x80                @ bw_page bit 7: page 63 differs (bw_verify mode 0 r1 bit 1, shifted by 6)
    .equ BW_STORE,      0x19000             @ pages 50..61: the stack's data store (design.md "BM-1t meter run 1"): a
    .equ BW_STORE_LEN,  0x6000              @ record moves between pages 54 and 56 at run time; not compared, never written
    .equ BW_FWORD,      (BW_P63 / 4)        @ word address 0x7E00 of page 63: FADDRH 0x7E (page in bits 7:1), FADDRL 0x00
    .equ BW_FWORD62,    (BW_P62 / 4)        @ word address 0x7C00 of page 62: FADDRH 0x7C = 62 << 1, FADDRL 0x00
    .equ BW_TAIL,       0x1FFC0             @ from here the file must equal the module (design.md "BM-1t revised")
    .equ BW_FFTAIL,     0x1FFF0             @ the lock bits (SWRU191F 3.4.1 l.3156-3165): all 0xFF in the file
    .equ BW_BAUDADR,    0x1FF07             @ U1UCR, BAUD_E, BAUD_M of the module's UART set-up, first record
    .equ BW_BAUDADR2,   0x1FF31             @ the second record (design.md "BM-1t design" A)
    .equ BB_MARK,       0x3CC3A55A          @ BM-2z: bytes 5A A5 C3 3C at 0x1F020, the first one in bits 7:0
    .equ BW_TAILN,      (BW_FLASH - BW_TAIL)        @ 64 bytes compared with 0:BLE112.BIN
    .equ BW_FFOFS,      (BW_FFTAIL - BW_TAIL)       @ 48: the lock-bit bytes within them
    .equ BW_CHUNK,     256                 @ bytes per f_read and per BURST_WRITE
    .equ BW_HALF,       (BW_CHUNK / 2)      @ bw_ref_same: bytes of each file per step, one half of bw_buf each
    .equ BW_RAM_BUF,    0x0000              @ CC2540 XDATA: the page image, 0x0000..0x07FF
    .equ BW_RAM_DESC,   0x0800              @ CC2540 XDATA: descriptor of channel 0 (8 bytes), then channel 1 (DMA1CFG)
    .equ BW_RAM_DATA,   0x1F00              @ CC2540 XDATA: the DATA space (SWRU191F l.1486-1487), not touched
    .equ BW_RAM_TAIL,   (BW_RAM_BUF + (BW_TAIL - BW_P63))  @ 0x07C0: page 63's 0x1FFC0..0x1FFFF in the page image
    .if BW_RAM_TAIL != 0x07C0
    .error "blewrite: page 63 tail in the CC2540 RAM"
    .endif
    .if ((BW_RAM_BUF + BW_PAGE) > BW_RAM_DESC) || ((BW_RAM_DESC + 16) > BW_RAM_DATA)
    .error "blewrite: CC2540 RAM areas overlap"
    .endif
    .if (BW_FWORD != 0x7E00) || ((BW_P63 + BW_PAGE) != BW_FLASH) || ((BW_PAGE % BW_CHUNK) != 0)
    .error "blewrite: page 63 address"
    .endif
    .if (BW_FWORD62 != 0x7C00) || ((BW_P62 + BW_PAGE) != BW_P63) || ((BW_STORE + BW_STORE_LEN) != BW_P62)
    .error "blewrite: page 62 address"
    .endif
    .if ((BW_FWORD62 >> 8) != (BW_PG62 << 1)) || ((BW_FWORD >> 8) != (BW_PG63 << 1)) || ((BW_FWORD62 & 0xFF) != 0) || ((BW_FWORD & 0xFF) != 0)
    .error "blewrite: FADDRH is not page << 1 or FADDRL is not 0"
    .endif
    .equ BW_POLLS,      100                 @ FCTL polls after the first wait, each after bw_delay_ms(1): with the
                                            @ first wait at least 125 ms for a page erase of 20 ms (SWRU191F
                                            @ l.4100-4101, 4125)
    .equ BW_ERASE_MS,   25                  @ first erase poll after bw_delay_ms(25) (design.md "BM-1t code revised" M1)
    .equ BW_WRITE_MS,   15                  @ first write poll after bw_delay_ms(15) (a page write: 512 words x 20 us
                                            @ = 10.24 ms, SWRU191F l.3945-3972)
    .equ BW_READY_TRIES, 3072               @ ready budget of the FCTL commands: at least 55.2 ms on MSI (header)
    .equ BW_FCTL_R1,    ((BW_READY_TRIES << 8) | 1)  @ brd_cc_cmd r1: that budget, one output byte
    .equ BW_BAT_MIN,    480                 @ 4.80 V (pwr_bat_cv, 0.01 V): the rule of bft_install (ble/bft.s:101, 878)
    .equ BW_BAT_READS,  20                  @ battery readings before the erase: PWR_HIST_LEN of pwr/battery.s

@ results (the values 2, 3, 4, 5, 6, 7 are those of ble/bledump.s BD_R_*; bd_open returns 2, 3 or 5)
    .equ BW_R_DONE,     1
    .equ BW_R_NOTCC,    2
    .equ BW_R_LOCKED,   3
    .equ BW_R_CARD,     4
    .equ BW_R_NOANSWER, 5
    .equ BW_R_REFUSED,  6
    .equ BW_R_SIZE,     7
    .equ BW_R_OSC,      8
    .equ BW_R_FSIZE,    9
    .equ BW_R_FFTAIL,   10
    .equ BW_R_TAIL,     11
    .equ BW_R_OUTSIDE,  12
    .equ BW_R_EQUAL,    13
    .equ BW_R_BATTERY,  14
    .equ BW_R_CLOCK,    15
    .equ BW_R_DESC,     16
    .equ BW_R_DMA0,     17
    .equ BW_R_RAM,      18
    .equ BW_R_ERASE,    19                  @ 19..25: the erase command was sent
    .equ BW_R_EABORT,   20
    .equ BW_R_WRITE,    21
    .equ BW_R_WABORT,   22
    .equ BW_R_DMA1,     23
    .equ BW_R_VERIFY,   24
    .equ BW_R_UNVERIFIED, 25
    .equ BW_R_BUSY,     26                  @ FCTL BUSY before the erase: no erase sent
    .equ BW_R_REF,      27                  @ 0:BLE112.BIN missing, not 131072 bytes, its tail not the file's, or
                                            @ not equal to the file over 0x00000..0x18FFF
    .equ BW_R_SECOND,   28                  @ page 62 written, then page 63 failed before its erase command (its
                                            @ CC2540 RAM load or the FCTL check of bw_flash): page 63 not erased
    .equ BW_R_P63,      29                  @ whole mode: page 63 of the file not that of 0:BLE112.BIN or of the module
    .equ BW_R_PAGE,     30                  @ whole mode: a page read back differs (bw_page bits 5:0 the page)
    .equ BW_R_FNOFILE,  31                  @ whole mode: 0:BLEF.BIN missing or not 131072 bytes
    .equ BW_R_WDONE,    32                  @ whole mode: pages 0..62 written, the module read back equal to the file
    .equ BW_R_WEQUAL,   34                  @ whole mode: the module already equal to the file, nothing erased
    .equ BW_R_MLOCK,    35                  @ whole mode: a module byte of 0x1FFF0..0x1FFFF is not 0xFF, nothing erased
    .equ BW_R_GUARD,    36                  @ whole mode: page above BWF_LAST refused, no command sent for it
    .equ BW_R_BOTH,     37                  @ both markers 0:BLEW.RUN and 0:BLEF.RUN, or the other mode's marker
    .equ BW_R_FADDR,    38                  @ FADDRL / FADDRH read back wrong: the erase or write command not sent
    .equ BWF_LAST,      62                  @ whole mode: the last page written; page 63 never
    .if BWF_LAST > 62
    .error "blewrite: whole mode must not reach page 63"
    .endif
    .equ BB_R_FAST,     1
    .equ BB_R_SLOW,     4
    .equ BB_R_OTHER,    6
    .equ BB_R_SIZE,     7
    .equ BB_R_OSC,      8
    .equ BB_R_WFAIL,    9
    .equ BB_R_OURS19,   10                  @ BM-1e C1: our firmware, the last good settings record says 19200
    .equ BB_R_OURS115,  11                  @ BM-1e C1: our firmware, the last good settings record says 115200
    .equ BB_R_OURSNONE, 12                  @ BM-1e C1: our firmware (mark at 0x1F020), no good record: its default 19200
    .equ BB_P62,        0xF000              @ CODE address of flash 0x1F000 (page 62) with FMAP 3
    .equ BB_REC,        36                  @ settings record size (ble-module src/flash.c RECORD)
    .equ BB_SLOTS,      56                  @ records in a 2 KB page (0x800 / 36)

    .section .bss_port.blewrite, "aw", %nobits
    .balign 4
@ BM-1t RAM (owner BLE; .bss_port, link/121gw.ld: above 0x20008100, clear of the v2.05 RAM 0x20000000..0x200080FB that
@ holds the calibration, serial and option data)
bw_buf:         .space BW_CHUNK             @ file bytes: one f_read, one BURST_WRITE
bw_br:          .space 4                    @ f_read: bytes read
bw_c_ram:       .space 4                    @ MOV A,#data built per byte: 3, BW_C_INSTR2, 0x74, data
bw_c_fmap:      .space 8                    @ MOV FMAP,#bank built per bank: 4, BW_C_INSTR3, 0x75, 0x9F, bank
bw_c_dptr:      .space 8                    @ MOV DPTR,#data16 built per use: 4, BW_C_INSTR3, 0x90, high, low (bw_dptr)
bw_raw:         .space 8                    @ the module's bytes 0x1FF07..0x1FF09 ([0..2]) and 0x1FF31..0x1FF33
                                            @ ([3..5]) of the probe or of the last whole-flash read; [6] = 1 when
                                            @ all six were read by the whole-flash read
bw_ref:         .space BW_TAILN             @ 0x1FFC0..0x1FFFF of 0:BLE112.BIN
    .global bw_result, bb_result, bb_baud, ble_baud_fast
bw_result:      .space 1                    @ last write result (BW_R_*), STATUS 125 low byte
bw_page:        .space 1                    @ STATUS 125 high byte: bits 7:6 the pages to write (BW_F62, BW_F63),
                                            @ bits 5:0 the 2 KB page of the stop or of the last page worked on
bb_result:      .space 1                    @ baud probe result (BB_R_* / BW_R_ 2, 3, 5), STATUS 126 low byte
bb_ucr:         .space 1                    @ the module's byte at 0x1FF07 (U1UCR), STATUS 126 high byte
bb_baud:        .space 2                    @ the module's bytes 0x1FF08 << 8 | 0x1FF09 (BAUD_E, BAUD_M), STATUS 127
ble_baud_fast:  .space 1                    @ 1: USART2 at 115200, 0: 19200 (read by ble/usart.s usart2_init_pf15_high)
    .global ble_module_ours, ble_tx_pause
ble_module_ours: .space 1                   @ BM-2z: 1 = the module runs our firmware (bb_probe found the mark of its
                                            @ settings record at 0x1F020): bytes to it back to back (ble/usart.s
                                            @ ble_tx_pump); 0 = the E1g gap after each byte (original firmware, unknown)
    .balign 4
bb_rec:         .space BB_REC               @ BM-1e R1: one settings record of our module firmware, read by bb_ours_speed
ble_tx_pause:   .space 1                    @ BM-2z: 1 = the gap again until SYSCLK is MSI once more (set by
                                            @ ble_tx_drain_lock, cleared in sys/clock.s and brd/stop.s at SW = MSI)
bw_src:         .space 1                    @ page source of bw_burst / bw_ram_check / bwf_session 4: 0 the file, 1 the
                                            @ page-0 halt image (bw_fill_halt)
bwf_active:     .space 1                    @ 1 while bwf_core runs: bw_faddr_chk refuses page 63

    .section .rodata.blewrite, "a", %progbits
@ command tables: count of input bytes, then the bytes (the command byte first)
    .macro BW_EMIT name, n, c, b1, b2, b3
\name:  .byte \n, \c
    .if (\n) >= 2
    .byte \b1
    .endif
    .if (\n) >= 3
    .byte \b2
    .endif
    .if (\n) >= 4
    .byte \b3
    .endif
    .endm
    @ read-only command: the full guard of ble/bledump.s and no MOVX @DPTR,A (0xF0) / MOVX @Ri,A (0xF2, 0xF3)
    .macro BB_CMD name, n, c, b1=0, b2=0, b3=0
    .if (((\c) & 0xF0) == 0x10) || (((\c) & 0xF0) == 0x80)
    .error "blewrite: a read command byte is CHIP_ERASE, WR_CONFIG or BURST_WRITE"
    .endif
    .if ((\c) != BW_C_INSTR1) && ((\c) != BW_C_INSTR2) && ((\c) != BW_C_INSTR3)
    .error "blewrite: a read command is not DEBUG_INSTR"
    .endif
    .if (\n) != (((\c) & 3) + 1)
    .error "blewrite: DEBUG_INSTR count and instruction bytes differ"
    .endif
    .if ((\b1) == 0xF0) || ((\b1) == 0xF2) || ((\b1) == 0xF3)
    .error "blewrite: a read command writes XDATA"
    .endif
    BW_EMIT \name, \n, \c, \b1, \b2, \b3
    .endm
    @ write-step command: DEBUG_INSTR, WR_CONFIG 0x1D 0x22 or BURST_WRITE 0x81 0x00, nothing else
    .macro BW_CMD name, n, c, b1=0, b2=0, b3=0
    .if (\c) == BW_C_WRCFG
    .if ((\n) != 2) || ((\b1) != BW_CFG)
    .error "blewrite: WR_CONFIG only as 0x1D 0x22"
    .endif
    .elseif (\c) == BW_C_BURST
    .if ((\n) != 2) || ((\b1) != BW_BURST_LO)
    .error "blewrite: BURST_WRITE only as 0x81 0x00"
    .endif
    .elseif ((\c) == BW_C_INSTR1) || ((\c) == BW_C_INSTR2) || ((\c) == BW_C_INSTR3)
    .if (\n) != (((\c) & 3) + 1)
    .error "blewrite: DEBUG_INSTR count and instruction bytes differ"
    .endif
    .else
    .error "blewrite: a command byte outside DEBUG_INSTR, WR_CONFIG 0x1D, BURST_WRITE 0x81"
    .endif
    BW_EMIT \name, \n, \c, \b1, \b2, \b3
    .endm

    BB_CMD bb_c_movx, 2, BW_C_INSTR1, 0xE0                  @ MOVX A,@DPTR
    BB_CMD bb_c_inc, 2, BW_C_INSTR1, 0xA3                   @ INC DPTR
    BB_CMD bb_c_clra, 2, BW_C_INSTR1, 0xE4                  @ CLR A
    BB_CMD bb_c_movc, 2, BW_C_INSTR1, 0x93                  @ MOVC A,@A+DPTR
    BB_CMD bb_c_dptr_inf, 4, BW_C_INSTR3, 0x90, (CC_CHIPINFO0>>8), (CC_CHIPINFO0&0xFF)  @ MOV DPTR,#CHIPINFO0
    BB_CMD bb_c_dptr_zero, 4, BW_C_INSTR3, 0x90, 0x00, 0x00 @ MOV DPTR,#0x0000 (CODE: bank 0, common area)
    BB_CMD bb_c_dptr_bank, 4, BW_C_INSTR3, 0x90, 0x80, 0x00 @ MOV DPTR,#0x8000 (CODE: the bank FMAP selects)
    BB_CMD bb_c_fmap3, 4, BW_C_INSTR3, 0x75, CC_FMAP, 3     @ MOV FMAP,#3 (0x18000..0x1FFFF at CODE 0x8000)
    BB_CMD bb_c_dptr_baud, 4, BW_C_INSTR3, 0x90, ((BW_BAUDADR-0x10000)>>8), ((BW_BAUDADR-0x10000)&0xFF)  @ MOV DPTR,#0xFF07
    BB_CMD bb_c_dptr_baud2, 4, BW_C_INSTR3, 0x90, ((BW_BAUDADR2-0x10000)>>8), ((BW_BAUDADR2-0x10000)&0xFF)  @ MOV DPTR,#0xFF31
    BB_CMD bb_c_dptr_mark, 4, BW_C_INSTR3, 0x90, 0xF0, 0x20 @ MOV DPTR,#0xF020 (0x1F020 with FMAP 3, BM-2z)
    BB_CMD bb_c_dptr_desc, 4, BW_C_INSTR3, 0x90, (BW_RAM_DESC>>8), (BW_RAM_DESC&0xFF)  @ MOV DPTR,#descriptors
    BB_CMD bb_c_dptr_buf, 4, BW_C_INSTR3, 0x90, (BW_RAM_BUF>>8), (BW_RAM_BUF&0xFF)     @ MOV DPTR,#page image
    BB_CMD bb_c_dptr_fctl, 4, BW_C_INSTR3, 0x90, (CC_FCTL>>8), (CC_FCTL&0xFF)          @ MOV DPTR,#FCTL
    BB_CMD bb_c_dptr_rtail, 4, BW_C_INSTR3, 0x90, (BW_RAM_TAIL>>8), (BW_RAM_TAIL&0xFF) @ MOV DPTR,#0x07C0
    BB_CMD bb_c_rd_clk, 3, BW_C_INSTR2, 0xE5, CC_CLKCONSTA  @ MOV A,CLKCONSTA
    BB_CMD bb_c_rd_irq, 3, BW_C_INSTR2, 0xE5, CC_DMAIRQ     @ MOV A,DMAIRQ
    BW_CMD bw_c_wrcfg, 2, BW_C_WRCFG, BW_CFG                @ WR_CONFIG 0x22
    BW_CMD bw_c_burst, 2, BW_C_BURST, BW_BURST_LO           @ BURST_WRITE, 256 data bytes follow (brd_cc_burst)
    BW_CMD bw_c_movxw, 2, BW_C_INSTR1, 0xF0                 @ MOVX @DPTR,A
    BW_CMD bw_c_d0h, 4, BW_C_INSTR3, 0x75, CC_DMA0CFGH, (BW_RAM_DESC>>8)            @ DMA0CFGH
    BW_CMD bw_c_d0l, 4, BW_C_INSTR3, 0x75, CC_DMA0CFGL, (BW_RAM_DESC&0xFF)          @ DMA0CFGL
    BW_CMD bw_c_d1h, 4, BW_C_INSTR3, 0x75, CC_DMA1CFGH, ((BW_RAM_DESC+8)>>8)        @ DMA1CFGH
    BW_CMD bw_c_d1l, 4, BW_C_INSTR3, 0x75, CC_DMA1CFGL, ((BW_RAM_DESC+8)&0xFF)      @ DMA1CFGL
    BW_CMD bw_c_irq0, 4, BW_C_INSTR3, 0x75, CC_DMAIRQ, 0x00 @ DMAIRQ = 0: flags cleared (R/W0)
    BW_CMD bw_c_arm0, 4, BW_C_INSTR3, 0x75, CC_DMAARM, 0x01 @ DMAARM = 1: channel 0 armed
    BW_CMD bw_c_arm1, 4, BW_C_INSTR3, 0x75, CC_DMAARM, 0x02 @ DMAARM = 2: channel 1 armed
    BW_CMD bw_c_dptr_faddr, 4, BW_C_INSTR3, 0x90, (CC_FADDRL>>8), (CC_FADDRL&0xFF)  @ MOV DPTR,#FADDRL
    BW_CMD bw_c_a_faddrl, 3, BW_C_INSTR2, 0x74, (BW_FWORD&0xFF)                     @ MOV A,#0x00 (FADDRL of both pages)
    BW_CMD bw_c_orl_erase, 3, BW_C_INSTR2, 0x44, CC_FCTL_ERASE                      @ ORL A,#ERASE
    BW_CMD bw_c_orl_write, 3, BW_C_INSTR2, 0x44, CC_FCTL_WRITE                      @ ORL A,#WRITE
bw_name:        .asciz "0:BLEW.BIN"
bw_ref_name:    .asciz "0:BLE112.BIN"           @ the 0xB3 read-out of this module (ble/bledump.s bd_name)
bw_mark_name:   .asciz "0:BLEW.RUN"             @ marker: a write started (bw_mark 1), not yet read back equal (bw_mark 2)
bwf_name:       .asciz "0:BLEF.BIN"             @ whole mode: the image of pages 0..63 (page 63 must equal the module's)
bwf_mark_name:  .asciz "0:BLEF.RUN"             @ whole mode marker
@ DMA descriptors (SWRU191F Table 8-2 l.5418-5490, big endian l.5359-5360): bytes 0..1 SRCADDR, 2..3 DESTADDR,
@ 4 VLEN 7:5 | LEN 12:8, 5 LEN 7:0, 6 WORDSIZE 7 | TMODE 6:5 | TRIG 4:0, 7 SRCINC 7:6 | DESTINC 5:4 | IRQMASK 3 | M8 2 |
@ PRIORITY 1:0
bw_desc:
    @ channel 0: DBGDATA -> page image, VLEN 000, LEN 2048, byte, single, TRIG 31 DBG_BW; SRCINC 00, DESTINC 01,
    @ IRQMASK 0, M8 0, PRIORITY 10 (high)
    .byte (CC_DBGDATA >> 8), (CC_DBGDATA & 0xFF), (BW_RAM_BUF >> 8), (BW_RAM_BUF & 0xFF)
    .byte (BW_PAGE >> 8), (BW_PAGE & 0xFF), (0 << 7) | (0 << 5) | 31, (0 << 6) | (1 << 4) | (0 << 3) | (0 << 2) | 2
    @ channel 1: page image -> FWDATA, VLEN 000, LEN 2048, byte, single, TRIG 18 FLASH; SRCINC 01, DESTINC 00,
    @ IRQMASK 0, M8 0, PRIORITY 10 (high)
    .byte (BW_RAM_BUF >> 8), (BW_RAM_BUF & 0xFF), (CC_FWDATA >> 8), (CC_FWDATA & 0xFF)
    .byte (BW_PAGE >> 8), (BW_PAGE & 0xFF), (0 << 7) | (0 << 5) | 18, (1 << 6) | (0 << 4) | (0 << 3) | (0 << 2) | 2
bw_desc_end:
    .if (bw_desc_end - bw_desc) != 16
    .error "blewrite: two descriptors of 8 bytes"
    .endif

    .section .text.blewrite, "ax", %progbits

@ one command with one output byte; on no answer to \fail (r1 = 1); else r0 = the output byte
    .macro BW_DO cmd, fail
    ldr r0, =\cmd
    movs r1, #1
    bl brd_cc_cmd
    cmp r1, #0
    bne \fail
    .endm

@ BW_DO with the FCTL ready budget BW_READY_TRIES (the commands that start an erase or a write)
    .macro BW_DOL cmd, fail
    ldr r0, =\cmd
    ldr r1, =BW_FCTL_R1
    bl brd_cc_cmd
    cmp r1, #0
    bne \fail
    .endm

@ -----------------------------------------------------------------------------
@ bw_delay_ms - busy wait of at least r0 milliseconds on MSI 4.194304 MHz (as ble/bledump.s bd_delay_ms)
@ In       : r0 = milliseconds
@ Out      : -
@ Clobbers : r0-r2, flags
@ Stack    : 0
@ RAM      : -
@ Context  : main only, MSI only
@ Note     : fn_0800ECF6 runs at least 6 cycles per iteration; at the fastest MSI 4445962 Hz (4194304 Hz + 6 %,
@            sys/msical.s:59-60) 840 iterations = 5040 cycles last at least 1.134 ms, so bw_delay_ms(25) waits at least
@            28.3 ms and bw_delay_ms(15) at least 17.0 ms.
@ -----------------------------------------------------------------------------
LFUNC bw_delay_ms
    mov r1, #840
    mul r0, r0, r1
    b fn_0800ECF6
ENDFUNC bw_delay_ms

@ -----------------------------------------------------------------------------
@ bw_code_byte - one CODE byte at DPTR: CLR A, MOVC A,@A+DPTR, INC DPTR
@ In       : - (DPTR and FMAP set by the caller)
@ Out      : r0 = the byte, r1 = 0 done, 1 a command got no answer
@ Clobbers : r0-r3, r12, flags
@ Stack    : 16 bytes (r4-r6, lr), and what brd_cc_cmd uses
@ RAM      : -
@ Context  : main only
@ -----------------------------------------------------------------------------
LFUNC bw_code_byte
    push {r4, r5, r6, lr}
    ldr r0, =bb_c_clra
    movs r1, #1
    bl brd_cc_cmd
    mov r4, r1
    ldr r0, =bb_c_movc
    movs r1, #1
    bl brd_cc_cmd
    orr r4, r4, r1
    mov r5, r0                              @ the byte
    ldr r0, =bb_c_inc
    movs r1, #1
    bl brd_cc_cmd
    orr r1, r4, r1
    mov r0, r5
    pop {r4, r5, r6, pc}
ENDFUNC bw_code_byte
    .ltorg

@ -----------------------------------------------------------------------------
@ bb_decide - the D1 state from the module's two UART set-up records
@ In       : r0 = address of 6 bytes: 0x1FF07 (U1UCR), 0x1FF08 (BAUD_E), 0x1FF09 (BAUD_M), 0x1FF31, 0x1FF32, 0x1FF33
@ Out      : -
@ Clobbers : r0-r3, flags
@ Stack    : 8 bytes (r4, lr)
@ RAM      : writes bb_ucr (0x1FF07), bb_baud (0x1FF08 << 8 | 0x1FF09), bb_result, ble_baud_fast
@ Context  : main only
@ Note     : both records 0B D8 (BAUD_E 11, BAUD_M 216: 115200, SWRU191F Table 17-1) -> 115200, result 1; both 09 3B
@            -> 19200, result 4; any other pair or two different pairs -> 19200, result 6 (design.md "BM-1t code
@            revised" m1).
@ -----------------------------------------------------------------------------
LFUNC bb_decide
    push {r4, lr}
    ldrb r1, [r0]
    ldr r3, =bb_ucr
    strb r1, [r3]
    ldrb r1, [r0, #1]
    ldrb r2, [r0, #2]
    orr r1, r2, r1, lsl #8                  @ r1 = first record BAUD_E << 8 | BAUD_M
    ldr r3, =bb_baud
    strh r1, [r3]
    ldrb r2, [r0, #4]
    ldrb r3, [r0, #5]
    orr r2, r3, r2, lsl #8                  @ r2 = second record BAUD_E << 8 | BAUD_M
    movs r4, #0                             @ r4 = ble_baud_fast
    movs r0, #BB_R_OTHER                    @ r0 = result
    cmp r1, r2
    bne 3f                                  @ the records differ
    ldr r3, =0x0BD8
    cmp r1, r3
    bne 1f
    movs r4, #1
    movs r0, #BB_R_FAST
    b 3f
1:  ldr r3, =0x093B
    cmp r1, r3
    bne 3f
    movs r0, #BB_R_SLOW
3:  ldr r3, =ble_baud_fast
    strb r4, [r3]
    ldr r3, =bb_result
    strb r0, [r3]
    pop {r4, pc}
ENDFUNC bb_decide
    .ltorg

@ -----------------------------------------------------------------------------
@ bb_fail - the D1 state after a failure: 19200, raw bytes 0
@ In       : r0 = result (BB_R_* or BW_R_ 2, 3, 5)
@ Out      : -
@ Clobbers : r0, r1
@ Stack    : 0
@ RAM      : writes bb_result, bb_ucr, bb_baud, ble_baud_fast
@ Context  : main only
@ -----------------------------------------------------------------------------
LFUNC bb_fail
    ldr r1, =bb_result
    strb r0, [r1]
    movs r0, #0
    ldr r1, =bb_ucr
    strb r0, [r1]
    ldr r1, =bb_baud
    strh r0, [r1]
    ldr r1, =ble_baud_fast
    strb r0, [r1]
    bx lr
ENDFUNC bb_fail
    .ltorg

@ -----------------------------------------------------------------------------
@ bb_rec_good - the record in bb_rec checked as ble-module src/flash.c record_good / set_valid do
@ In       : - (bb_rec holds 36 bytes)
@ Out      : r0 = 0 not good, 1 good with baud 19200 (byte 5 = 0), 2 good with baud 115200 (byte 5 = 1)
@ Clobbers : r0-r3, r12, flags
@ Stack    : 0
@ RAM      : reads bb_rec
@ Context  : main only
@ Note     : byte 0 = 24 (sizeof struct settings), byte 1 = 1 (FORMAT), bytes 32..35 = 5A A5 C3 3C, bytes 28..29 =
@            CRC-16 (poly 0x1021, init 0xFFFF, no reflection) of bytes 0..27, low byte first; power (byte 4) 0..15 or
@            0xFF, baud (byte 5) 0 or 1, name length (byte 6) 1..18 (flash.c:212-227, tools/mkimage.py crc16).
@ -----------------------------------------------------------------------------
LFUNC bb_rec_good
    ldr r3, =bb_rec
    ldrb r0, [r3]
    cmp r0, #24
    bne .Lbrg_bad
    ldrb r0, [r3, #1]
    cmp r0, #1
    bne .Lbrg_bad
    ldr r0, [r3, #32]
    ldr r1, =BB_MARK
    cmp r0, r1
    bne .Lbrg_bad
    ldrb r0, [r3, #4]
    cmp r0, #15
    bls 1f
    cmp r0, #0xFF
    bne .Lbrg_bad
1:  ldrb r0, [r3, #5]
    cmp r0, #1
    bhi .Lbrg_bad
    ldrb r0, [r3, #6]
    subs r0, r0, #1
    cmp r0, #17
    bhi .Lbrg_bad                           @ name length outside 1..18
    ldr r12, =0x1021
    ldr r0, =0xFFFF                         @ r0 = crc
    movs r1, #0                             @ r1 = byte index
2:  ldrb r2, [r3, r1]
    eor r0, r0, r2, lsl #8
    movs r2, #8
3:  lsls r0, r0, #1
    tst r0, #0x10000
    it ne
    eorne r0, r0, r12                       @ bit 15 was set: shift and xor the polynomial
    uxth r0, r0
    subs r2, r2, #1
    bne 3b
    adds r1, r1, #1
    cmp r1, #28
    bne 2b
    ldrb r1, [r3, #28]
    ldrb r2, [r3, #29]
    orr r1, r1, r2, lsl #8
    cmp r0, r1
    bne .Lbrg_bad
    ldrb r0, [r3, #5]
    adds r0, r0, #1
    bx lr
.Lbrg_bad:
    movs r0, #0
    bx lr
ENDFUNC bb_rec_good
    .ltorg

@ -----------------------------------------------------------------------------
@ bb_ours_speed - BM-1e R1 / C2: is the module ours, and which speed its settings give
@ In       : - (debug mode open: bd_open done, CPU halted)
@ Out      : r0 = 0 not ours, 1 ours at 19200, 2 ours at 115200, 3 ours with no good record (its default 19200);
@            r1 = 0 read, 1 a debug command got no answer (r0 = 0 then)
@ Clobbers : r0-r3, r12, flags
@ Stack    : 24 bytes (r3-r7, lr), and what bw_dptr / bw_code_byte use
@ RAM      : writes bb_rec
@ Context  : main only
@ Note     : MOV FMAP,#3, then the 56 slots from the last one (0x1F000 + 36 * 55) down to the first: a slot whose
@            byte 0 is 0xFF is skipped, any other slot is read whole and checked (bb_rec_good); the first good one
@            found is the last good one in slot order, the record set_load takes (flash.c:241-248: it keeps the last
@            good one of all 56).  None good: the mark at 0x1F020 decides between 3 and 0.  Read-only commands only
@            (MOV FMAP, MOV DPTR, CLR A, MOVC A,@A+DPTR, INC DPTR).
@ -----------------------------------------------------------------------------
LFUNC bb_ours_speed
    push {r3, r4, r5, r6, r7, lr}
    BW_DO bb_c_fmap3, .Lbos_fail
    movs r4, #(BB_SLOTS - 1)                @ r4 = slot
.Lbos_slot:
    movs r1, #BB_REC
    ldr r0, =BB_P62
    mla r5, r4, r1, r0                      @ r5 = CODE address of the slot
    mov r0, r5
    bl bw_dptr
    cmp r1, #0
    bne .Lbos_fail
    bl bw_code_byte
    cmp r1, #0
    bne .Lbos_fail
    cmp r0, #0xFF
    beq .Lbos_next                          @ byte 0 never written: no record here
    mov r0, r5
    bl bw_dptr
    cmp r1, #0
    bne .Lbos_fail
    movs r6, #0                             @ r6 = index in bb_rec
    ldr r7, =bb_rec
1:  bl bw_code_byte
    cmp r1, #0
    bne .Lbos_fail
    strb r0, [r7, r6]
    adds r6, r6, #1
    cmp r6, #BB_REC
    bne 1b
    bl bb_rec_good
    cmp r0, #0
    bne .Lbos_done                          @ 1 or 2: the speed of the last good record
.Lbos_next:
    subs r4, r4, #1
    bpl .Lbos_slot
    BW_DO bb_c_dptr_mark, .Lbos_fail        @ no good record: the mark of the first record (BM-2z)
    movs r5, #0                             @ r5 = shift 0, 8, 16, 24
    movs r6, #0                             @ r6 = the four bytes, the first in bits 7:0
2:  bl bw_code_byte
    cmp r1, #0
    bne .Lbos_fail
    lsls r0, r0, r5
    orrs r6, r6, r0
    adds r5, r5, #8
    cmp r5, #32
    bne 2b
    ldr r0, =BB_MARK
    cmp r6, r0
    ite eq
    moveq r0, #3                            @ ours, no good record
    movne r0, #0                            @ another firmware
.Lbos_done:
    movs r1, #0
    pop {r3, r4, r5, r6, r7, pc}
.Lbos_fail:
    movs r0, #0
    movs r1, #1
    pop {r3, r4, r5, r6, r7, pc}
ENDFUNC bb_ours_speed
    .ltorg

@ -----------------------------------------------------------------------------
@ bb_apply - BM-1e C2' / F1: the speed and ble_module_ours from the result of bb_ours_speed
@ In       : r0, r1 = the result of bb_ours_speed; r2 = 1 when bw_raw [0..5] hold the module's page-63 records
@ Out      : -
@ Clobbers : r0-r3, r12, flags
@ Stack    : 8 bytes (r4, lr), and what bb_decide / bb_fail use
@ RAM      : writes ble_module_ours, ble_baud_fast, bb_result (and bb_ucr, bb_baud through bb_decide / bb_fail)
@ Context  : main only
@ Note     : ours (r0 1..3): ble_module_ours = 1, 115200 only for 2, bb_result 10 / 11 / 12.  Read and not ours (r0 0,
@            r1 0): ble_module_ours = 0 and the page-63 rule (bb_decide on bw_raw), or 19200 with BB_R_WFAIL when
@            bw_raw was not read.  Not read (r1 1): a module known as ours keeps ble_module_ours and its speed; else the
@            page-63 rule as for a module that is not ours.  Only a successful read writes ble_module_ours.
@ -----------------------------------------------------------------------------
LFUNC bb_apply
    push {r4, lr}
    mov r4, r2                              @ r4 = bw_raw valid
    cbnz r1, .Lba_fail
    cbz r0, .Lba_not
    ldr r3, =ble_module_ours
    movs r1, #1
    strb r1, [r3]
    cmp r0, #2
    ite eq
    moveq r1, #1
    movne r1, #0
    ldr r3, =ble_baud_fast
    strb r1, [r3]
    adds r0, r0, #(BB_R_OURS19 - 1)         @ 1, 2, 3 -> 10, 11, 12
    ldr r3, =bb_result
    strb r0, [r3]
    pop {r4, pc}
.Lba_not:
    ldr r3, =ble_module_ours
    movs r1, #0
    strb r1, [r3]                           @ read and not ours
    b .Lba_raw
.Lba_fail:
    ldr r3, =ble_module_ours
    ldrb r1, [r3]
    cbnz r1, .Lba_ret                       @ known as ours: its speed kept
.Lba_raw:
    cbz r4, .Lba_wfail
    ldr r0, =bw_raw
    bl bb_decide                            @ the page-63 rule (original firmware)
    pop {r4, pc}
.Lba_wfail:
    movs r0, #BB_R_WFAIL
    bl bb_fail                              @ page-63 records not read: 19200
.Lba_ret:
    pop {r4, pc}
ENDFUNC bb_apply
    .ltorg

@ -----------------------------------------------------------------------------
@ bb_switch_on - BM-1e R2: before Bluetooth is switched on, the speed read again from a module known as ours
@ In       : -
@ Out      : -
@ Clobbers : r0-r3, r12, flags
@ Stack    : 8 bytes (r4, lr), and what bb_probe uses
@ RAM      : as bb_probe
@ Context  : main only (fn_0800C51A with ble_enable set, before usart2_init_pf15_high)
@ Note     : runs bb_probe only when ble_module_ours is 1, the module is off (ble_usart_on 0: no link to break) and
@            SYSCLK is MSI (RCC_CFGR SWS 00, RM0038 6.3.3; bd_open's delays count MSI cycles); otherwise nothing, the
@            last speed stays.  So a speed written into the module's settings is followed at the next switch-on
@            (power-up, wake, long PEAK, the link watch's switch-on).  bb_probe leaves the supply off and PD3..PD5
@            analog, the state usart2_init_pf15_high starts from.
@ -----------------------------------------------------------------------------
FUNC bb_switch_on
    push {r4, lr}
    ldr r0, =ble_module_ours
    ldrb r0, [r0]
    cbz r0, 1f                              @ not ours: the page-63 speed of the reset probe stands
    ldr r0, =ble_usart_on
    ldrb r0, [r0]
    cbnz r0, 1f                             @ the module is on: nothing to read while it runs
    ldr r1, =RCC_CFGR
    ldr r0, [r1]
    tst r0, #RCC_CFGR_SWS_MASK
    bne 1f                                  @ not MSI: skipped, the last speed kept
    bl bb_probe
1:  pop {r4, pc}
ENDFUNC bb_switch_on
    .ltorg

@ -----------------------------------------------------------------------------
@ bb_probe - D1: the module's baud from its flash, once after the reset
@ In       : - (Bluetooth not started since the reset; system clock MSI)
@ Out      : - (ble_baud_fast, bb_result, bb_ucr, bb_baud, ble_module_ours)
@ Clobbers : r0-r3, r12, flags
@ Stack    : 16 bytes (r4-r6, lr), and what bd_open / bd_close / brd_cc_cmd / bb_decide use
@ RAM      : writes bw_raw [0..5], ble_baud_fast, bb_result, bb_ucr, bb_baud (bb_decide / bb_fail), ble_module_ours;
@            cc_pin, cc_first
@ Context  : main only (sys/main.s sys_main, between lcd_init and sys_bootwin_begin)
@ Note     : bd_open (map 0, GET_CHIP_ID, READ_STATUS), OSCILLATOR_STABLE, CHIPINFO0 FLASHSIZE 128 KB, MOV FMAP,#3,
@            MOV DPTR,#0xFF07, three CODE bytes, MOV DPTR,#0xFF31, three CODE bytes; bd_close (RESET low until the
@            supply is off); PD3..PD5 analog as after usart2_deinit_pf15_low (bd_open drove PD4 low).  Read-only:
@            BB_CMD commands only.  On a meter without the bodge DD reads high (open pin with its pull-up): GET_CHIP_ID
@            gets no answer, result 5, 19200.
@ BM-1e    : after the six bytes, bb_ours_speed (our settings records of page 62, else the mark at 0x1F020) and, after
@            bd_close, bb_apply: our module -> the speed of its last good settings record (bb_result 10 / 11 / 12);
@            not ours -> the page-63 rule as before (design.md "BM-1e revised" R1, C1, C2', F1).  A failure of the
@            read leaves a module known as ours at its speed (bb_result the failure); ble_module_ours is written only
@            by a successful read (before BM-1e it was cleared at the entry).  Also called by fn_0800C51A at every
@            switch-on of Bluetooth when the module is known as ours (R2).
@ -----------------------------------------------------------------------------
FUNC bb_probe
    push {r4, r5, r6, lr}
    bl bd_open
    mov r4, r0                              @ r4 = result (2, 3, 5 of bd_open)
    cmp r0, #0
    bne .Lbb_close
    movs r4, #BB_R_OSC
    tst r2, #CC_ST_OSC
    beq .Lbb_close
    movs r4, #BW_R_NOANSWER
    BW_DO bb_c_dptr_inf, .Lbb_close
    BW_DO bb_c_movx, .Lbb_close             @ CHIPINFO0
    movs r4, #BB_R_SIZE
    ubfx r0, r0, #4, #3
    cmp r0, #CC_SIZE_128K
    bne .Lbb_close
    movs r4, #BW_R_NOANSWER
    BW_DO bb_c_fmap3, .Lbb_close
    BW_DO bb_c_dptr_baud, .Lbb_close
    movs r5, #0                             @ r5 = index 0..5 in bw_raw
    ldr r6, =bw_raw
1:  cmp r5, #3
    bne 2f
    BW_DO bb_c_dptr_baud2, .Lbb_close       @ the second record from index 3 on
2:  bl bw_code_byte
    cmp r1, #0
    bne .Lbb_close
    strb r0, [r6, r5]
    adds r5, r5, #1
    cmp r5, #6
    bne 1b
    movs r4, #0                             @ the six bytes read: the page-63 result stands for a module not ours
    bl bb_ours_speed                        @ BM-1e R1: our settings records, else the mark
    mov r5, r0                              @ r5, r6 = its result for bb_apply after bd_close
    mov r6, r1
.Lbb_close:
    bl bd_close                             @ RESET low, supply off, 100 ms, pins analog
    ldr r0, =GPIOD_BASE
    ldr r1, =ble_desc_usart_off
    bl brd_gpio_init                        @ PD3, PD4, PD5 analog: the state of a stopped link
    cmp r4, #0
    bne 1f
    mov r0, r5
    mov r1, r6
    movs r2, #1                             @ bw_raw holds the six bytes
    bl bb_apply
    pop {r4, r5, r6, pc}
1:  ldr r0, =ble_module_ours
    ldrb r0, [r0]
    cbz r0, 2f
    ldr r0, =bb_result
    strb r4, [r0]                           @ known as ours: the failure shown, its speed kept (BM-1e C2')
    pop {r4, r5, r6, pc}
2:  mov r0, r4
    bl bb_fail
    pop {r4, r5, r6, pc}
ENDFUNC bb_probe
    .ltorg

@ -----------------------------------------------------------------------------
@ bw_note_pos - the 2 KB page of a file offset into bw_page bits 5:0, bits 7:6 (BW_F62, BW_F63) kept
@ In       : r0 = file offset (0..0x1FFFF: page 0..63)
@ Out      : -
@ Clobbers : r0-r2
@ Stack    : 0
@ RAM      : reads and writes bw_page
@ Context  : main only
@ -----------------------------------------------------------------------------
LFUNC bw_note_pos
    ldr r1, =bw_page
    ldrb r2, [r1]
    and r2, r2, #(BW_F62 | BW_F63)
    orr r0, r2, r0, lsr #11
    strb r0, [r1]
    bx lr
ENDFUNC bw_note_pos
    .ltorg

@ -----------------------------------------------------------------------------
@ bw_read_chunk - the next BW_CHUNK bytes of the file in ff16_fil_a (0:BLEW.BIN or 0:BLEF.BIN) into bw_buf
@ In       : - (file open, card session)
@ Out      : r0 = 0 when BW_CHUNK bytes were read, else 1
@ Clobbers : r0-r3, r12, flags
@ Stack    : what bw_read_chunk_f uses (tail branch)
@ RAM      : writes bw_buf, bw_br
@ Context  : main only
@ -----------------------------------------------------------------------------
LFUNC bw_read_chunk
    ldr r0, =ff16_fil_a
    b bw_read_chunk_f
ENDFUNC bw_read_chunk
    .ltorg

@ -----------------------------------------------------------------------------
@ bw_read_chunk_f - the next BW_CHUNK bytes of an open file into bw_buf
@ In       : r0 = the FIL object (ff16_fil_a or ff16_fil_b; card session)
@ Out      : r0 = 0 when BW_CHUNK bytes were read, else 1
@ Clobbers : r0-r3, r12, flags
@ Stack    : 8 bytes (r4, lr), and what fat_f_read uses
@ RAM      : writes bw_buf, bw_br
@ Context  : main only
@ -----------------------------------------------------------------------------
LFUNC bw_read_chunk_f
    push {r4, lr}
    ldr r1, =bw_buf
    mov r2, #BW_CHUNK
    ldr r3, =bw_br
    bl fat_f_read
    cmp r0, #0
    bne 1f
    ldr r0, =bw_br
    ldr r0, [r0]
    cmp r0, #BW_CHUNK
    bne 1f
    movs r0, #0
    pop {r4, pc}
1:  movs r0, #1
    pop {r4, pc}
ENDFUNC bw_read_chunk_f
    .ltorg

@ -----------------------------------------------------------------------------
@ bw_seek - move the file pointer of 0:BLEW.BIN
@ In       : r0 = file offset
@ Out      : r0 = FRESULT (0 done)
@ Clobbers : r0-r3, r12, flags
@ Stack    : 8 bytes (r4, lr), and what fat_f_lseek uses
@ RAM      : -
@ Context  : main only
@ -----------------------------------------------------------------------------
LFUNC bw_seek
    push {r4, lr}
    mov r1, r0
    ldr r0, =ff16_fil_a
    bl fat_f_lseek
    pop {r4, pc}
ENDFUNC bw_seek
    .ltorg

@ -----------------------------------------------------------------------------
@ bw_verify - the module's whole flash against 0:BLEW.BIN, byte by byte from offset 0
@ In       : r0 = 0 before the write: in page 62 (0x1F000..0x1F7FF) any difference is allowed (r1 bit 0 out); in
@            page 63 below BW_TAIL a difference is allowed (r1 bit 1 out); at or above BW_TAIL a module byte m with
@            (m AND f) = f for the file byte f is allowed (r1 bit 1 out when m != f), any other stops with BW_R_TAIL;
@            a difference below page 62 stops with BW_R_OUTSIDE; r0 = 1 after the write: any difference stops with
@            BW_R_VERIFY; in both modes a difference in BW_STORE .. BW_STORE + BW_STORE_LEN - 1 (pages 50..61, the
@            stack's data store) is allowed; r0 = 2 (whole mode): any difference, the store band and page 63
@            included, stops with BW_R_VERIFY
@ Out      : r0 = 0 (no difference, or only allowed ones), BW_R_TAIL, BW_R_OUTSIDE, BW_R_VERIFY, BW_R_CARD or
@            BW_R_NOANSWER; r1 = the pages that differ (mode 0): bit 0 page 62, bit 1 page 63; 0 in mode 1
@ Clobbers : r0-r3, r12, flags
@ Stack    : 40 bytes (r3-r11, lr; [sp] holds the page flags), and what the called routines use
@ RAM      : writes bw_buf, bw_br, bw_c_fmap, bw_raw, bw_page bits 5:0 (on a stop, bw_note_pos)
@ Context  : main only, card session, file open
@ Note     : bank 0 from the common area CODE 0x0000, banks 1..3 through FMAP at CODE 0x8000 (as ble/bledump.s); the
@            bytes 0x1FF07..0x1FF09 and 0x1FF31..0x1FF33 are kept in bw_raw [0..5] on the way, [6] = 1 after the last.
@            The tail rule (design.md "BM-1t code revised" B1): flash writes only clear bits and an erased byte is
@            0xFF (SWRU191F 6.2), so (m AND f) = f holds for an erased, part-written or written byte of the file.
@ -----------------------------------------------------------------------------
LFUNC bw_verify
    push {r3, r4, r5, r6, r7, r8, r9, r10, r11, lr}
    mov r11, r0                             @ r11 = mode
    movs r0, #0
    str r0, [sp]                            @ page flags: none yet
    ldr r1, =bw_raw
    str r0, [r1]                            @ none of the six record bytes read yet
    str r0, [r1, #4]
    movs r4, #BW_R_CARD                     @ r4 = result
    movs r0, #0
    bl bw_seek
    cmp r0, #0
    bne .Lbv_ret
    mov r10, #0                             @ r10 = file offset
    movs r6, #0                             @ r6 = bank
    ldr r8, =bw_buf
    ldr r0, =bw_c_fmap
    ldr r1, =(0x9F750004 | (BW_C_INSTR3 << 8))  @ 4, BW_C_INSTR3, 0x75, 0x9F (little endian): MOV FMAP,#bank, the
    str r1, [r0]                            @ command byte under the assembly check above
.Lbv_bank:
    movs r4, #BW_R_NOANSWER
    ldr r0, =bb_c_dptr_zero                 @ bank 0: the common area
    cmp r6, #0
    beq 1f
    ldr r0, =bw_c_fmap
    strb r6, [r0, #4]                       @ MOV FMAP,#bank
    movs r1, #1
    bl brd_cc_cmd
    cmp r1, #0
    bne .Lbv_ret
    ldr r0, =bb_c_dptr_bank
1:  movs r1, #1
    bl brd_cc_cmd
    cmp r1, #0
    bne .Lbv_ret
    mov r7, #BW_BANK                        @ r7 = bytes left in the bank
.Lbv_byte:
    ands r0, r10, #(BW_CHUNK - 1)
    bne 2f
    movs r4, #BW_R_CARD
    bl bw_read_chunk                        @ the next 256 file bytes
    cmp r0, #0
    bne .Lbv_ret
2:  movs r4, #BW_R_NOANSWER                 @ every byte: a difference allowed earlier leaves no stale code
    bl bw_code_byte
    cmp r1, #0
    bne .Lbv_ret
    mov r5, r0                              @ r5 = the module's byte
    ldr r1, =BW_BAUDADR
    subs r0, r10, r1
    cmp r0, #2
    bls 4f                                  @ 0x1FF07..0x1FF09: index 0..2
    ldr r1, =BW_BAUDADR2
    subs r0, r10, r1
    cmp r0, #2
    bhi 3f                                  @ not one of 0x1FF31..0x1FF33 either
    adds r0, r0, #3                         @ index 3..5
4:  ldr r1, =bw_raw
    strb r5, [r1, r0]
    cmp r0, #5
    bne 3f
    movs r0, #1
    strb r0, [r1, #6]                       @ all six read (0x1FF33 is the last of them)
3:  and r0, r10, #(BW_CHUNK - 1)
    ldrb r0, [r8, r0]                       @ the file's byte
    cmp r0, r5
    beq .Lbv_next
    movs r4, #BW_R_VERIFY
    cmp r11, #2
    beq .Lbv_stop                           @ whole mode: no difference allowed anywhere
    ldr r1, =BW_STORE
    subs r1, r10, r1
    cmp r1, #BW_STORE_LEN
    blo .Lbv_next                           @ 0x19000..0x1EFFF: the data store, a difference is allowed (both modes)
    movs r4, #BW_R_VERIFY
    cmp r11, #0
    bne .Lbv_stop                           @ after the write: no difference allowed
    movs r4, #BW_R_OUTSIDE
    ldr r1, =BW_P62
    cmp r10, r1
    blo .Lbv_stop                           @ below page 62
    ldr r1, =BW_P63
    cmp r10, r1
    bhs 6f                                  @ page 63
    ldr r0, [sp]
    orr r0, r0, #1
    str r0, [sp]                            @ page 62 differs (no tail rule in page 62)
    b .Lbv_next
6:  movs r4, #BW_R_TAIL
    ldr r1, =BW_TAIL
    cmp r10, r1
    blo 5f                                  @ page 63 below 0x1FFC0: any difference allowed
    and r1, r0, r5                          @ 0x1FFC0..0x1FFFF: file AND module
    cmp r1, r0
    bne .Lbv_stop                           @ the module has a 0 bit where the file has a 1
5:  ldr r0, [sp]
    orr r0, r0, #2
    str r0, [sp]                            @ page 63 differs
.Lbv_next:
    add r10, r10, #1
    subs r7, r7, #1
    bne .Lbv_byte
    adds r6, r6, #1
    cmp r6, #BW_BANKS
    bne .Lbv_bank
    movs r4, #0
    b .Lbv_ret
.Lbv_stop:
    mov r0, r10
    bl bw_note_pos
.Lbv_ret:
    mov r0, r4
    ldr r1, [sp]
    pop {r3, r4, r5, r6, r7, r8, r9, r10, r11, pc}
ENDFUNC bw_verify
    .ltorg

@ -----------------------------------------------------------------------------
@ bw_mova - MOV A,#data in the CC2540 (command built in bw_c_ram)
@ In       : r0 = data byte
@ Out      : r0 = A, r1 = 0 done, 1 no answer
@ Clobbers : r0-r3, r12, flags
@ Stack    : what brd_cc_cmd uses (tail call)
@ RAM      : writes bw_c_ram
@ Context  : main only
@ -----------------------------------------------------------------------------
LFUNC bw_mova
    ldr r1, =(0x00740003 | (BW_C_INSTR2 << 8))  @ 3, BW_C_INSTR2, 0x74 (little endian), the command byte under the
    orr r1, r1, r0, lsl #24                 @ assembly check above; the data byte last
    ldr r0, =bw_c_ram
    str r1, [r0]
    movs r1, #1
    b brd_cc_cmd
ENDFUNC bw_mova
    .ltorg

@ -----------------------------------------------------------------------------
@ bw_fill_halt - one BW_CHUNK part of the page-0 halt image into bw_buf: 0xFF, and at page offset 0 the bytes
@                80 FE (SJMP to itself, SWRU191F Table 2-3 l.2137), so the image is `80 FE FF FF` + 2044 x 0xFF
@ In       : r0 = offset of the part in the page (0, 256, .. 1792; any multiple of BW_CHUNK)
@ Out      : -
@ Clobbers : r1-r3, flags
@ Stack    : 0
@ RAM      : writes bw_buf
@ Context  : main only
@ Note     : bytes written 0xFF leave the erased flash bits as they are (SWRU191F l.3984-3992)
@ -----------------------------------------------------------------------------
LFUNC bw_fill_halt
    ldr r1, =bw_buf
    movs r2, #0
    mvn r3, #0                              @ 0xFFFFFFFF
1:  str r3, [r1, r2]
    adds r2, r2, #4
    cmp r2, #BW_CHUNK
    bne 1b
    cbnz r0, 2f                             @ not the first part: all 0xFF
    movs r3, #0x80
    strb r3, [r1]                           @ SJMP
    movs r3, #0xFE
    strb r3, [r1, #1]                       @ rel -2: to itself
2:  bx lr
ENDFUNC bw_fill_halt
    .ltorg

@ -----------------------------------------------------------------------------
@ bw_dptr - MOV DPTR,#data16 in the CC2540 (command built in bw_c_dptr; 0x90 is a read-only instruction)
@ In       : r0 = data16 (0x0000..0xFFFF)
@ Out      : r0 = A, r1 = 0 done, 1 no answer
@ Clobbers : r0-r3, r12, flags
@ Stack    : what brd_cc_cmd uses (tail call)
@ RAM      : writes bw_c_dptr
@ Context  : main only
@ -----------------------------------------------------------------------------
LFUNC bw_dptr
    ldr r1, =(0x00900004 | (BW_C_INSTR3 << 8))  @ 4, BW_C_INSTR3, 0x90 (little endian), the command byte under the
    lsrs r2, r0, #8                         @ assembly check above; then the high byte, then the low byte
    orr r1, r1, r2, lsl #24
    ldr r2, =bw_c_dptr
    str r1, [r2]
    strb r0, [r2, #4]
    mov r0, r2
    movs r1, #1
    b brd_cc_cmd
ENDFUNC bw_dptr
    .ltorg

@ -----------------------------------------------------------------------------
@ bw_burst - one page into the CC2540 RAM: 8 BURST_WRITE commands of 256 bytes (DMA channel 0 armed); the page
@            comes from the file, or with bw_src = 1 from the page-0 halt image (bw_fill_halt)
@ In       : r0 = file offset of the page (any page start; not used with bw_src = 1); card session, file open,
@            channel 0 armed with DBG_BW
@ Out      : r0 = 0 done, BW_R_CARD or BW_R_NOANSWER
@ Clobbers : r0-r3, r12, flags
@ Stack    : 16 bytes (r4-r6, lr), and what brd_cc_burst / fat_f_read use
@ RAM      : writes bw_buf, bw_br; reads bw_src
@ Context  : main only
@ Note     : each data byte updates DBGDATA and triggers one single-mode transfer of channel 0 (SWRU191F l.3005-3007,
@            5275-5277); 8 x 256 triggers complete its LEN of 2048
@ -----------------------------------------------------------------------------
LFUNC bw_burst
    push {r4, r5, r6, lr}
    ldr r1, =bw_src
    ldrb r6, [r1]                           @ r6 = source: 0 the file, 1 the halt image
    movs r4, #BW_R_CARD
    cbnz r6, 7f                             @ the halt image: no file position
    bl bw_seek                              @ to the page
    cmp r0, #0
    bne 9f
7:  movs r5, #(BW_PAGE / BW_CHUNK)          @ r5 = bursts left
1:  cbz r6, 2f
    rsb r0, r5, #(BW_PAGE / BW_CHUNK)       @ part index 0..7
    lsls r0, r0, #8
    bl bw_fill_halt
    b 3f
2:  movs r4, #BW_R_CARD
    bl bw_read_chunk
    cmp r0, #0
    bne 9f
3:  movs r4, #BW_R_NOANSWER
    ldr r0, =bw_c_burst
    ldr r1, =bw_buf
    mov r2, #BW_CHUNK
    bl brd_cc_burst                         @ r0 = debug status byte
    cmp r1, #0
    bne 9f
    subs r5, r5, #1
    bne 1b
    movs r4, #0
9:  mov r0, r4
    pop {r4, r5, r6, pc}
ENDFUNC bw_burst
    .ltorg

@ -----------------------------------------------------------------------------
@ bw_ram_check - the CC2540 RAM page image (XDATA 0x0000..0x07FF) against one page of the file, or with bw_src = 1
@                against the page-0 halt image
@ In       : r0 = file offset of the page (any page start); card session, file open
@ Out      : r0 = 0 equal, BW_R_RAM (bw_page bits 5:0 = the page), BW_R_CARD or BW_R_NOANSWER
@ Clobbers : r0-r3, r12, flags
@ Stack    : 24 bytes (r3-r7, lr), and what the called routines use
@ RAM      : writes bw_buf, bw_br, bw_page bits 5:0 (on a difference, bw_note_pos); reads bw_src
@ Context  : main only
@ -----------------------------------------------------------------------------
LFUNC bw_ram_check
    push {r3, r4, r5, r6, r7, lr}
    mov r6, r0                              @ r6 = file offset of the page
    ldr r1, =bw_src
    ldrb r7, [r1]                           @ r7 = source: 0 the file, 1 the halt image
    movs r4, #BW_R_CARD
    cbnz r7, 7f                             @ the halt image: no file position
    bl bw_seek
    cmp r0, #0
    bne 9f
7:  movs r4, #BW_R_NOANSWER
    BW_DO bb_c_dptr_buf, 9f
    movs r5, #0                             @ r5 = index 0..2047
1:  ands r0, r5, #(BW_CHUNK - 1)
    bne 2f
    cbz r7, 3f
    mov r0, r5
    bl bw_fill_halt                         @ the next 256 bytes of the halt image
    b 2f
3:  movs r4, #BW_R_CARD
    bl bw_read_chunk
    cmp r0, #0
    bne 9f
    movs r4, #BW_R_NOANSWER
2:  BW_DO bb_c_movx, 9f                     @ r0 = the CC2540 RAM byte
    and r1, r5, #(BW_CHUNK - 1)
    ldr r2, =bw_buf
    ldrb r1, [r2, r1]
    cmp r0, r1
    bne 8f
    BW_DO bb_c_inc, 9f
    adds r5, r5, #1
    cmp r5, #BW_PAGE
    bne 1b
    movs r4, #0
    b 9f
8:  movs r4, #BW_R_RAM
    add r0, r6, r5
    bl bw_note_pos
9:  mov r0, r4
    pop {r3, r4, r5, r6, r7, pc}
ENDFUNC bw_ram_check
    .ltorg

@ -----------------------------------------------------------------------------
@ bw_load - one page of the file into the CC2540 RAM and read back: DMAIRQ cleared, channel 0 armed, bw_burst,
@           DMAIRQ channel 0 done, bw_ram_check
@ In       : r0 = file offset of the page (BW_P62 or BW_P63); card session, file open, WR_CONFIG 0x22 sent, the
@            descriptors in the CC2540 RAM and DMA0CFG / DMA1CFG set (bw_checks)
@ Out      : r0 = 0 the page image in the CC2540 RAM equal to the file; BW_R_CARD, BW_R_NOANSWER, BW_R_DMA0 or
@            BW_R_RAM (bw_page bits 5:0 = the page)
@ Clobbers : r0-r3, r12, flags
@ Stack    : 16 bytes (r4-r6, lr), and what the called routines use
@ RAM      : writes bw_buf, bw_br, bw_page bits 5:0 (BW_R_RAM)
@ Context  : main only
@ -----------------------------------------------------------------------------
LFUNC bw_load
    push {r4, r5, r6, lr}
    mov r5, r0                              @ r5 = file offset of the page
    movs r4, #BW_R_NOANSWER
    BW_DO bw_c_irq0, 9f                     @ DMAIRQ cleared
    BW_DO bw_c_arm0, 9f                     @ channel 0 armed (DBG_BW)
    mov r0, r5
    bl bw_burst                             @ the page of the file into the CC2540 RAM
    mov r4, r0
    cmp r0, #0
    bne 9f
    movs r4, #BW_R_NOANSWER
    BW_DO bb_c_rd_irq, 9f
    movs r4, #BW_R_DMA0
    tst r0, #1
    beq 9f                                  @ channel 0 did not complete its 2048 transfers
    mov r0, r5
    bl bw_ram_check                         @ the CC2540 RAM against the file
    mov r4, r0
9:  mov r0, r4
    pop {r4, r5, r6, pc}
ENDFUNC bw_load
    .ltorg

@ -----------------------------------------------------------------------------
@ bw_bat_ok - the battery rule of bft_install: low-battery flag clear and pwr_bat_cv at least 4.80 V
@ In       : -
@ Out      : r0 = 0 passed, 1 refused
@ Clobbers : r0, flags
@ Stack    : 0
@ RAM      : reads v_200080F9 (low-battery flag), pwr_bat_cv
@ Context  : main only
@ -----------------------------------------------------------------------------
LFUNC bw_bat_ok
    ldr r0, =v_200080F9
    ldrb r0, [r0]
    cbnz r0, 1f                             @ low-battery flag set
    ldr r0, =pwr_bat_cv
    ldrh r0, [r0]
    cmp r0, #BW_BAT_MIN
    blo 1f                                  @ below 4.80 V
    movs r0, #0
    bx lr
1:  movs r0, #1
    bx lr
ENDFUNC bw_bat_ok
    .ltorg

@ -----------------------------------------------------------------------------
@ bw_bat_fresh - BW_BAT_READS new battery readings, then the rule of bw_bat_ok (design.md "BM-1t code revised" m2)
@ In       : -
@ Out      : r0 = 0 passed, 1 refused (an end-of-conversion wait timed out, or the rule of bw_bat_ok)
@ Clobbers : r0-r3, r12, flags
@ Stack    : 8 bytes (r4, lr), and what adc_ch5_process uses
@ RAM      : what adc_ch5_process writes (pwr/battery.s: history, pwr_bat_cv, v_200080F9, the low-battery symbol state);
@            clears and reads brd_adc_eoc_late (brd/adc.s)
@ Context  : main only, run clock (MSI), card off
@ Note     : adc_ch5_process (pwr/battery.s:71) converts channel 5 and puts the value into the 20-entry history of
@            fn_080135B0 (new value at index 0, the others shifted up, pwr/battery.s:278-300); 20 calls replace every
@            entry, so pwr_bat_cv and v_200080F9 come from readings taken here only.  adc_select_channel_4_or_5 adds
@            1 to brd_adc_eoc_late for each EOC wait that reached its bound (its ADC_DR then is not a new
@            conversion); cleared here before the 20 readings, any count after them refuses.
@ -----------------------------------------------------------------------------
LFUNC bw_bat_fresh
    push {r4, lr}
    ldr r0, =brd_adc_eoc_late
    movs r1, #0
    str r1, [r0]                            @ no timed-out conversion yet
    movs r4, #BW_BAT_READS
1:  bl adc_ch5_process
    subs r4, r4, #1
    bne 1b
    ldr r0, =brd_adc_eoc_late
    ldr r0, [r0]
    cmp r0, #0
    bne 2f                                  @ a reading of the 20 without end of conversion
    bl bw_bat_ok
    pop {r4, pc}
2:  movs r0, #1
    pop {r4, pc}
ENDFUNC bw_bat_fresh
    .ltorg

@ -----------------------------------------------------------------------------
@ bw_chip_ok - the oscillator and the flash size after debug entry (both modes; design.md "BM-2w revised" R17)
@ In       : r2 = the READ_STATUS byte of bd_open; debug mode
@ Out      : r0 = 0 OSCILLATOR_STABLE and CHIPINFO0 FLASHSIZE 128 KB; BW_R_OSC, BW_R_SIZE or BW_R_NOANSWER
@ Clobbers : r0-r3, r12, flags
@ Stack    : 8 bytes (r4, lr), and what brd_cc_cmd uses
@ RAM      : -
@ Context  : main only
@ -----------------------------------------------------------------------------
LFUNC bw_chip_ok
    push {r4, lr}
    movs r4, #BW_R_OSC
    tst r2, #CC_ST_OSC
    beq 9f
    movs r4, #BW_R_NOANSWER
    BW_DO bb_c_dptr_inf, 9f
    BW_DO bb_c_movx, 9f                     @ CHIPINFO0
    movs r4, #BW_R_SIZE
    ubfx r0, r0, #4, #3
    cmp r0, #CC_SIZE_128K
    bne 9f
    movs r4, #0
9:  mov r0, r4
    pop {r4, pc}
ENDFUNC bw_chip_ok
    .ltorg

@ -----------------------------------------------------------------------------
@ bw_dma_prep - CLKCONSTA.CLKSPD, WR_CONFIG 0x22, the two descriptors into the CC2540 RAM and read back, DMA0CFG /
@               DMA1CFG (both modes; taken out of bw_checks, design.md "BM-2w revised" R14)
@ In       : - (debug mode)
@ Out      : r0 = 0 done; BW_R_CLOCK (CLKSPD above 001, SWRU191F l.3968-3972), BW_R_DESC or BW_R_NOANSWER
@ Clobbers : r0-r3, r12, flags
@ Stack    : 16 bytes (r4-r6, lr), and what the called routines use
@ RAM      : writes bw_c_ram (bw_mova)
@ Context  : main only
@ -----------------------------------------------------------------------------
LFUNC bw_dma_prep
    push {r4, r5, r6, lr}
    movs r4, #BW_R_NOANSWER
    BW_DO bb_c_rd_clk, 9f
    movs r4, #BW_R_CLOCK
    and r0, r0, #7
    cmp r0, #1
    bhi 9f
    movs r4, #BW_R_NOANSWER
    BW_DO bw_c_wrcfg, 9f                    @ WR_CONFIG 0x22: DMA_PAUSE 0, before any DMA register is written
    BW_DO bb_c_dptr_desc, 9f                @ the descriptors into the CC2540 RAM
    movs r5, #0
    ldr r6, =bw_desc
2:  ldrb r0, [r6, r5]
    bl bw_mova
    cmp r1, #0
    bne 9f
    BW_DO bw_c_movxw, 9f
    BW_DO bb_c_inc, 9f
    adds r5, r5, #1
    cmp r5, #(bw_desc_end - bw_desc)
    bne 2b
    BW_DO bb_c_dptr_desc, 9f                @ and read back
    movs r5, #0
3:  BW_DO bb_c_movx, 9f
    ldrb r1, [r6, r5]
    cmp r0, r1
    bne 8f
    BW_DO bb_c_inc, 9f
    adds r5, r5, #1
    cmp r5, #(bw_desc_end - bw_desc)
    bne 3b
    BW_DO bw_c_d0h, 9f                      @ DMA0CFG = channel 0 descriptor, DMA1CFG = channel 1 descriptor
    BW_DO bw_c_d0l, 9f
    BW_DO bw_c_d1h, 9f
    BW_DO bw_c_d1l, 9f
    movs r4, #0
    b 9f
8:  movs r4, #BW_R_DESC
9:  mov r0, r4
    pop {r4, r5, r6, pc}
ENDFUNC bw_dma_prep
    .ltorg

@ -----------------------------------------------------------------------------
@ bw_checks - every check and the CC2540 RAM load before the erase (design.md "BM-1t revised" order)
@ In       : - (debug mode, bw_chip_ok passed, card session, 0:BLEW.BIN open)
@ Out      : r0 = 0 ready for the first erase (bw_page bits 7:6 the pages to write; channel 0 done, the image of the
@            first of them, page 62 when it differs, else page 63, in the CC2540 RAM equal to the file), else BW_R_*
@            (1..18 or 27; the module's flash not touched)
@ Clobbers : r0-r3, r12, flags
@ Stack    : 16 bytes (r4-r6, lr), and what the called routines use
@ RAM      : writes bw_buf, bw_br, bw_c_ram, bw_c_fmap, bw_raw, bw_page; reads bw_ref, v_200080F9 (low-battery flag),
@            pwr_bat_cv; ff16_fil_b (0:BLE112.BIN, open) read by bw_ref_same
@ Context  : main only
@ -----------------------------------------------------------------------------
LFUNC bw_checks
    push {r4, r5, r6, lr}
    movs r4, #BW_R_FSIZE                    @ the file: 131072 bytes (FIL obj.objsize, 64 bit)
    ldr r0, =ff16_fil_a
    ldr r1, [r0, #OBJ_OBJSIZE]
    ldr r2, [r0, #(OBJ_OBJSIZE + 4)]
    cmp r1, #BW_FLASH
    bne .Lbc_ret
    cmp r2, #0
    bne .Lbc_ret                            @ (the chip's 128 KB: bw_chip_ok, before the card session)
    movs r4, #BW_R_CARD                     @ the file's 0x1FFC0..0x1FFFF
    ldr r0, =BW_TAIL
    bl bw_seek
    cmp r0, #0
    bne .Lbc_ret
    ldr r0, =ff16_fil_a
    ldr r1, =bw_buf
    movs r2, #BW_TAILN
    ldr r3, =bw_br
    bl fat_f_read
    cmp r0, #0
    bne .Lbc_ret
    ldr r0, =bw_br
    ldr r0, [r0]
    cmp r0, #BW_TAILN
    bne .Lbc_ret
    movs r4, #BW_R_FFTAIL                   @ its lock-bit bytes 0x1FFF0..0x1FFFF: all 0xFF
    ldr r1, =bw_buf
    movs r2, #BW_FFOFS
1:  ldrb r0, [r1, r2]
    cmp r0, #0xFF
    bne .Lbc_ret
    adds r2, r2, #1
    cmp r2, #BW_TAILN
    bne 1b
    movs r4, #BW_R_REF                      @ all 64 equal to those of 0:BLE112.BIN (bw_ref)
    ldr r3, =bw_ref
    movs r2, #0
4:  ldrb r0, [r1, r2]
    ldrb r12, [r3, r2]
    cmp r0, r12
    bne .Lbc_ret
    adds r2, r2, #1
    cmp r2, #BW_TAILN
    bne 4b
    bl bw_ref_same                          @ 0:BLE112.BIN = 0:BLEW.BIN over 0x00000..0x18FFF
    mov r4, r0
    cmp r0, #0
    bne .Lbc_ret
    bl bw_bat_ok                            @ the battery rule of bft_install, before the long compare
    movs r4, #BW_R_BATTERY
    cmp r0, #0
    bne .Lbc_ret
    movs r0, #0                             @ the whole flash: equal below page 62, the tail rule, page 62 / 63 differ
    bl bw_verify
    mov r4, r0
    cmp r0, #0
    bne .Lbc_ret
    movs r4, #BW_R_EQUAL
    cmp r1, #0
    beq .Lbc_ret                            @ pages 62 and 63 equal too: nothing to write
    lsls r0, r1, #6                         @ r1 bit 0 page 62, bit 1 page 63 -> BW_F62, BW_F63
    ldr r1, =bw_page
    strb r0, [r1]                           @ bw_page = the pages to write (bits 5:0 0: no stop so far)
    bl bw_dma_prep                          @ CLKSPD, WR_CONFIG, descriptors, DMA0CFG / DMA1CFG
    mov r4, r0
    cmp r0, #0
    bne .Lbc_ret
    ldr r1, =bw_page
    ldrb r1, [r1]
    ldr r0, =BW_P62                         @ the first page to write: 62 when it differs, else 63
    tst r1, #BW_F62
    bne 5f
    ldr r0, =BW_P63
5:  bl bw_load                              @ that page into the CC2540 RAM and read back
    mov r4, r0
.Lbc_ret:
    mov r0, r4
    pop {r4, r5, r6, pc}
ENDFUNC bw_checks
    .ltorg

@ -----------------------------------------------------------------------------
@ bw_ref_same - 0:BLE112.BIN (ff16_fil_b) against 0:BLEW.BIN (ff16_fil_a) over 0x00000..0x18FFF (below the store
@               band 0x19000..0x1EFFF that bw_verify does not compare and below page 62, which 0:BLEW.BIN may change,
@               design.md "BM-1n design", "BM-1n revised" m3), BW_HALF bytes of each per step into the two halves of
@               bw_buf
@ In       : - (card session, both files open)
@ Out      : r0 = 0 equal; BW_R_REF (a byte differs, bw_page = its 2 KB page; or a seek or read failed)
@ Clobbers : r0-r3, r12, flags
@ Stack    : 16 bytes (r4-r6, lr), and what the FatFs calls use
@ RAM      : writes bw_buf, bw_br, bw_page (on a difference); moves the file pointers of ff16_fil_a and ff16_fil_b
@ Context  : main only
@ Note     : with bw_verify (the module equal to 0:BLEW.BIN below page 62 outside the store band) this makes
@            0:BLE112.BIN, whose tail is bw_ref, the read-out of the module on the bench.  bw_verify seeks 0:BLEW.BIN to
@            0 again.
@ -----------------------------------------------------------------------------
LFUNC bw_ref_same
    push {r4, r5, r6, lr}
    movs r4, #BW_R_REF                      @ r4 = result
    movs r0, #0
    bl bw_seek                              @ 0:BLEW.BIN from offset 0
    cmp r0, #0
    bne 9f
    ldr r0, =ff16_fil_b
    movs r1, #0
    bl fat_f_lseek                          @ 0:BLE112.BIN from offset 0
    cmp r0, #0
    bne 9f
    movs r5, #0                             @ r5 = file offset
    ldr r6, =BW_STORE                       @ r6 = end: the store band (BW_STORE + BW_STORE_LEN = BW_P62)
1:  ldr r0, =ff16_fil_a
    ldr r1, =bw_buf
    movs r2, #BW_HALF
    ldr r3, =bw_br
    bl fat_f_read                           @ 0:BLEW.BIN into bw_buf [0..127]
    cmp r0, #0
    bne 9f
    ldr r0, =bw_br
    ldr r0, [r0]
    cmp r0, #BW_HALF
    bne 9f
    ldr r0, =ff16_fil_b
    ldr r1, =(bw_buf + BW_HALF)
    movs r2, #BW_HALF
    ldr r3, =bw_br
    bl fat_f_read                           @ 0:BLE112.BIN into bw_buf [128..255]
    cmp r0, #0
    bne 9f
    ldr r0, =bw_br
    ldr r0, [r0]
    cmp r0, #BW_HALF
    bne 9f
    ldr r1, =bw_buf
    movs r2, #0
2:  ldrb r0, [r1, r2]
    adds r3, r2, #BW_HALF
    ldrb r3, [r1, r3]
    cmp r0, r3
    bne 8f
    adds r2, r2, #1
    cmp r2, #BW_HALF
    bne 2b
    adds r5, r5, #BW_HALF
    cmp r5, r6
    blo 1b
    movs r4, #0                             @ equal over 0x00000..0x18FFF
    b 9f
8:  lsrs r0, r5, #11                        @ the 2 KB page of this step (BW_HALF divides 2048)
    ldr r1, =bw_page
    strb r0, [r1]
9:  mov r0, r4
    pop {r4, r5, r6, pc}
ENDFUNC bw_ref_same
    .ltorg

@ -----------------------------------------------------------------------------
@ bw_ref_load - open 0:BLE112.BIN (the 0xB3 read-out of this module) in ff16_fil_b, its 0x1FFC0..0x1FFFF into bw_ref
@ In       : - (card session, f_mount done, ff16_fil_b free)
@ Out      : r0 = 0 loaded, the file left open (bw_session closes it); BW_R_REF (f_open FR_NO_FILE or FR_NO_PATH, or
@            not 131072 bytes), BW_R_CARD (any other f_open error, seek or read failed); on r0 != 0 the file is closed
@ Clobbers : r0-r3, r12, flags
@ Stack    : 8 bytes (r4, lr), and what the FatFs calls use
@ RAM      : writes bw_ref, bw_br; ff16_fil_b (opened read only)
@ Context  : main only
@ Note     : design.md "BM-1t code revised" B1: the file to be written must carry this module's tail.
@ -----------------------------------------------------------------------------
LFUNC bw_ref_load
    push {r4, lr}
    ldr r0, =ff16_fil_b
    ldr r1, =bw_ref_name
    movs r2, #FA_READ
    bl fn_08021BCC                          @ f_open
    movs r4, #BW_R_REF                      @ no such file or path: 27
    cmp r0, #FR_NO_FILE
    beq 9f
    cmp r0, #FR_NO_PATH
    beq 9f
    movs r4, #BW_R_CARD                     @ any other f_open error: card error 4
    cmp r0, #0
    bne 9f                                  @ not opened: nothing to close
    movs r4, #BW_R_REF
    ldr r0, =ff16_fil_b                     @ 131072 bytes (FIL obj.objsize, 64 bit)
    ldr r1, [r0, #OBJ_OBJSIZE]
    ldr r2, [r0, #(OBJ_OBJSIZE + 4)]
    cmp r1, #BW_FLASH
    bne 8f
    cmp r2, #0
    bne 8f
    movs r4, #BW_R_CARD
    ldr r0, =ff16_fil_b
    ldr r1, =BW_TAIL
    bl fat_f_lseek
    cmp r0, #0
    bne 8f
    ldr r0, =ff16_fil_b
    ldr r1, =bw_ref
    movs r2, #BW_TAILN
    ldr r3, =bw_br
    bl fat_f_read
    cmp r0, #0
    bne 8f
    ldr r0, =bw_br
    ldr r0, [r0]
    cmp r0, #BW_TAILN
    bne 8f
    movs r0, #0                             @ loaded, the file stays open for bw_ref_same
    pop {r4, pc}
8:  ldr r0, =ff16_fil_b
    bl fn_0802224C                          @ f_close (opened read only: nothing written back)
9:  mov r0, r4
    pop {r4, pc}
ENDFUNC bw_ref_load
    .ltorg

@ -----------------------------------------------------------------------------
@ bw_tail_ram - page 63's last 64 bytes in the CC2540 RAM (XDATA 0x07C0..0x07FF) against bw_ref, the last 16 of them
@               0xFF (design.md "BM-1n revised" B1: the page loaded in a later card session from a file the checks of
@               bw_checks did not read again)
@ In       : - (debug mode, page 63's image in the CC2540 RAM, bw_ref loaded by bw_ref_load in this run)
@ Out      : r0 = 0 equal; BW_R_TAIL (a byte differs from bw_ref, or one of 0x07F0..0x07FF is not 0xFF) or BW_R_NOANSWER
@ Clobbers : r0-r3, r12, flags
@ Stack    : 16 bytes (r4-r6, lr), and what brd_cc_cmd uses
@ RAM      : reads bw_ref
@ Context  : main only
@ -----------------------------------------------------------------------------
LFUNC bw_tail_ram
    push {r4, r5, r6, lr}
    movs r4, #BW_R_NOANSWER
    BW_DO bb_c_dptr_rtail, 9f
    movs r5, #0                             @ r5 = index 0..63
    ldr r6, =bw_ref
1:  movs r4, #BW_R_NOANSWER
    BW_DO bb_c_movx, 9f                     @ r0 = the CC2540 RAM byte
    movs r4, #BW_R_TAIL
    ldrb r1, [r6, r5]
    cmp r0, r1
    bne 9f                                  @ not this module's tail
    cmp r5, #BW_FFOFS
    blo 2f
    cmp r0, #0xFF
    bne 9f                                  @ a lock-bit byte not 0xFF
2:  movs r4, #BW_R_NOANSWER
    BW_DO bb_c_inc, 9f
    adds r5, r5, #1
    cmp r5, #BW_TAILN
    bne 1b
    movs r4, #0
9:  mov r0, r4
    pop {r4, r5, r6, pc}
ENDFUNC bw_tail_ram
    .ltorg

@ -----------------------------------------------------------------------------
@ bw_mark - a marker file (0:BLEW.RUN or 0:BLEF.RUN) in its own card session (design.md "BM-1n revised" B2,
@           "BM-2w revised" R3)
@ In       : r0 = 0 look for it (f_stat), 1 create it (f_open FA_CREATE_ALWAYS | FA_WRITE, f_close) and look for it,
@            2 delete it (f_unlink); r1 = its name (bw_mark_name or bwf_mark_name)
@ Out      : r0 = 0 found / created and found / deleted, 1 no such file (FR_NO_FILE or FR_NO_PATH), 2 the card, the
@            mount or another file call failed (callers that test only 0 treat 1 and 2 alike; bw_marker_any refuses
@            on 2, as the card could not show that no marker is there)
@ Clobbers : r0-r3, r12, flags
@ Stack    : 16 bytes (r4-r6, lr), and what the FatFs and card calls use
@ RAM      : the FatFs objects ff16_fatfs, ff16_fil_a (create), ff16_finfo (f_stat) (one user at a time,
@            ff16/ff16_api.s)
@ Context  : main only, run clock (MSI) on entry and on return
@ Note     : the session of bw_session: card clock (sys_clock_select 1), card bring-up with 10 tries, f_mount and its
@            result, the file call, card off, run clock.  The card is tested by the first file call (sd/diskio.s
@            sd_bringup_retry Note); any FRESULT other than 0 gives r0 = 1.
@ -----------------------------------------------------------------------------
LFUNC bw_mark
    push {r4, r5, r6, lr}
    mov r5, r0                              @ r5 = operation
    mov r6, r1                              @ r6 = the marker's name
    movs r4, #2                             @ r4 = result: card or mount failed
    movs r0, #1
    bl sys_clock_select                     @ card clock
    movs r0, #10
    bl fn_0801F84C                          @ card bring-up, 10 tries
    cmp r0, #0
    bne 9f
    ldr r1, =ff16_fatfs
    movs r0, #0
    bl fn_08021B80                          @ f_mount(0, fs)
    cmp r0, #0
    bne 9f
    cmp r5, #2
    beq 5f
    cmp r5, #1
    bne 4f
    ldr r0, =ff16_fil_a
    mov r1, r6
    movs r2, #(FA_CREATE_ALWAYS | FA_WRITE)
    bl fn_08021BCC                          @ f_open: the file created (an existing one cut to 0 bytes)
    cmp r0, #0
    bne 9f                                  @ not opened: nothing to close
    ldr r0, =ff16_fil_a
    bl fn_0802224C                          @ f_close: the directory entry written to the card
    cmp r0, #0
    bne 9f
4:  mov r0, r6
    ldr r1, =ff16_finfo
    bl fat_f_stat                           @ the file present
    b 6f
5:  mov r0, r6
    bl fat_f_unlink
6:  movs r4, #0
    cbz r0, 9f                              @ done
    movs r4, #1
    cmp r0, #FR_NO_FILE
    beq 9f                                  @ no such file
    cmp r0, #FR_NO_PATH
    beq 9f
    movs r4, #2                             @ another file call error
9:  bl fn_08022932                          @ card off
    movs r0, #0
    bl sys_clock_select                     @ run clock
    mov r0, r4
    pop {r4, r5, r6, pc}
ENDFUNC bw_mark
    .ltorg

@ -----------------------------------------------------------------------------
@ bw_session - one card session around bw_checks (r0 = 0), around the read-back after the write (r0 = 1) or around
@              the CC2540 RAM load of page 63 after page 62 was written (r0 = 2, bw_load BW_P63, then bw_tail_ram)
@ In       : r0 = 0, 1 or 2
@ Out      : r0 = mode 0: 0, the BW_R_* of bw_ref_load or of bw_checks (BW_R_CARD when the card or the file failed);
@            mode 1: BW_R_DONE, BW_R_VERIFY or BW_R_UNVERIFIED; mode 2: 0 or the BW_R_* of bw_load or of bw_tail_ram
@            (BW_R_CARD when the card or the file failed)
@ Clobbers : r0-r3, r12, flags
@ Stack    : 16 bytes (r4-r6, lr), and what the called routines use
@ RAM      : as bw_ref_load / bw_checks / bw_verify / bw_load; the FatFs objects ff16_fatfs, ff16_fil_a (0:BLEW.BIN) and in
@            mode 0 ff16_fil_b (0:BLE112.BIN, closed before the card goes off) (one user at a time, ff16/ff16_api.s)
@ Context  : main only
@ Note     : as ble/bledump.s bd_read_flash: card clock (sys_clock_select 1), card bring-up with 10 tries, f_mount and
@            its result (design.md "BM-1t code revised" m3), in mode 0 bw_ref_load, f_open of 0:BLEW.BIN (read only),
@            the work, f_close, card off, run clock (MSI).
@ -----------------------------------------------------------------------------
LFUNC bw_session
    push {r4, r5, r6, lr}
    mov r5, r0                              @ r5 = mode
    movs r4, #BW_R_CARD
    movs r0, #1
    bl sys_clock_select                     @ card clock
    movs r0, #10
    bl fn_0801F84C                          @ card bring-up, 10 tries
    cmp r0, #0
    bne 2f
    ldr r1, =ff16_fatfs
    movs r0, #0
    bl fn_08021B80                          @ f_mount(0, fs)
    cmp r0, #0
    bne 2f                                  @ not mounted: BW_R_CARD
    cmp r5, #0
    bne 5f
    bl bw_ref_load                          @ mode 0: 0x1FFC0..0x1FFFF of 0:BLE112.BIN into bw_ref
    mov r4, r0
    cmp r0, #0
    bne 2f
    movs r4, #BW_R_CARD
5:  ldr r0, =ff16_fil_a
    ldr r1, =bw_name
    movs r2, #FA_READ
    bl fn_08021BCC                          @ f_open
    cmp r0, #0
    bne 6f
    cmp r5, #0
    bne 1f
    bl bw_checks
    b 3f
1:  cmp r5, #2
    bne 7f
    ldr r0, =BW_P63
    bl bw_load                              @ mode 2: page 63 into the CC2540 RAM and read back
    cmp r0, #0
    bne 3f
    bl bw_tail_ram                          @ its last 64 bytes in the CC2540 RAM: bw_ref, lock bytes 0xFF
    b 3f
7:  movs r0, #1
    bl bw_verify
3:  mov r4, r0
    ldr r0, =ff16_fil_a
    bl fn_0802224C                          @ f_close (opened read only: nothing written back)
6:  cmp r5, #0
    bne 2f
    ldr r0, =ff16_fil_b
    bl fn_0802224C                          @ mode 0: f_close of 0:BLE112.BIN, left open by bw_ref_load
2:  bl fn_08022932                          @ card off
    movs r0, #0
    bl sys_clock_select                     @ run clock
    cmp r5, #1
    bne 4f                                  @ modes 0 and 2: the result as it is
    cmp r4, #0                              @ after the write: equal = done
    it eq
    moveq r4, #BW_R_DONE
    cmp r4, #BW_R_CARD                      @ the read-back did not finish
    it eq
    moveq r4, #BW_R_UNVERIFIED
    cmp r4, #BW_R_NOANSWER
    it eq
    moveq r4, #BW_R_UNVERIFIED
4:  mov r0, r4
    pop {r4, r5, r6, pc}
ENDFUNC bw_session
    .ltorg

@ -----------------------------------------------------------------------------
@ bw_faddr - FADDRL = 0x00, FADDRH = page << 1: word address page x 512 = byte page x 2048, the page in FADDRH[7:1]
@            (62: 0x7C, word 0x7C00, byte 0x1F000; 63: 0x7E, word 0x7E00, byte 0x1F800)
@ In       : r0 = page (BW_PG62 or BW_PG63)
@ Out      : r0 = 0 done, 1 no answer (DPTR = FADDRH after it)
@ Clobbers : r0-r3, r12, flags
@ Stack    : 8 bytes (r4, lr), and what brd_cc_cmd uses
@ RAM      : writes bw_c_ram (bw_mova)
@ Context  : main only
@ -----------------------------------------------------------------------------
LFUNC bw_faddr
    push {r4, lr}
    lsls r4, r0, #1                         @ r4 = FADDRH = page << 1
    BW_DO bw_c_dptr_faddr, 1f
    BW_DO bw_c_a_faddrl, 1f
    BW_DO bw_c_movxw, 1f                    @ FADDRL
    BW_DO bb_c_inc, 1f
    mov r0, r4
    bl bw_mova                              @ MOV A,#FADDRH
    cmp r1, #0
    bne 1f
    BW_DO bw_c_movxw, 1f                    @ FADDRH
    movs r0, #0
    pop {r4, pc}
1:  movs r0, #1
    pop {r4, pc}
ENDFUNC bw_faddr
    .ltorg

@ -----------------------------------------------------------------------------
@ bw_faddr_chk - FADDRL / FADDRH read back after bw_faddr, before an erase or write command (design.md "BM-2w revised"
@                R18): FADDRL must be 0x00 and FADDRH page << 1; while bwf_core runs (bwf_active) also the page at most
@                BWF_LAST and FADDRH below 0x7E (page 63's 0x7E / 0x7F refused)
@ In       : r0 = page; debug mode
@ Out      : r0 = 0 passed; BW_R_FADDR (read back wrong), BW_R_GUARD (page above BWF_LAST in whole mode) or
@            BW_R_NOANSWER
@ Clobbers : r0-r3, r12, flags
@ Stack    : 16 bytes (r4-r6, lr), and what brd_cc_cmd uses
@ RAM      : reads bwf_active
@ Context  : main only
@ Note     : FADDRL / FADDRH are R/W (SWRU191F l.4206-4215): the bytes read are those the flash controller uses
@ -----------------------------------------------------------------------------
LFUNC bw_faddr_chk
    push {r4, r5, r6, lr}
    mov r6, r0                              @ r6 = page
    movs r4, #BW_R_GUARD
    ldr r1, =bwf_active
    ldrb r1, [r1]
    cbz r1, 1f
    cmp r6, #BWF_LAST
    bhi 9f                                  @ whole mode: never above page 62
1:  movs r4, #BW_R_NOANSWER
    BW_DO bw_c_dptr_faddr, 9f
    BW_DO bb_c_movx, 9f                     @ r0 = FADDRL
    mov r5, r0
    BW_DO bb_c_inc, 9f
    BW_DO bb_c_movx, 9f                     @ r0 = FADDRH
    movs r4, #BW_R_FADDR
    cbnz r5, 9f                             @ FADDRL not 0x00
    lsls r1, r6, #1
    cmp r0, r1
    bne 9f                                  @ FADDRH not page << 1
    ldr r1, =bwf_active
    ldrb r1, [r1]
    cbz r1, 2f
    cmp r0, #(BW_PG63 << 1)
    bhs 9f                                  @ whole mode: 0x7E / 0x7F is page 63
2:  movs r4, #0
9:  mov r0, r4
    pop {r4, r5, r6, pc}
ENDFUNC bw_faddr_chk
    .ltorg

@ -----------------------------------------------------------------------------
@ bw_poll - read FCTL until the given bits are clear: bw_delay_ms(r1) before the first read, at most BW_POLLS
@ further reads after bw_delay_ms(1) each; every read waits up to BW_READY_TRIES for DD ready
@ In       : r0 = FCTL bits that must clear (DPTR = FCTL), r1 = milliseconds before the first read
@ Out      : r0 = 0 cleared, 1 not within BW_POLLS + 1 reads or no answer; r1 = the last FCTL read (0 when none)
@ Clobbers : r0-r3, r12, flags
@ Stack    : 16 bytes (r4-r6, lr), and what brd_cc_cmd uses
@ RAM      : -
@ Context  : main only, MSI only (bw_delay_ms, the ready budget)
@ Note     : design.md "BM-1t code revised" M1: first erase poll after >= 25 ms, first write poll after >= 15 ms,
@            ready budget >= 50 ms (header: BW_READY_TRIES).
@ -----------------------------------------------------------------------------
LFUNC bw_poll
    push {r4, r5, r6, lr}
    mov r5, r0                              @ r5 = mask
    movs r4, #(BW_POLLS + 1)
    movs r6, #0                             @ r6 = last FCTL
    mov r0, r1
    b 4f                                    @ the first wait: r1 milliseconds
1:  movs r0, #1
4:  bl bw_delay_ms
    ldr r0, =bb_c_movx
    ldr r1, =BW_FCTL_R1                     @ one output byte, the FCTL ready budget
    bl brd_cc_cmd
    cmp r1, #0
    bne 2f
    mov r6, r0
    tst r0, r5
    beq 3f
    subs r4, r4, #1
    bne 1b
2:  movs r0, #1
    mov r1, r6
    pop {r4, r5, r6, pc}
3:  movs r0, #0
    mov r1, r6
    pop {r4, r5, r6, pc}
ENDFUNC bw_poll
    .ltorg

@ -----------------------------------------------------------------------------
@ bw_flash - page erase and write of one page from the CC2540 RAM (DMA channel 1)
@ In       : r0 = page (BW_PG62 or BW_PG63 from bw_core; 0..BWF_LAST from bwf_flash_pg); debug mode, that page's image
@            in the CC2540 RAM (bw_load), descriptors and DMA1CFG set; system clock MSI
@ Out      : r0 = 0 written (FCTL WRITE / BUSY clear, ABORT 0, DMAIRQ channel 1 set); BW_R_NOANSWER, BW_R_BUSY,
@            BW_R_FADDR or BW_R_GUARD before the erase command (bw_faddr_chk); BW_R_ERASE, BW_R_EABORT, BW_R_WRITE,
@            BW_R_WABORT, BW_R_DMA1, BW_R_FADDR or BW_R_GUARD (no write command sent) after it;
@            r1 = 1 once the command that writes FCTL.ERASE was sent (answered or not), else 0
@ Clobbers : r0-r3, r12, flags
@ Stack    : 16 bytes (r4-r6, lr), and what the called routines use
@ RAM      : writes bw_page bits 5:0 = the page (bw_note_pos), bw_c_ram (bw_faddr)
@ Context  : main only, MSI only
@ Note     : FCTL is changed by read, ORL, write (TI's own example: FCTL |= 0x01, SWRU191F l.4124), so CM keeps its
@            value; BUSY must be clear before each start (l.4123)
@ -----------------------------------------------------------------------------
LFUNC bw_flash
    push {r4, r5, r6, lr}
    mov r6, r0                              @ r6 = page
    lsls r0, r6, #11
    bl bw_note_pos                          @ bw_page bits 5:0 = this page
    movs r5, #0                             @ r5 = erase command sent
    movs r4, #BW_R_NOANSWER
    mov r0, r6
    bl bw_faddr
    cmp r0, #0
    bne 9f
    mov r0, r6
    bl bw_faddr_chk                         @ FADDR read back before the erase command
    cbz r0, 1f
    mov r4, r0                              @ 38, 36 or 5: no erase sent
    b 9f
1:  BW_DO bb_c_dptr_fctl, 9f
    BW_DO bb_c_movx, 9f                     @ r0 = FCTL
    movs r4, #BW_R_BUSY
    tst r0, #CC_FCTL_BUSY
    bne 9f                                  @ the controller is busy: nothing started
    movs r4, #BW_R_NOANSWER                 @ not busy: a command failing now is no answer, not busy
    BW_DO bw_c_orl_erase, 9f                @ A = FCTL | ERASE
    movs r4, #BW_R_ERASE
    movs r5, #1
    BW_DOL bw_c_movxw, 9f                   @ FCTL = A: the erase of the page starts
    movs r0, #(CC_FCTL_BUSY | CC_FCTL_ERASE)
    movs r1, #BW_ERASE_MS
    bl bw_poll
    cmp r0, #0
    bne 9f
    movs r4, #BW_R_EABORT
    tst r1, #CC_FCTL_ABORT
    bne 9f
    movs r4, #BW_R_WRITE
    mov r0, r6
    bl bw_faddr                             @ the start address again
    cmp r0, #0
    bne 9f
    mov r0, r6
    bl bw_faddr_chk                         @ FADDR read back before the write command
    cbz r0, 2f
    cmp r0, #BW_R_NOANSWER
    beq 9f                                  @ no answer after the erase: BW_R_WRITE as before
    mov r4, r0                              @ 38 or 36: no write sent
    b 9f
2:  BW_DO bw_c_irq0, 9f                     @ DMAIRQ cleared
    BW_DO bw_c_arm1, 9f                     @ channel 1 armed (FLASH) before FCTL.WRITE (SWRU191F l.4141-4143)
    BW_DO bb_c_dptr_fctl, 9f
    BW_DO bb_c_movx, 9f
    tst r0, #CC_FCTL_BUSY
    bne 9f
    BW_DO bw_c_orl_write, 9f                @ A = FCTL | WRITE
    BW_DOL bw_c_movxw, 9f                   @ FCTL = A: the DMA and the flash controller write the 2048 bytes
    movs r0, #(CC_FCTL_BUSY | CC_FCTL_WRITE)
    movs r1, #BW_WRITE_MS
    bl bw_poll
    cmp r0, #0
    bne 9f
    movs r4, #BW_R_WABORT
    tst r1, #CC_FCTL_ABORT
    bne 9f
    movs r4, #BW_R_WRITE
    BW_DO bb_c_rd_irq, 9f
    movs r4, #BW_R_DMA1
    tst r0, #2
    beq 9f                                  @ channel 1 did not complete its 2048 transfers
    movs r4, #0
9:  mov r0, r4
    mov r1, r5
    pop {r4, r5, r6, pc}
ENDFUNC bw_flash
    .ltorg

@ -----------------------------------------------------------------------------
@ bw_run - BM-1t / BM-1n: write the pages among 62 and 63 of the BLE112's flash that differ from 0:BLEW.BIN, page 62
@          first (key code 0xB4)
@ In       : -
@ Out      : - (bw_result, bw_page; after an erase command also ble_baud_fast, bb_result, bb_ucr, bb_baud)
@ Clobbers : r0-r3, r12, flags
@ Stack    : what bw_core uses (tail branch)
@ RAM      : writes bw_result, bw_page and the RAM of the routines it calls
@ Context  : main only (ble/commands.s key code dispatch)
@ Note     : bw_core with r0 = 0: the link stopped first (bd_link_stop) and started again at the end.
@ -----------------------------------------------------------------------------
FUNC bw_run
    movs r0, #0
    b bw_core
ENDFUNC bw_run

@ -----------------------------------------------------------------------------
@ bw_boot - BM-1n revised B2: at power-on, the write of bw_run again when the marker 0:BLEW.RUN is on the card
@ In       : - (Bluetooth not started since the reset, the module off and PD3..PD5 analog after bb_probe; MSI)
@ Out      : - (bw_result, bw_page and what bw_core writes when the marker was found; nothing else changed otherwise)
@ Clobbers : r0-r3, r12, flags
@ Stack    : 8 bytes (r4, lr), and what bw_mark / bw_core use
@ RAM      : as bw_mark and bw_core
@ Context  : main only (sys/main.s sys_main, after bb_probe, before sys_bootwin_begin)
@ Note     : 0:BLEF.RUN is looked for first: present alone -> bwf_core 1; with 0:BLEW.RUN too -> bw_result 37, no
@            write; 0:BLEW.RUN alone -> bw_core 1.
@            no card, no FAT volume or no marker: bw_mark 0 gives 1 and nothing more is done.  bw_core with r0 = 1: no
@            link stop (the link is not up), 20 new battery readings before the checks (pwr_bat_cv is 0 after the
@            reset, sys/reset.s clears .bss_port, so the rule of bw_checks needs readings first), and at the end the
@            module off with PD3..PD5 analog as bb_probe leaves them.
@ -----------------------------------------------------------------------------
FUNC bw_boot
    push {r4, lr}
    movs r0, #0
    ldr r1, =bwf_mark_name
    bl bw_mark
    mov r4, r0                              @ r4 = 0: 0:BLEF.RUN exists (looked for first, design.md "BM-2w revised" R3)
    movs r0, #0
    ldr r1, =bw_mark_name
    bl bw_mark                              @ r0 = 0: 0:BLEW.RUN exists
    cbnz r4, 2f                             @ no 0:BLEF.RUN
    cbnz r0, 1f                             @ 0:BLEF.RUN only
    movs r0, #BW_R_BOTH                     @ both markers: neither write runs
    ldr r1, =bw_result
    strb r0, [r1]
    pop {r4, pc}
1:  movs r0, #1
    bl bwf_core                             @ the whole-image write again
    pop {r4, pc}
2:  cbnz r0, 3f                             @ no marker at all
    movs r0, #1
    bl bw_core
3:  pop {r4, pc}
ENDFUNC bw_boot
    .ltorg

@ -----------------------------------------------------------------------------
@ bw_core - the write of bw_run (key code, r0 = 0) and of bw_boot (power-on, r0 = 1)
@ In       : r0 = 0 key code (link up), 1 power-on (link not started)
@ Out      : - (bw_result, bw_page; after an erase command also ble_baud_fast, bb_result, bb_ucr, bb_baud)
@ Clobbers : r0-r3, r12, flags
@ Stack    : 24 bytes (r3-r7, lr), and what the called routines use
@ RAM      : writes bw_result, bw_page and the RAM of the routines it calls
@ Context  : main only
@ Note     : key mode: refused with BW_R_BOTH while 0:BLEF.RUN exists (after the link stop; the link comes up again);
@            bw_chip_ok after bd_open (oscillator 8, flash size 7, before the card session).
@            r7 = mode, r6 = bw_page after bw_checks (bits 7:6 the pages to write).  0:BLEW.RUN created (bw_mark 1)
@            after the battery readings and before the first erase.  Page 62: bw_flash 62; then, when page 63 differs
@            too, its CC2540 RAM load and RAM tail check in a second card session (bw_session 2), 20 new battery
@            readings and the rule (bw_bat_fresh), and bw_flash 63.  A failure between the two before page 63's erase
@            command gives BW_R_SECOND.  r5 bit 0 = an erase command was sent, bit 1 = page 63's erase command was
@            sent.  D1 (bb_decide) from bw_raw when bw_raw [6] = 1 and either the result is BW_R_DONE or page 63's
@            erase command was not sent (its records unchanged since bw_raw was read); otherwise, once an erase was
@            sent, 19200 (bb_fail).  On BW_R_DONE or BW_R_EQUAL (the module equal to the file) 0:BLEW.RUN is deleted
@            (bw_mark 2); a failed delete leaves it, and the next power-on run gives BW_R_EQUAL and deletes it.
@ -----------------------------------------------------------------------------
LFUNC bw_core
    push {r3, r4, r5, r6, r7, lr}
    mov r7, r0                              @ r7 = mode
    movs r0, #0
    ldr r1, =bw_page
    strb r0, [r1]
    movs r5, #0                             @ r5 = erase commands sent (bit 0 any, bit 1 page 63)
    cbnz r7, 1f                             @ power-on: no link to stop
    movs r4, #BW_R_REFUSED
    bl bd_link_stop
    cmp r0, #0
    bne .Lbw_store                          @ page Ld shown or Bluetooth off: nothing done
    movs r4, #BW_R_BOTH
    movs r0, #0
    ldr r1, =bwf_mark_name
    bl bw_mark
    cmp r0, #0
    beq .Lbw_close                          @ a whole-image write unfinished: refused, the link up again
    b 2f
1:  movs r4, #BW_R_BATTERY
    bl bw_bat_fresh                         @ power-on: 20 readings fill the history the rule of bw_checks reads
    cmp r0, #0
    bne .Lbw_store                          @ refused: the module was not opened
2:  bl bd_open
    mov r4, r0
    cmp r0, #0
    bne .Lbw_close                          @ 2, 3 or 5
    bl bw_chip_ok                           @ oscillator (8) and 128 KB (7)
    mov r4, r0
    cmp r0, #0
    bne .Lbw_close
    movs r0, #0
    bl bw_session                           @ checks and the CC2540 RAM load
    mov r4, r0
    cmp r0, #0
    bne .Lbw_close
    movs r4, #BW_R_BATTERY
    bl bw_bat_fresh                         @ 20 new battery readings and the rule, just before the first erase
    cmp r0, #0
    bne .Lbw_close
    movs r4, #BW_R_CARD
    movs r0, #1
    ldr r1, =bw_mark_name
    bl bw_mark                              @ 0:BLEW.RUN created and found on the card
    cmp r0, #0
    bne .Lbw_close                          @ no marker: nothing erased
    ldr r0, =bw_page
    ldrb r6, [r0]                           @ r6 = the pages to write (BW_F62, BW_F63)
    tst r6, #BW_F62
    beq 3f                                  @ page 62 equal: page 63 only (its image loaded by bw_checks)
    movs r0, #BW_PG62
    bl bw_flash                             @ page 62: erase and write (MSI)
    mov r4, r0
    mov r5, r1
    cmp r0, #0
    bne .Lbw_close
    tst r6, #BW_F63
    beq 4f                                  @ page 63 equal: the read-back
    ldr r0, =BW_P63
    bl bw_note_pos                          @ bw_page bits 5:0 = 63
    movs r0, #2
    bl bw_session                           @ page 63 into the CC2540 RAM, read back, its tail checked
    movs r4, #BW_R_SECOND
    cmp r0, #0
    bne .Lbw_close
    bl bw_bat_fresh                         @ 20 new battery readings and the rule, before page 63's erase
    cmp r0, #0
    bne .Lbw_close                          @ BW_R_SECOND: page 63 not erased
3:  movs r0, #BW_PG63
    bl bw_flash                             @ page 63: erase and write (MSI)
    mov r4, r0
    cmp r1, #0
    bne 5f                                  @ page 63's erase command sent
    cmp r5, #0
    beq .Lbw_close                          @ no erase sent at all: the result of bw_flash (5 or 26)
    movs r4, #BW_R_SECOND                   @ page 62 written, page 63 not erased
    b .Lbw_close
5:  movs r5, #3                             @ page 63's erase command sent
    cmp r4, #0
    bne .Lbw_close
4:  movs r0, #1
    bl bw_session                           @ the read-back
    mov r4, r0
.Lbw_close:
    cmp r4, #BW_R_DONE
    beq 7f
    cmp r4, #BW_R_EQUAL
    bne 8f
7:  movs r0, #2
    ldr r1, =bw_mark_name
    bl bw_mark                              @ the module equals the file: 0:BLEW.RUN deleted
8:  cmp r5, #0
    beq 2f                                  @ no erase command sent: D1 as it was
    tst r5, #2
    beq 6f                                  @ page 63 not erased: its records as bw_raw holds them
    cmp r4, #BW_R_DONE
    bne 1f
6:  bl bb_ours_speed                        @ BM-1e R1 / F1: the module read again (still in debug mode)
    ldr r2, =bw_raw
    ldrb r2, [r2, #6]                       @ the six page-63 bytes read by this write
    bl bb_apply                             @ ours: its settings' speed; else the page-63 rule (D1)
    b 2f
1:  movs r0, #BB_R_WFAIL
    bl bb_fail                              @ page 63 erased and not read back equal: 19200
2:
4:  bl bd_close                             @ power cycle, RESET low until the supply is off
    cbnz r7, 3f
    bl usart2_init_pf15_high                @ key code: module on from a power-on reset, the link up at the D1 baud
    b .Lbw_store
3:  ldr r0, =GPIOD_BASE
    ldr r1, =ble_desc_usart_off
    bl brd_gpio_init                        @ power-on: PD3, PD4, PD5 analog, the state bb_probe leaves
.Lbw_store:
    ldr r0, =bw_result
    strb r4, [r0]
    pop {r3, r4, r5, r6, r7, pc}
ENDFUNC bw_core
    .ltorg

@ =============================================================================
@ Whole-image write (BM-2w): the routines below run only from bwf_run / bw_boot (header "Whole-image write")
@ =============================================================================

@ -----------------------------------------------------------------------------
@ bwf_file_open - open 0:BLEF.BIN read only in ff16_fil_a and check its size
@ In       : - (card session, f_mount done, ff16_fil_a free)
@ Out      : r0 = 0 open, 131072 bytes; BW_R_FNOFILE (f_open FR_NO_FILE / FR_NO_PATH, or another size; the file closed
@            again), BW_R_CARD (any other f_open error)
@ Clobbers : r0-r3, r12, flags
@ Stack    : 8 bytes (r4, lr), and what the FatFs calls use
@ RAM      : ff16_fil_a
@ Context  : main only
@ -----------------------------------------------------------------------------
LFUNC bwf_file_open
    push {r4, lr}
    ldr r0, =ff16_fil_a
    ldr r1, =bwf_name
    movs r2, #FA_READ
    bl fn_08021BCC                          @ f_open
    movs r4, #BW_R_FNOFILE
    cmp r0, #FR_NO_FILE
    beq 9f
    cmp r0, #FR_NO_PATH
    beq 9f
    movs r4, #BW_R_CARD
    cmp r0, #0
    bne 9f                                  @ not opened: nothing to close
    movs r4, #BW_R_FNOFILE
    ldr r0, =ff16_fil_a                     @ 131072 bytes (FIL obj.objsize, 64 bit)
    ldr r1, [r0, #OBJ_OBJSIZE]
    ldr r2, [r0, #(OBJ_OBJSIZE + 4)]
    cmp r1, #BW_FLASH
    bne 8f
    cmp r2, #0
    bne 8f
    movs r0, #0
    pop {r4, pc}
8:  ldr r0, =ff16_fil_a
    bl fn_0802224C                          @ f_close (read only: nothing written back)
9:  mov r0, r4
    pop {r4, pc}
ENDFUNC bwf_file_open
    .ltorg

@ -----------------------------------------------------------------------------
@ bwf_ref_open - open 0:BLE112.BIN (this module's 0xB3 read-out) read only in ff16_fil_b and check its size
@ In       : - (card session, f_mount done, ff16_fil_b free)
@ Out      : r0 = 0 open, 131072 bytes; BW_R_REF (FR_NO_FILE / FR_NO_PATH, or another size; closed again), BW_R_CARD
@ Clobbers : r0-r3, r12, flags
@ Stack    : 8 bytes (r4, lr), and what the FatFs calls use
@ RAM      : ff16_fil_b
@ Context  : main only
@ -----------------------------------------------------------------------------
LFUNC bwf_ref_open
    push {r4, lr}
    ldr r0, =ff16_fil_b
    ldr r1, =bw_ref_name
    movs r2, #FA_READ
    bl fn_08021BCC                          @ f_open
    movs r4, #BW_R_REF
    cmp r0, #FR_NO_FILE
    beq 9f
    cmp r0, #FR_NO_PATH
    beq 9f
    movs r4, #BW_R_CARD
    cmp r0, #0
    bne 9f
    movs r4, #BW_R_REF
    ldr r0, =ff16_fil_b
    ldr r1, [r0, #OBJ_OBJSIZE]
    ldr r2, [r0, #(OBJ_OBJSIZE + 4)]
    cmp r1, #BW_FLASH
    bne 8f
    cmp r2, #0
    bne 8f
    movs r0, #0
    pop {r4, pc}
8:  ldr r0, =ff16_fil_b
    bl fn_0802224C                          @ f_close
9:  mov r0, r4
    pop {r4, pc}
ENDFUNC bwf_ref_open
    .ltorg

@ -----------------------------------------------------------------------------
@ bwf_lock_rd - the module's 0x1FFF0..0x1FFFF (page-lock bits and DBGLOCK, SWRU191F l.3174-3186) all 0xFF
@ In       : - (debug mode)
@ Out      : r0 = 0 all 0xFF; BW_R_MLOCK or BW_R_NOANSWER
@ Clobbers : r0-r3, r12, flags
@ Stack    : 16 bytes (r4-r6, lr), and what the called routines use
@ RAM      : writes bw_c_dptr
@ Context  : main only
@ Note     : read only (MOV FMAP,#3; MOV DPTR,#0xFFF0; MOVC): bank 3 (0x18000..0x1FFFF) at CODE 0x8000, so 0x1FFF0 is
@            CODE 0xFFF0
@ -----------------------------------------------------------------------------
LFUNC bwf_lock_rd
    push {r4, r5, r6, lr}
    movs r4, #BW_R_NOANSWER
    BW_DO bb_c_fmap3, 9f
    ldr r0, =(BW_FFTAIL - 0x10000)
    bl bw_dptr
    cmp r1, #0
    bne 9f
    movs r5, #16                            @ r5 = bytes left
1:  bl bw_code_byte
    cmp r1, #0
    bne 9f
    cmp r0, #0xFF
    bne 8f
    subs r5, r5, #1
    bne 1b
    movs r4, #0
    b 9f
8:  movs r4, #BW_R_MLOCK
9:  mov r0, r4
    pop {r4, r5, r6, pc}
ENDFUNC bwf_lock_rd
    .ltorg

@ -----------------------------------------------------------------------------
@ bwf_lock_ok - the file's 0x1FFF0..0x1FFFF all 0xFF (BW_R_FFTAIL), then the module's (bwf_lock_rd)
@ In       : - (debug mode, card session, 0:BLEF.BIN open in ff16_fil_a)
@ Out      : r0 = 0 both all 0xFF; BW_R_FFTAIL, BW_R_MLOCK, BW_R_CARD or BW_R_NOANSWER
@ Clobbers : r0-r3, r12, flags
@ Stack    : 8 bytes (r4, lr), and what the called routines use
@ RAM      : writes bw_buf, bw_br, bw_c_dptr
@ Context  : main only
@ -----------------------------------------------------------------------------
LFUNC bwf_lock_ok
    push {r4, lr}
    movs r4, #BW_R_CARD
    ldr r0, =BW_FFTAIL
    bl bw_seek
    cmp r0, #0
    bne 9f
    ldr r0, =ff16_fil_a
    ldr r1, =bw_buf
    movs r2, #16
    ldr r3, =bw_br
    bl fat_f_read
    cmp r0, #0
    bne 9f
    ldr r0, =bw_br
    ldr r0, [r0]
    cmp r0, #16
    bne 9f
    movs r4, #BW_R_FFTAIL
    ldr r1, =bw_buf
    movs r2, #0
1:  ldrb r0, [r1, r2]
    cmp r0, #0xFF
    bne 9f
    adds r2, r2, #1
    cmp r2, #16
    bne 1b
    bl bwf_lock_rd                          @ the module's lock bytes
    mov r4, r0
9:  mov r0, r4
    pop {r4, pc}
ENDFUNC bwf_lock_ok
    .ltorg

@ -----------------------------------------------------------------------------
@ bwf_p63_same - page 63 of 0:BLEF.BIN (ff16_fil_a) against page 63 of 0:BLE112.BIN (ff16_fil_b), BW_HALF bytes of
@                each per step into the two halves of bw_buf (as bw_ref_same)
@ In       : - (card session, both files open)
@ Out      : r0 = 0 equal; BW_R_P63 (a byte differs) or BW_R_CARD
@ Clobbers : r0-r3, r12, flags
@ Stack    : 16 bytes (r4-r6, lr), and what the FatFs calls use
@ RAM      : writes bw_buf, bw_br; moves the file pointers of ff16_fil_a and ff16_fil_b
@ Context  : main only
@ -----------------------------------------------------------------------------
LFUNC bwf_p63_same
    push {r4, r5, r6, lr}
    movs r4, #BW_R_CARD
    ldr r0, =BW_P63
    bl bw_seek
    cmp r0, #0
    bne 9f
    ldr r0, =ff16_fil_b
    ldr r1, =BW_P63
    bl fat_f_lseek
    cmp r0, #0
    bne 9f
    ldr r5, =BW_P63                         @ r5 = file offset
1:  movs r4, #BW_R_CARD
    ldr r0, =ff16_fil_a
    ldr r1, =bw_buf
    movs r2, #BW_HALF
    ldr r3, =bw_br
    bl fat_f_read                           @ 0:BLEF.BIN into bw_buf [0..127]
    cmp r0, #0
    bne 9f
    ldr r0, =bw_br
    ldr r0, [r0]
    cmp r0, #BW_HALF
    bne 9f
    ldr r0, =ff16_fil_b
    ldr r1, =(bw_buf + BW_HALF)
    movs r2, #BW_HALF
    ldr r3, =bw_br
    bl fat_f_read                           @ 0:BLE112.BIN into bw_buf [128..255]
    cmp r0, #0
    bne 9f
    ldr r0, =bw_br
    ldr r0, [r0]
    cmp r0, #BW_HALF
    bne 9f
    movs r4, #BW_R_P63
    ldr r1, =bw_buf
    movs r2, #0
2:  ldrb r0, [r1, r2]
    adds r3, r2, #BW_HALF
    ldrb r3, [r1, r3]
    cmp r0, r3
    bne 9f                                  @ the file's page 63 is not this module's
    adds r2, r2, #1
    cmp r2, #BW_HALF
    bne 2b
    adds r5, r5, #BW_HALF
    cmp r5, #BW_FLASH
    blo 1b
    movs r4, #0
9:  mov r0, r4
    pop {r4, r5, r6, pc}
ENDFUNC bwf_p63_same
    .ltorg

@ -----------------------------------------------------------------------------
@ bwf_page_rd - one module page read through debug against a source page
@ In       : r0 = page (0..63), r1 = source: 0 the page of 0:BLEF.BIN (ff16_fil_a), 1 the page-0 halt image
@            (bw_fill_halt); debug mode, card session, 0:BLEF.BIN open
@ Out      : r0 = 0 equal; BW_R_PAGE (bw_page bits 5:0 = the page), BW_R_CARD or BW_R_NOANSWER
@ Clobbers : r0-r3, r12, flags
@ Stack    : 24 bytes (r3-r7, lr), and what the called routines use
@ RAM      : writes bw_buf, bw_br, bw_c_fmap, bw_c_dptr, bw_page bits 5:0 (on a difference)
@ Context  : main only
@ Note     : read only (MOV FMAP, MOV DPTR, CLR A, MOVC, INC DPTR): pages 0..15 at CODE page x 2048 (bank 0, the common
@            area, as bw_verify reads bank 0); pages 16..63 with FMAP = page / 16 and CODE 0x8000 + (page mod 16) x 2048
@            (SWRU191F l.1864); no FCTL access
@ -----------------------------------------------------------------------------
LFUNC bwf_page_rd
    push {r3, r4, r5, r6, r7, lr}
    mov r6, r0                              @ r6 = page
    mov r7, r1                              @ r7 = source
    movs r4, #BW_R_CARD
    cmp r7, #1
    beq 1f                                  @ the halt image: no file position
    lsls r1, r6, #11
    ldr r0, =ff16_fil_a
    bl fat_f_lseek                          @ the source file to the page
    cmp r0, #0
    bne .Lbp_ret
1:  movs r4, #BW_R_NOANSWER
    cmp r6, #16
    blo 3f                                  @ bank 0: the common area
    ldr r0, =bw_c_fmap
    ldr r1, =(0x9F750004 | (BW_C_INSTR3 << 8))  @ 4, BW_C_INSTR3, 0x75, 0x9F: MOV FMAP,#bank (as bw_verify)
    str r1, [r0]
    lsrs r1, r6, #4
    strb r1, [r0, #4]                       @ bank = page / 16
    movs r1, #1
    bl brd_cc_cmd
    cmp r1, #0
    bne .Lbp_ret
    and r0, r6, #15
    lsls r0, r0, #11
    add r0, r0, #0x8000                     @ CODE 0x8000 + (page mod 16) x 2048
    b 4f
3:  lsls r0, r6, #11                        @ CODE page x 2048
4:  bl bw_dptr
    cmp r1, #0
    bne .Lbp_ret
    movs r5, #0                             @ r5 = index 0..2047
5:  ands r0, r5, #(BW_CHUNK - 1)
    bne 6f
    cmp r7, #1
    bne 7f
    mov r0, r5
    bl bw_fill_halt                         @ the next 256 bytes of the halt image
    b 6f
7:  movs r4, #BW_R_CARD
    bl bw_read_chunk                        @ the next 256 bytes of 0:BLEF.BIN
    cmp r0, #0
    bne .Lbp_ret
    movs r4, #BW_R_NOANSWER
6:  bl bw_code_byte                         @ r0 = the module's byte
    cmp r1, #0
    bne .Lbp_ret
    and r1, r5, #(BW_CHUNK - 1)
    ldr r2, =bw_buf
    ldrb r1, [r2, r1]
    cmp r0, r1
    bne .Lbp_diff
    adds r5, r5, #1
    cmp r5, #BW_PAGE
    bne 5b
    movs r4, #0
    b .Lbp_ret
.Lbp_diff:
    movs r4, #BW_R_PAGE
    lsls r0, r6, #11
    add r0, r0, r5
    bl bw_note_pos
.Lbp_ret:
    mov r0, r4
    pop {r3, r4, r5, r6, r7, pc}
ENDFUNC bwf_page_rd
    .ltorg

@ -----------------------------------------------------------------------------
@ bwf_session - one card session of the whole-image write (design.md "BM-2w revised" R13, R16, R17)
@ In       : r0 = mode: 3 load page r1 into the CC2540 RAM and read back (bw_load; source bw_src); 4 read module page
@            r1 back against the source (bwf_page_rd: bw_src 0 the file, 1 the halt image); 5 the checks before
@            anything is erased; 6 the end compare; r1 = page (modes 3, 4); debug mode
@ Out      : r0 = mode 3: 0 or the result of bw_load (4, 5, 17, 18) or of bwf_file_open (31, 4);
@            mode 4: 0, BW_R_PAGE, BW_R_UNVERIFIED (card error, no answer, or 0:BLEF.BIN gone or changed: 31);
@            mode 5: 0 (a difference: the write goes on), BW_R_WEQUAL, 31, 27, 10, 35, 29, 4 or 5;
@            mode 6: BW_R_WDONE, BW_R_PAGE (bw_page bits 5:0 = the first page that differs), BW_R_UNVERIFIED
@ Clobbers : r0-r3, r12, flags
@ Stack    : 24 bytes (r3-r7, lr), and what the called routines use
@ RAM      : as the called routines; the FatFs objects ff16_fatfs, ff16_fil_a (0:BLEF.BIN), in mode 5 ff16_fil_b
@            (0:BLE112.BIN), closed before the card goes off (one user at a time, ff16/ff16_api.s)
@ Context  : main only
@ Note     : as bw_session: card clock, card bring-up with 10 tries, f_mount and its result, the files, the work,
@            f_close, card off, run clock.  Mode 5 order: bwf_file_open (31), bwf_ref_open (27), bwf_lock_ok (10,
@            35), bwf_p63_same (29), the module's page 63 against the file (bwf_page_rd: a difference is 29), the
@            whole module against the file (bw_verify 2: equal 34, BW_R_VERIFY = go on).  Modes 4 and 6 run after an
@            erase, so a card error, no answer or 31 there is BW_R_UNVERIFIED (25), as bw_session mode 1 maps them.
@ -----------------------------------------------------------------------------
LFUNC bwf_session
    push {r3, r4, r5, r6, r7, lr}
    mov r5, r0                              @ r5 = mode
    mov r6, r1                              @ r6 = page
    movs r7, #0                             @ r7 = files open: bit 0 ff16_fil_a, bit 1 ff16_fil_b
    movs r4, #BW_R_CARD
    movs r0, #1
    bl sys_clock_select                     @ card clock
    movs r0, #10
    bl fn_0801F84C                          @ card bring-up, 10 tries
    cmp r0, #0
    bne .Lbs_off
    ldr r1, =ff16_fatfs
    movs r0, #0
    bl fn_08021B80                          @ f_mount(0, fs)
    cmp r0, #0
    bne .Lbs_off
    bl bwf_file_open                        @ 0:BLEF.BIN
    mov r4, r0
    cmp r0, #0
    bne .Lbs_off
    movs r7, #1
    cmp r5, #3
    bne 1f
    lsls r0, r6, #11
    bl bw_load                              @ mode 3: the page into the CC2540 RAM and read back
    mov r4, r0
    b .Lbs_close
1:  cmp r5, #4
    bne 2f
    ldr r1, =bw_src
    ldrb r1, [r1]                           @ 0 the file, 1 the halt image
    mov r0, r6
    bl bwf_page_rd                          @ mode 4: the module's page against it
    mov r4, r0
    b .Lbs_close
2:  cmp r5, #6
    bne 3f
    movs r0, #2
    bl bw_verify                            @ mode 6: the whole module against the file, no difference allowed
    mov r4, r0
    b .Lbs_close
3:  bl bwf_ref_open                         @ mode 5: 0:BLE112.BIN
    mov r4, r0
    cmp r0, #0
    bne .Lbs_close
    movs r7, #3
    bl bwf_lock_ok                          @ 10, 35
    mov r4, r0
    cmp r0, #0
    bne .Lbs_close
    bl bwf_p63_same                         @ 29: the file's page 63 is this module's read-out
    mov r4, r0
    cmp r0, #0
    bne .Lbs_close
    movs r0, #BW_PG63
    movs r1, #0
    bl bwf_page_rd                          @ the module's page 63 against the file
    mov r4, r0
    cmp r0, #BW_R_PAGE
    it eq
    moveq r4, #BW_R_P63
    cmp r4, #0
    bne .Lbs_close
    movs r0, #2
    bl bw_verify                            @ the whole module against the file
    mov r4, r0
    cmp r0, #0
    it eq
    moveq r4, #BW_R_WEQUAL                  @ already equal: nothing to write
    cmp r0, #BW_R_VERIFY
    it eq
    moveq r4, #0                            @ a difference: the write goes on
.Lbs_close:
    tst r7, #1
    beq 4f
    ldr r0, =ff16_fil_a
    bl fn_0802224C                          @ f_close (read only)
4:  tst r7, #2
    beq .Lbs_off
    ldr r0, =ff16_fil_b
    bl fn_0802224C                          @ f_close (read only)
.Lbs_off:
    bl fn_08022932                          @ card off
    movs r0, #0
    bl sys_clock_select                     @ run clock
    cmp r5, #4
    beq 5f
    cmp r5, #6
    bne 6f
    cmp r4, #0                              @ mode 6: equal = written and read back
    it eq
    moveq r4, #BW_R_WDONE
    cmp r4, #BW_R_VERIFY
    it eq
    moveq r4, #BW_R_PAGE                    @ the first difference (bw_note_pos wrote its page)
5:  cmp r4, #BW_R_CARD                      @ modes 4 and 6: after an erase
    it eq
    moveq r4, #BW_R_UNVERIFIED
    cmp r4, #BW_R_NOANSWER
    it eq
    moveq r4, #BW_R_UNVERIFIED
    cmp r4, #BW_R_FNOFILE                   @ the file gone or changed (card swapped) after an erase
    it eq
    moveq r4, #BW_R_UNVERIFIED
6:  mov r0, r4
    pop {r3, r4, r5, r6, r7, pc}
ENDFUNC bwf_session
    .ltorg

@ -----------------------------------------------------------------------------
@ bwf_flash_pg - the only caller of bw_flash in whole mode: a page above BWF_LAST is refused before any command
@ In       : r0 = page
@ Out      : as bw_flash; BW_R_GUARD with r1 = 0 (nothing sent) for a page above BWF_LAST
@ Clobbers : as bw_flash
@ Stack    : as bw_flash (tail branch)
@ RAM      : as bw_flash
@ Context  : main only, MSI only
@ -----------------------------------------------------------------------------
LFUNC bwf_flash_pg
    cmp r0, #BWF_LAST
    bls bw_flash                            @ pages 0..62
    movs r0, #BW_R_GUARD
    movs r1, #0
    bx lr
ENDFUNC bwf_flash_pg

@ -----------------------------------------------------------------------------
@ bwf_one - one page of the whole-image write: load (bwf_session 3), erase and write (bwf_flash_pg), read back
@           (bwf_session 4); source bw_src (1: the halt image for page 0 in step 1)
@ In       : r0 = page (0..BWF_LAST); debug mode, bw_dma_prep done
@ Out      : r0 = 0 written and read back equal, else the first failing result; r1 = 1 once the erase command of
@            this page was sent, else 0
@ Clobbers : r0-r3, r12, flags
@ Stack    : 16 bytes (r4-r6, lr), and what the called routines use
@ RAM      : as the called routines
@ Context  : main only
@ -----------------------------------------------------------------------------
LFUNC bwf_one
    push {r4, r5, r6, lr}
    mov r6, r0                              @ r6 = page
    movs r5, #0                             @ r5 = erase command sent
    movs r0, #3
    mov r1, r6
    bl bwf_session                          @ the page into the CC2540 RAM, read back
    mov r4, r0
    cmp r0, #0
    bne 9f
    mov r0, r6
    bl bwf_flash_pg                         @ erase and write
    mov r4, r0
    mov r5, r1
    cmp r0, #0
    bne 9f
    movs r0, #4
    mov r1, r6
    bl bwf_session                          @ the module's page read back
    mov r4, r0
9:  mov r0, r4
    mov r1, r5
    pop {r4, r5, r6, pc}
ENDFUNC bwf_one
    .ltorg

@ -----------------------------------------------------------------------------
@ bwf_run - BM-2w: the whole-image write from 0:BLEF.BIN (key code 0xBC)
@ In       : -
@ Out      : - (bw_result, bw_page; D1 state)
@ Clobbers : r0-r3, r12, flags
@ Stack    : what bwf_core uses (tail branch)
@ RAM      : as bwf_core
@ Context  : main only (ble/commands.s key code dispatch)
@ -----------------------------------------------------------------------------
FUNC bwf_run
    movs r0, #0
    b bwf_core
ENDFUNC bwf_run

@ -----------------------------------------------------------------------------
@ bw_marker_any - whether a write marker (0:BLEF.RUN or 0:BLEW.RUN) is on the card (for ble/bledump.s bd_run, design.md
@                 "BM-2w revised" R18: the read-out must not overwrite 0:BLE112.BIN while a write is unfinished)
@ In       : - (the link stopped; run clock)
@ Out      : r0 = 0 both markers absent (bw_mark 1 for each), 1 otherwise: a marker found, or the card, the mount or
@            f_stat failed (bw_mark 2), so the card did not show that no marker is there
@ Clobbers : r0-r3, r12, flags
@ Stack    : 8 bytes (r4, lr), and what bw_mark uses
@ RAM      : as bw_mark
@ Context  : main only
@ -----------------------------------------------------------------------------
FUNC bw_marker_any
    push {r4, lr}
    movs r0, #0
    ldr r1, =bwf_mark_name
    bl bw_mark
    mov r4, r0                              @ 1: no 0:BLEF.RUN
    movs r0, #0
    ldr r1, =bw_mark_name
    bl bw_mark                              @ 1: no 0:BLEW.RUN
    cmp r0, #1
    bne 1f
    cmp r4, #1
    bne 1f
    movs r0, #0                             @ both absent
    pop {r4, pc}
1:  movs r0, #1
    pop {r4, pc}
ENDFUNC bw_marker_any
    .ltorg

@ -----------------------------------------------------------------------------
@ bwf_core - the whole-image write of bwf_run (key code, r0 = 0) and of bw_boot (power-on, r0 = 1)
@ In       : r0 = 0 key code (link up), 1 power-on (link not started)
@ Out      : - (bw_result, bw_page; D1 state after an erase command or on 32 / 34)
@ Clobbers : r0-r3, r12, flags
@ Stack    : 24 bytes (r3-r7, lr), and what the called routines use
@ RAM      : writes bw_result, bw_page, bw_src, bwf_active and the RAM of the routines it calls
@ Context  : main only
@ Note     : order and results in the header "Whole-image write".  r7 = mode, r6 = page, r5 = 1 once an erase command
@            was sent, r4 = result.  Ending: 32 or 34 -> 0:BLEF.RUN deleted (its return ignored, as bw_core) and D1
@            from bw_raw when the last whole read set bw_raw [6]; an erase sent and no 32 -> D1 19200 (bb_fail 9,
@            design.md "BM-2w revised" R10: deliberate, bw_core would use bb_decide); bd_close; key mode with 32, 34 or
@            no erase sent -> usart2_init_pf15_high (link up); otherwise PD3..PD5 analog and the module unpowered (an
@            erase sent and not read back equal: the module stays off until the next run).
@ -----------------------------------------------------------------------------
LFUNC bwf_core
    push {r3, r4, r5, r6, r7, lr}
    mov r7, r0                              @ r7 = mode
    ldr r1, =bd_result
    ldrb r2, [r1, #1]
    adds r2, r2, #1
    strb r2, [r1, #1]                       @ BM-1e C5': bd_runs (STATUS 120 high byte) + 1 (0xBC and bw_boot)
    movs r0, #0
    ldr r1, =bw_page
    strb r0, [r1]
    ldr r1, =bw_src
    strb r0, [r1]
    movs r0, #1
    ldr r1, =bwf_active
    strb r0, [r1]                           @ bw_faddr_chk: whole-mode guards on
    movs r5, #0
    cbnz r7, 1f                             @ power-on: no link to stop
    movs r4, #BW_R_REFUSED
    bl bd_link_stop
    cmp r0, #0
    bne .Lbf_store                          @ page Ld shown or Bluetooth off: nothing done
    movs r4, #BW_R_BOTH
    movs r0, #0
    ldr r1, =bw_mark_name
    bl bw_mark
    cmp r0, #0
    beq .Lbf_close                          @ a page 62 / 63 write unfinished: refused, the link up again
    b 2f
1:  movs r4, #BW_R_BATTERY
    bl bw_bat_fresh                         @ power-on: 20 readings fill the history of the battery rule
    cmp r0, #0
    bne .Lbf_store                          @ refused: the module was not opened
2:  bl bd_open
    mov r4, r0
    cmp r0, #0
    bne .Lbf_close                          @ 2, 3 or 5
    bl bw_chip_ok                           @ 8, 7
    mov r4, r0
    cmp r0, #0
    bne .Lbf_close
    movs r0, #5
    bl bwf_session                          @ the checks: 31, 27, 10, 35, 29, 34, 4, 5
    mov r4, r0
    movs r0, #0
    ldr r1, =bw_page
    strb r0, [r1]                           @ the checks' difference position cleared (no page shown before step 1)
    cmp r4, #0
    bne .Lbf_close
    bl bw_dma_prep                          @ 15, 16, 5
    mov r4, r0
    cmp r0, #0
    bne .Lbf_close
    movs r4, #BW_R_BATTERY
    bl bw_bat_fresh                         @ 20 new battery readings and the rule, before the first erase
    cmp r0, #0
    bne .Lbf_close
    movs r4, #BW_R_CARD
    movs r0, #1
    ldr r1, =bwf_mark_name
    bl bw_mark                              @ 0:BLEF.RUN created and found
    cmp r0, #0
    bne .Lbf_close                          @ no marker: nothing erased
    movs r0, #BW_F62
    ldr r1, =bw_page
    strb r0, [r1]                           @ bit 6: bits 5:0 hold a page from here on
    movs r0, #1
    ldr r1, =bw_src
    strb r0, [r1]                           @ step 1: page 0 with the halt image
    movs r0, #0
    bl bwf_one
    orr r5, r5, r1
    mov r4, r0
    cmp r0, #0
    bne .Lbf_close
    movs r0, #0
    ldr r1, =bw_src
    strb r0, [r1]                           @ steps 2 and 3: the file
    movs r6, #1                             @ step 2: pages 1..BWF_LAST
3:  tst r6, #7
    bne 4f
    movs r4, #BW_R_BATTERY
    bl bw_bat_fresh                         @ before pages 8, 16, .. 56
    cmp r0, #0
    bne .Lbf_close
4:  mov r0, r6
    bl bwf_one
    orr r5, r5, r1
    mov r4, r0
    cmp r0, #0
    bne .Lbf_close
    adds r6, r6, #1
    cmp r6, #(BWF_LAST + 1)
    bne 3b
    movs r4, #BW_R_BATTERY
    bl bw_bat_fresh                         @ step 3: before page 0
    cmp r0, #0
    bne .Lbf_close
    movs r0, #0
    bl bwf_one                              @ page 0 from the file
    orr r5, r5, r1
    mov r4, r0
    cmp r0, #0
    bne .Lbf_close
    movs r0, #6
    bl bwf_session                          @ the end compare: 32, 30, 25
    mov r4, r0
.Lbf_close:
    cmp r4, #BW_R_WDONE
    beq 7f
    cmp r4, #BW_R_WEQUAL
    bne 8f
7:  movs r0, #2
    ldr r1, =bwf_mark_name
    bl bw_mark                              @ 0:BLEF.RUN deleted (return ignored: none exists after a key-mode 34)
    bl bb_ours_speed                        @ BM-1e R1 / F1: the written module read again (still in debug mode)
    ldr r2, =bw_raw
    ldrb r2, [r2, #6]                       @ the six page-63 bytes read by this write
    bl bb_apply                             @ ours: its settings' speed; an original image: page 63's (D1)
    b 5f
8:  cbz r5, 5f                              @ no erase command sent: D1 as it was
    movs r0, #BB_R_WFAIL
    bl bb_fail                              @ 19200
5:
4:  bl bd_close                             @ RESET low until the supply is off
    cmp r4, #BW_R_WDONE
    beq 1f
    cmp r4, #BW_R_WEQUAL
    beq 1f
    cbnz r5, 3f                             @ an erase sent and not read back equal: the module stays off
1:  cbnz r7, 3f                             @ power-on: the link is started later by the main loop
    bl usart2_init_pf15_high                @ key code: module on from a power-on reset, the link up at the D1 baud
    b .Lbf_store
3:  ldr r0, =GPIOD_BASE
    ldr r1, =ble_desc_usart_off
    bl brd_gpio_init                        @ PD3, PD4, PD5 analog: the state of a stopped link
.Lbf_store:
    ldr r0, =bw_result
    strb r4, [r0]
    movs r0, #0
    ldr r1, =bwf_active
    strb r0, [r1]
    ldr r1, =bw_src
    strb r0, [r1]
    pop {r3, r4, r5, r6, r7, pc}
ENDFUNC bwf_core
    .ltorg

.endif

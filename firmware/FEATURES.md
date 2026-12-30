# Features of the replacement firmware: user interface, storage, constraints

Status: sections 2.1 to 2.16 (with 2.10a), 2.18 and 2.19 are implemented in the production image (the heading of each names its
IMP number or release; of 2.11, the companion, stages 1 to 7 are implemented on the branch `companion`); section 2.17 is a
design for the production image and is not in the tree as code. The EEPROM bytes of section 3 are approved (owner, 2026-11-02);
each is added to `EEPROM_MAP.md` 4.1 and `nvm_allow` only with the code that uses it. Citations: `KS` = `analysis/keys_setup.md`, `EMAP` =
`EEPROM_MAP.md`, `LCD` = `analysis/lcd_map.md`, `ARS` = `analysis/autorange_and_scheduler.md`, `DES` = `DESIGN.md`.

## 1. Rules that hold for every feature

### 1.1 Production image only

The features are part of the fast build only (branch `main`). The like-v2.05 build (branch `like-v2.05`, `make
LOOP_V205=1` there) contains none of them: it never reads or writes the port-only EEPROM bytes and its `nvm_allow` table
does not allow them (EMAP 4.1). Until 2026-11-04 both builds came from the same sources, with every feature inside
`.if LOOP_V205 == 0`; since then each build has its own branch.

### 1.2 Keys

Only the 8 keys and the dial exist (KS 1). Every v2.05 key function of KS 2.2, 3 and 4 stays as it is. The one key
action that v2.05 neither performs nor refuses is the long press of HOLD (KS 2.1: `FUN_08016B4C` does not accept 0x20,
"holding HOLD 50 ticks does nothing, and the short press is lost"); the limit test (2.1) is the only feature that uses it. All other new behaviour is reached through SETUP pages, which use
only the keys SETUP, REL and PEAK in the way v2.05's pages do:

| Action | Keys (as v2.05, KS 4) |
|---|---|
| next page | SETUP short (no previous-page key; the list wraps) |
| start edit | SETUP long on an editable page (refusal beep on a page that is not editable, while logging, or in MEM view) |
| change the value | REL = up, PEAK = down (auto-repeat as KS 2.1) |
| save | SETUP long again (long beep; the EEPROM write goes through NVM, `nvm_arm` + SETTINGS class) |
| leave without saving | SETUP short (value stays changed in RAM until power-off, as v2.05's pages 0, 2, 3), or the edit timeout of about 2 minutes, which re-reads the stored value (`fn_0800D190`, extended per page) |
| digit pages (ID in v2.05) | SETUP short moves the digit cursor 4, 3, 2, 1, 0, 4 while editing (KS 4, item 8) |

No power-on key combination is used by any new feature. KS 3 shows that the window combinations are the calibration
and backup paths; a new combination there would sit next to a path that erases or restores calibration data, so the
settings are reached only after the window has closed.  Since IMP-58 (2.32) those paths need two keys held at power-on
(MODE + REL calibration mode, MEM + PEAK then REL/PEAK then MODE cal.bin, MODE + SETUP date editing, RANGE + MIN/MAX all
segments) instead of v2.05's single keys.

### 1.3 SETUP pages

The page list of v2.05 (items 0..9 for all modes, 10..12 for some modes, 100 for MEM view/logging, KS 4) is unchanged. Port
pages are appended behind the last v2.05 page of every mode: the wrap of `fn_08015410` to item 0 lands on the first port page
that applies, the last page of the chain goes to item 0 (`fn_08015410` in `src/set/setup.s`; the chain is in section 4). The item byte 0x20008037
is read by other modules only for equality with 1, 7, 10, 11, 12 and 100 (DES 6.24), so new item numbers are harmless
there (the numbers in use are in section 4); the BLE packet carries zeros in its sub-display field for them, as for items 3, 4, 8 and 9 (`ble/packet.s`).
Each page is drawn on the sub display (five characters) by `lcd_draw_5char(1, ...)` like `FUN_08018460` and `FUN_080184D4`.
Pages with a number that needs a sign and five digits (limits, standard deviation) draw a label on the sub display and
the value on the main display, which has the sign, the decimal point and the unit annunciators of the present range
(precedent for suppressing the main refresh: the MEM view, DES 3.5 step 3).

### 1.4 What the display can show

Ten 7-segment positions: sub 0..4, main 5..9 (LCD 2). The font (`FUN_0801AFFC`, LCD 2) has '0'..'9', 'A'..'Z', 'a'..'z',
' ', '-', '='; no other character is drawn. Shapes used in this document: b d h n o r t u c (lower case), A C E F H I
L P S (S looks like 5) U and 'O' (looks like 0), G looks like 9 and M like 8 (not used). Existing annunciators that the
features reuse: REL (w0b0), MIN, MAX, AVG, HOLD, A-, MEM, BT, Apo, battery, Sub% (w0b17, the % element that DUTY lights),
sub V/A/m/dB/k/Hz/Ohm units, sub minus (w4b29), main minus (w3b7) (LCD 4). No PASS/FAIL or unit-minute element exists, so
verdicts and units are written as text.

### 1.5 EEPROM

Only bytes that v2.05 never accesses (EMAP 4, the list "Every byte inside 0x000..0x4FF that no v2.05 routine other than
calbin_save / calbin_load reads or writes") and only in 4-byte words that hold no calibration, serial, date or marker byte,
because a byte write rewrites its whole word (EMAP 1): the words 0x00C..0x00F, 0x010..0x013 and 0x014..0x017 hold settings
only (rotary memory, unit, DIODE flag, continuity code, APO), and 0x020..0x023, 0x028..0x02B and 0x02C..0x02F held nothing
before the features of section 3 took their bytes (all twelve are used now).
Rules for every byte:

- all-zero is v2.05 behaviour: a blank byte, a byte restored from a v2.05 `cal.bin` (the supplied backup is 0x00 at all of
  them, EMAP 4), or an invalid value reads as the default, and the invalid value is left in the EEPROM as found;
- v2.05 flashed back ignores the bytes (it never reads them), and a v2.05 `calbin_load` of a port backup writes the file's
  values into them without ever reading them;
- inside the `cal.bin` range 0x000..0x4AF: `calbin_save` stores them in the file, `calbin_load` restores them (RESTORE
  class); restoring a backup made by v2.05 therefore resets every port setting to its default;
- writes only through NVM with arming (`set_nvm_store`), class SETTINGS, one byte per call, MSB first for the two s32 limits;
  the table of allowed bytes is generated from EMAP 4.1, so a byte that is not listed there cannot be written.

### 1.6 HY3131

No feature sends the HY3131 anything. All of them work on values the existing chain has produced (display counts
0x20007D64, the mean, the flags) or on the host links, so the whitelist of DES 4.1 (the 47 (row, INTE) pairs and the six
frame shapes of v2.05) is untouched and `check_hy.py` needs no change. The two features that change how fast values appear
(2.4, 2.5) change the display-side mean length and the frame period only, never a configuration row (the rows may not be
changed, ARS 7: "r5/r6 are row-bound ... those rows may not change").

## 2. The features

### 2.1 Limit test (pass/fail) (implemented, IMP-20; verified working on a meter)

- Where: SETUP pages `Lt` (item 27), `Lo` (28), `HI` (29) after `CL`, and the verdict page (36) while the test is on.
- Keys (decisions 2026-11-02: limits captured from the reading, not typed; RAM only): `Lt`: long SETUP, REL or PEAK
  switches the test on or off, long SETUP ends the edit and shows the verdict page. `Lo` / `HI`: long SETUP, REL or PEAK
  captures the displayed value, long SETUP ends the edit. Switching on is refused (refusal beep) unless both limits were
  captured in the present mode and range; Lo above HI is swapped. HOLD keeps its v2.05 meaning (no HOLD long action: HOLD
  is not a long-press key in v2.05, KS 2.2).
- What is shown: `LtOn ` / `LtOFF`; `Lo---` / `HI---` before a capture, then the label and the value (digits and decimal
  point of its range) alternating every 0.5 s; verdict `PASS `, `HI   ` (above HI), `Lo   ` (below Lo), an overload by
  its sign; `-----` before the first verdict.
- Behaviour: the verdict compares the displayed value 0x20007D64 (after REL and smoothing) for every new result; leaving
  PASS gives the refusal pattern, returning to PASS the accept beep (both through the buzzer setting). While the test is on
  the range is frozen as MIN/MAX freezes it and RANGE short and long are refused; a mode change ends the test (the range
  setting is restored). A capture in another mode or range binds both limits to it (the other is captured again).
- Storage: none (RAM only; off and no limits after power-on and STOP wake).
- Constraints: counts are limited to -99999..99999 by the display. Logging with trigger "limits" (2.6) uses the same
  verdict.

### 2.2 Selectable dBm reference (implemented, IMP-08; verified working on a meter)

- Where: the existing ACV page 11 (the dBm value; KS 4 "dBm = 10 log10(x^2 / 0.6)"), which becomes editable. No new item.
- Keys: long SETUP on the page starts the edit (v2.05 refuses it there), REL/PEAK step the reference, long SETUP saves.
- What is shown: normally the dB value as in v2.05 with the sub units dB and m (dBm) or dB only (dBV). During the edit the page
  shows the reference as text: `r 600`, `r  50`, `r  75`, `r dbV` (r, a blank, the load in ohm; V is drawn like U) in the order
  600, 50, 75, dBV; the value returns after the save. For dBV the sub units show dB alone: the V element of the sub unit row
  sits below dB, not beside it (element boxes of `emulator/ui/assets/lcd`), so it is not lit.
- Storage: one byte 0x011: 0 = 600 ohm (v2.05: the constant 0.6, `0x0800A7C6`..`0x0800A7E8`), 1 = 50 ohm (0.05), 2 = 75 ohm
  (0.075), 3 = dBV (1.0); any other value reads as 0. Blank = v2.05 behaviour.
- Constraints: display-side arithmetic only (the constant of the dBm formula). The BLE packet keeps its sub-mode byte 0xB4
  for this page (`analysis/ble_packet.md` 4), so other Bluetooth apps label all four references "dBm"; for dBV that label is
  wrong. OF-46 (zero reading, five dashes) stays as fixed.

### 2.3 REL in percent (implemented, IMP-11; verified working on a meter)

- Where: SETUP page `rEL`, item 22, after `Ld` (after `Fr` with the two-part bootloader) in every mode; REL short and REL long keep their v2.05 meaning in every mode.
- Keys: the edit keys of 1.2 on the page (REL or PEAK switches between the two values); no new key action.
- What is shown: page `rEL-d` (difference, v2.05) or `rEL-P` (percent). With percent selected the main display shows
  (x - ref) / ref * 100 whenever v2.05 shows the REL sign (REL on, 0x20007FE1 = 0, 0x20007FE4 = 0): 0.001 % resolution
  below 100 %, then 0.01, 0.1 and 1 % up to 99999 %, each rounded half away from zero once from the exact quotient; above
  99999 % ` OFL ` (the OL flag is not set); a zero reference `-----`. The unit and prefix signs of the reading are off and
  the % sign (Sub%, the sign of DUTY) is on; when the view ends every sign of the mode is redrawn. The reference is the base
  REL captured from its first result, as in v2.05 (`fn_0800E594`, RAM 0x20007DA8).
- Storage: bit 0 of the byte 0x020 (0 = difference, v2.05); the other bits of the byte are written back as loaded, an
  erased byte reads as 0.
- Constraints: display-side only; logging, BLE (0x20007D70 keeps the REL value in counts) and MIN/MAX keep using the value
  that is not scaled. Modes where REL is vetoed in v2.05 (flag 0x20008048, KS 2.2) stay vetoed. Code: `ui/relpct.s`
  (view, draw, sign mask applied at every full commit), `set/relp.s` (page).

### 2.4 Faster display response (implemented, IMP-12; verified working on a meter)

- Where: SETUP page `dSP`, item 24, in every mode, after `rEL` (after `tc` in TEMP); in BEEP, DCmA, OHM and CAP `bH`, `LP`, `Pt`
  or `HUnt` follows, otherwise `CL`.
- Keys: the edit keys of 1.2 (REL or PEAK switches between the two levels).
- What is shown: `dSP 1` (as v2.05) or `dSP 2` (fast).
- Meaning (owner decision, 2026-11-02: less smoothing, not shorter means): every displayed value is the thresholded mean of
  the last N means (`fn_0800B754`, `fn_08008344` and the OF-28 blocks); a step larger than the threshold restarts the
  filter at once, a smaller change takes up to N means. Level 2 uses a quarter of every depth, at least 1 (10 -> 2,
  20 -> 5, 5 -> 1, 2 -> 1); thresholds unchanged. The mean lengths, so the update rate of the digits (since IMP-66:
  DCV 206 ms, DCmV range 0 and TEMP 608 ms, DCmV range 1 200 ms (since F-1.53, GitHub issue 50; 63 ms before), Ohm 105..154 ms (ranges 5 and 6 about 400 ms), currents and DIODE 159 ms,
  BEEP 102 ms, ACV and ACmV 100 ms in the production build), auto-ranging, the settle counts and the HY3131 rows are not
  changed by the display level. Shorter means were not taken: auto-ranging (`ar_apply`, M = 16), the settle counts, the AC+DC
  and burden dwell and the Ohm range-change skip all count means.
- Effect measured in the emulator: a 15-count step in ACV (threshold 20, depth 10) settles in 0.96 s at level 1 and 0.24 s
  at level 2. Noise: ACV 1 V, DCmV 10 mV and OHM 1 kohm stay steady at both levels; TEMP 100 degC is steady at level 1 and
  toggles its last digit (99.9 / 100.0, spread 0.4 counts) at level 2. A meter's noise can differ from the emulator's model;
  MIN/MAX follows the displayed value and sees the same noise.
- Storage: one byte 0x013 (0 = level 1). Any other value reads as 0.
- Constraints: no HY3131 write; the depth change needs no filter reset (`func/smooth.s` header). FREQ, PULSE, DUTY have no
  smoothing; CAP uses its own depth (10), which level 2 also reduces.

### 2.5 Faster Bluetooth streaming (implemented, IMP-09; verified working on a meter)

- Where: SETUP page `bt`, item 21, after `bL` (the BT annunciator and the PEAK long press that switch the transfer on and off are unchanged, KS 2.2).
- Keys: the edit keys of 1.2.
- What is shown: the number of frames per second: `bt  2` (as v2.05), `bt  4`, `bt 10`, `bt 20`.
- Meaning: v2.05 starts a 19-byte frame every 50 TIM2 ticks (0.501 s) and builds it 10 ticks before (`analysis/ble_packet.md`
  2). USART2 runs at 19200 baud, 8N1: a frame takes 19 x 10 / 19200 = 9.9 ms, about one tick. The same 50-tick counter also
  makes the 500 ms flag, the blink phases and the jack-warning beep, so the faster rates run on their own counter
  (`ble/rate.s`): periods 25, 10 and 5 ticks with the build requested 10, 5 and 2 ticks before the start; 2 per second keeps
  the v2.05 counter. The port's transmit side (OF-10) sends only complete frames and skips a start that finds none, so the
  rate is a maximum and a frame is never torn; command echoes keep their queue between frames. Frame format, checksum and
  sub-display content are unchanged.
- Storage: one byte 0x015 (0 = 2 per second). Any other value reads as 0.
- Verified working on a meter: 20 frames per second with EEVblog's own app on an iPhone.
- Constraints: the link is raw serial through the module on USART2; the option is a setting, default v2.05.

### 2.6 Smarter SD logging (implemented, IMP-21; verified working on a meter)

- Where: SETUP pages `tr` (item 30, after the limit pages) and `Ch` (item 31, with `tr-Ch` only); the existing page 9
  `In nnn` (interval) keeps its meaning. Logging is started and stopped as in v2.05 (MEM long, MEM+HOLD long).
- What is shown: `tr-In` (a record every interval, v2.05), `tr-Ch` (a record when the displayed reading has moved by at
  least the threshold since the last record, tested once per second; with an interval above 0 also every interval),
  `tr-Lt` (a record at every change of the limit verdict of 2.1; with an interval above 0 also every interval while the
  verdict is not PASS). With `tr-Ch` and `tr-Lt` an interval of 0 means the trigger only (v2.05's 5-per-second path of
  interval 0 is for `tr-In`). Page `Ch`: `Ch` and the threshold 1..255 counts. The first record of a `tr-Ch` session is
  taken at the first second. The change is measured against the value of the last record; a record taken while a step
  settles holds a partly settled mean, and the next record comes when the reading has moved the threshold from it.
- How: the trigger only sets v2.05's record request 0x20007FE2 (sys_main step 9; `log/trigger.s`); the record format, CSV
  header and file naming are v2.05's, byte for byte (mem_logging_sd with noise off identical to v2.05).
- MIN/MAX with timestamps (implemented): (a) in the file, the two closing rows of v2.05 (`MAX,<row>,<func>,<value>,<unit>,`
  and `MIN,...`, `log_write_minmax_rows`) end with the date and time of the row they name, `YYYY/MM/DD,hh:mm:ss,` (as the data
  rows write them), so a reader of the first five columns sees v2.05's text (`log/mmtime.s`; the time is kept when
  `log_take_max_main` / `log_take_min_main` take the row); (b) on the meter, while MIN/MAX is on, two extra SETUP pages after
  `Sd`: `tHI` (item 34) and `tLo` (item 35); the sub display shows the label, the main display the hour and minute of the
  maximum / minimum as `HH-MM`, the form of page 7 (24-hour, or 12-hour with page `CL`), `-----` while the register holds
  no value yet; not editable; nothing drawn while HOLD is active (as `Sd`). The time is taken from the clock chip copy
  (rtc_hour / rtc_minute, read every 100 ms) whenever `fn_0800E604` changes the maximum or minimum; an overload sets the
  register to +-100000 as in v2.05 and the time is kept only when it was not that value already (the first overload).
  RAM only (`ui/mmtime.s`).
- Storage: bits 2..1 of 0x020 (trigger 0, 1, 2; 3 reads as 0), 0x022 (threshold 1..255; 0 reads as 1). The interval stays at
  0x018..0x019. (Trigger and threshold implemented.)
- Constraints: LOG is state-machine code in production (IMP-06); the trigger only decides when the request flag is set. No
  change to what a record contains.

### 2.7 Statistics: standard deviation and count (implemented, IMP-14; verified working on a meter)

- Where: SETUP pages `n` (item 32) and `Sd` (item 33), only while MIN/MAX is on; switching MIN/MAX on shows `n`. SETUP
  short goes `n` -> `Sd` -> item 0; from `CL` it reaches `n` while MIN/MAX is on. When MIN/MAX ends (its long press, HOLD,
  a mode change) a selected statistics page is replaced by item 0 at the next result.
- Keys: SETUP short only; the pages are not editable (long SETUP: refusal beep).
- What is shown: page `n`: `n` and the count right-aligned up to 9999, from 10000 the count in thousands with the sub k
  sign (`n 125` k); page `Sd`: `Sd` on the sub display and the sample standard deviation on the main digits in the unit,
  range and decimal point of the reading, with one more decimal where the range allows (decimal point code below 4 and at
  most 99999), rounded to nearest; `-----` for fewer than two readings, ` OFL ` above 99999 counts. Nothing is redrawn
  while HOLD is active. The BLE value keeps the MIN/MAX value.
- How: the readings that enter v2.05's running mean (MIN/MAX on, HOLD off, no overload; fn_0800E604) are given to
  Welford's update in binary64 (`func/stats.s`): n, mean, m2; sigma = sqrt(m2 / (n - 1)). Each added term equals
  delta^2 (n - 1) / n >= 0, so m2 never goes negative and no difference of large sums is formed. Readings (|x| < 2^24)
  and n convert exactly. At 1 000 000 readings (v2.05's own count limit) the statistics freeze.
- OF-51: the production runtime library answers a negative dsqrt operand with NaN (-0 with -0, no errno) and gives a
  64-bit division by zero a defined result (unsigned: quotient all ones, signed: -1; remainder = dividend). The
  statistics never reach either case (m2 >= 0, n - 1 >= 1).
- Storage: none (RAM only).

### 2.8 Thermocouple types J, T, N, R and S (and K) (implemented, IMP-10; N, R, S IMP-26)

- Where: SETUP page `tc`, item 23, reached from the page `rEL` in TEMP mode (mode 5) only.
- Keys: the edit keys of 1.2.
- What is shown: `tc-K ` (v2.05), `tc-J `, `tc-t `, `tc-n `, `tc-r `, `tc-S ` (N, R, S: forum request 2026-11-03,
  IMP-26). The degC/degF annunciators and the 0.1 degree display are unchanged.
- How: v2.05 converts the thermocouple voltage plus the cold junction (uV) with a table of 158 entries t[k] = EMF at (10 k - 210)
  degC, linear interpolation, and an input window x >= -5891 / x < 54139 uV for K (`analysis/hy3131_modes_misc.md` 4.1; table
  0x08025CF8); the cold junction is interpolated in the same table (0x08013CF8). J and T have tables of the same shape,
  generated by `firmware/tools/gen_tc_tables.py` from the NIST ITS-90 tables (J -210..1200 degC, 142 entries; T -210..400
  degC, 62 entries; NIST check points J 100 degC 5269 uV, T 100 degC 4279 uV; N -210..1300 degC, 152 entries; R and S
  -210..1760 degC, 198 entries, of which 0..15 (-210..-60 degC) are search sentinels below the NIST start of -50 degC). The
  linear interpolation between 10 degC entries differs from the NIST 1 degC values by at most K 0.161, J 0.156, T 0.122,
  N 0.226, R 0.263, S 0.227 degC (printed by the generator). Both routines take the table and the window
  from the descriptor of the selected type (`mtmp/tctype.s`).
- Spans: K -200..1350 degC (v2.05); J -200..936 degC; T -200..400 degC; N -200..1300 degC; R and S -50..1760 degC (NIST
  ends at 1768 degC, beyond the last 10 degC entry). The low limit is the -200 degC entry, as for K, except R and S (-50 degC,
  where NIST starts). R and S give about 5.4 uV per degC near 0 degC, so one 1 uV count is about 0.2 degC there and the
  microvolt accuracy of the input dominates; they suit high temperatures. TEMP measures on the DCmV 50 mV input and v2.05 accepts no EMF above 54138 uV, so J is limited to the same input
  voltage (936 degC); the NIST J range continues to 1200 degC (69553 uV), a voltage the original never measures. Beyond a
  limit the reading shows OFL, as K does (flag 0x200080AD).
- Storage: one byte 0x00F: 0 = K (v2.05), 1 = J, 2 = T, 3 = N, 4 = R, 5 = S; any other value reads as 0.
- Constraints: tables only, the AD1 chain and the HY3131 row of TEMP are untouched; calibration records (0x0F0) are for the
  voltage chain and do not depend on the type. The log and BLE carry the converted temperature, so they follow the type; the
  CSV unit text is unchanged. Finding while generating the tables: OF-56 (one K entry 1 uV low, kept).

### 2.9 Backlight auto-off timer (implemented, IMP-07; verified working on a meter)

- Where: SETUP page `bL` (item 20), after the last v2.05 page of every mode.
- Keys: the edit keys of 1.2. The MODE long press still switches the backlight on and off (KS 2.2); every key press, every dial
  position change, an injected remote key and every edit step restart the countdown.
- What is shown: `bLOFF` (never, default), `bL30S` (30 s; the 7-segment S, the shape of a 5, owner 2026-11-02),
  `bL  1` .. `bL 99` (minutes). Sub display only; the main display keeps the reading. REL steps OFF, 30 s, 1 .. 99 min and wraps;
  PEAK goes the other way.
- Behaviour: while the backlight is on and the setting is not OFF, `pwr_bl_second` counts the 1 s flag down (the same flag as the
  APO countdown). The start value is the time plus one second, so the backlight stays on for the chosen time and at most one
  second more. At zero the backlight is switched off as the MODE long press does it (RAM flag 0x2000807B and PE8), without a
  beep. No countdown runs while it is off. Power-on and STOP wake clear the flag and the count, because PE8 is low in both, then
  restore the state of bit 7 below. Any key press or dial change after a timer switch-off switches the backlight on again
  (the key press is consumed; the dial acts normally).
- Storage: byte 0x017 (EMAP 4.1), bits 6..0: 0 OFF, 1 = 30 s, 2..100 = 1..99 min; above 100 reads as OFF. Bit 7: the
  backlight state after the last MODE long press, restored at power-on and wake (owner, 2026-11-02); the timer's own
  switch-off and wake do not write it. 0xFF (erased) reads as OFF and dark. Word 0x014..0x017 holds the
  continuity code and the APO flag only.
- Constraints: no HY3131 access; absent from the strict image.

### 2.10 Firmware update over Bluetooth (implemented, IMP-28)
- Request (owner, 2026-11-02): update the firmware without taking the SD card out.
- Facts (bootloader `inputs/binaries/bootloader.bin`, base 0x08000000, disassembly): update mode is entered only by the keys at
  reset (GPIOG IDR 0x40021C10 read at 0x0800486C..0x080048B2: MEM PG11 and HOLD PG13 low, then SETUP PG9 low within the wait
  loop 0x080048FE..0x0800490A); no RAM, EEPROM, RTC backup or reset-cause flag is read, so the application cannot start an
  update by itself. The only source is `EEVBlog.bin` on the card root (string 0x08004EF4); no serial port is referenced. The
  bootloader erases 0x08006000..0x0805FF00 (0x08004B8C) before it reads the file, ignores the erase and `f_read` results, and
  checks only the initial stack pointer of the programmed image (0x08004994..0x080049A0): a truncated file is programmed. It
  never writes below 0x08006000, so a bad image is recovered by a good file and the key sequence.
- Measured on a meter (2026-11-03, `bt_rate` test with the key frame of the unused code 0): the Bluetooth module accepts
  writes of up to 244 bytes (MTU 247) and passes them to USART2; with v2.05's frame handling about 600 bytes per second
  arrived (the losses at higher rates were the one-frame-per-pass parser and the 64-byte echo queue, not the radio).
- What it does: on the SETUP page `Ld` (item 39, after `bt`; shown `Ld-bt`) with Bluetooth on, logging off and outside
  calibration mode, the meter takes a file from the sender: packets of up to 232 bytes with a CRC-16, each answered
  (stop and wait, so nothing is in flight while the card is written and the link is deaf, NF-04). The bytes are collected
  in 8 KiB of log_buf and appended to `BTLOAD.TMP`; at the end the meter checks length and CRC-32 against the announced
  values and the first two words (initial SP in the RAM, reset vector Thumb inside 0x08006000..0x08051FFF, `ble/bft.s`), only then
  copies the file to `EEVBlog.bin`, reads the copy back and deletes `BTLOAD.TMP`. The page shows `Ld nn` (percent), `Ld oK` or `LdE n` (1 card,
  2 length/CRC, 3 not an image, 4 copy failed, 5 copy differs). The application writes flash only for the first install of the two-part
  bootloader (2.10a); the update itself is the usual key sequence afterwards.
- Residual risk: a failed copy is repeated from the intact temporary file (3 attempts in all). If every attempt fails,
  an `EEVBlog.bin` that an attempt had opened for writing is deleted (FatFs R0.16, IMP-29) and the page shows `LdE 4` / `LdE 5`: the bootloader
  opens `EEVBlog.bin` before it erases anything (0x08004A8A: f_mount, f_open of the name at 0x08004EF4 with FA_READ;
  a failed open branches to 0x08004982 past the erase and program step 0x080049C2), so with no file the key sequence
  leaves the installed firmware as it is.  Only a power loss while the copy is written leaves an incomplete
  `EEVBlog.bin`, which the bootloader would program if the key sequence is used.  After a checked copy `BTLOAD.TMP` is
  deleted; the card needs free space for the file twice during the transfer.  Recovery as for any bad file: a good
  `EEVBlog.bin` and the key sequence (EEVblog's bootloader is not written by this path).
- How: `ble/bft.s` (protocol in its header), hooks in `ble/usart.s` (the USART2 handler gives every byte to the ring of
  bft.s while the page owns the link; no status frames then), `sys/main.s` (bft_poll every pass) and `set/setup.s`.
- Host side: `emulator/tools/bt_upload.py` (Python, needs the package bleak) with the packet code in
  `emulator/tools/btft.py`; `emulator/scripts/test_bt_upload.py` runs the transfer against the emulated meter and card.
- Verified working on a meter (2026-11-04): the 155 kB production image sent with `bt_upload.py` in 159 s (about
  1060 bytes per second over the link), checked and written as `EEVBlog.bin`.  The way there found an SD driver
  problem (ORIGINAL_FIRMWARE_ISSUES.md OF-59, port correction): reads whose "data end" notification was missed.
- Storage: none (EEPROM untouched).

### 2.10a Two-part bootloader support (implemented, F-1.04; verified working on a meter 2026-11-04/05)
- Facts: `ble/bft.s` (header), `ble/blcmd.s` (header), `nvm/blinst.s`, `bootloader/README.md` and `bootloader/DESIGN.md` on the
  branch `bootloader`.
- First install: the transfer of 2.10 with START kind 1 carries the install file; the meter writes it to flash (only if the
  bootloader area is one of EEVblog's builds and the battery is at least 4.80 V), restarts, and the starter installs the
  bootloader. Errors `LdE 7` (bootloader area not EEVblog's, nothing written), `LdE 8` (battery), `LdE 9` (install file or
  flash step failed). Since F-1.38 the file as read a second time for the writes (starter in RAM, slot A in flash) must have
  the CRC-32 announced at START before anything outside slot A is written (`bft_diag` 0x070B on a mismatch).
- Update requests: key code 0x91 of the key frame restarts the meter into the bootloader's update mode, only when the
  two-part bootloader's mark is valid (the request is left in RTC_BKP0R for the bootloader; with EEVblog's bootloader
  nothing happens); key code 0x92 is answered with the bootloader version frame `F7` (`B-` and three digits, or `B-EEV`).
- Verified working on a meter: firmware update into bootloader B-1.11 and bootloader update 1.1.0 to 1.1.1 over Bluetooth.

### 2.11 Meter companion program (stages 1 to 7 implemented, branch companion; owner go 2026-11-04)
- Request (owner, 2026-11-02 and 2026-11-04): EEVblog's own app connects but draws badly; a program of our
  own for Windows, macOS and Linux that shows the meter live, records, and updates the firmware, with a design of its
  own ("sleek, functional, not the run-of-the-mill look").
- Where (owner decision 2026-11-04): a separate program on its own branch `companion` (orphan branch: only the
  companion's code, its own CI, installers and releases tagged `companion-vA.B.C`); the emulator stays on `main`.
  Every package bundles everything it needs (Python, the Bluetooth library, the UI): nothing to install.  What the
  operating system provides is used as it is: the macOS Bluetooth permission prompt, BlueZ on Linux.
- Link (facts, `emulator/tools/bt_upload.py`, working on a meter 2026-11-04): Bluetooth LE service
  0bd51666-e7cb-469b-8e4d-2742f1ba77cc, characteristic e7add780-b042-4876-aae1-112855353cc1 (indications: the
  meter's USART2 bytes; write with response: bytes to the meter; on the BLE112 module its properties are WRITE|INDICATE,
  0x28, no notify, read by the Android app 1.2.1 on a meter, GitHub issue 44: a client must switch on indications, which
  iOS and the desktop's Bluetooth library do by themselves).  The status frame is the 19-byte frame of `analysis/ble_packet.md` 3
  (start 0xF2, XOR checksum); it carries mode, range, value, sub display, bargraph and symbols, no firmware version.
- Stages:
  1. Live view: scan, connect, decode the status frame into the reading as the meter shows it (decimal point and unit
     from the mode and range, the sub display, bargraph, symbols), connection state.  No firmware change.
  2. Recording: CSV file of the decoded readings with time stamps while connected; trend graph; min / max / mean /
     count.  No firmware change.
  3. Firmware version (implemented in F-1.02, IMP-30; emulator test test_ble_version.py; verified working on a meter with the F-1.01 test build): a key frame with the unused code 0x90 (`F4 39 30 39 30`; fn_0800C470
     decodes '9','0' to 0x90, the pairs are equal) is echoed as every key frame and then answered with a version frame
     `F6 c0 c1 c2 c3 c4 x` (FW_VER_C0..C4 of config.inc, x = XOR of the six bytes before it), queued with
     ble_tx_queue_put after the echo.  The answer is made in fn_0800C332 and 0x90 is not handed to the key routine: a
     remote key would restart the backlight countdown and clear a pending SdExx / setup message (keys.s:831-839).
     Host rule: echo and F6 = fast build with that version; echo without F6 within the timeout = v2.05 or the like-v2.05
     build (both echo 0x90, analysis/ble_packet.md 6); neither = the link is not ready (page Ld owns it, the system clock
     is HSE during an SD access, the queue was full) and the host asks again later.  Version characters: one digit each
     (tag vA.B.C = "F-A.BC", checked by check_fw_version.py), so A, B, C stay 0..9.
  4. Update (implemented; verified working on a meter 2026-11-04: F-1.01 to F-1.02 through the companion): when a
     newer fast release exists than the version the meter reports (emu/fetch.py looks it up), the program
     shows it and offers "Update now" or "Later".  Update now = the transfer of 2.10; the user brings the meter to the
     SETUP page Ld and afterwards does the bootloader key sequence: the program never sends key frames for it with EEVblog's
     bootloader (companion-v1.1.0 with the two-part bootloader sends the update-mode request of 2.10a instead; a remote
     SETUP is refused while logging, starts an offset calibration in calibration mode, and the page shown cannot be told
     from the status frame for every item; on Ld remote keys no longer arrive).  Later = remind at the next connection.
  5. Time sync (implemented; verified working on a meter 2026-11-04; owner request 2026-11-04): a button that takes the time from an NTP server (default pool.ntp.org,
     configurable, e.g. the owner's 10.0.10.123) and sends the set-clock frame `F8` with year 0..99, month, day, hour,
     minute, second as plain numbers (the firmware converts them to BCD: rtc_write_reg calls the binary-to-BCD routine,
     rtc/nju6350.s) and their XOR.  IMP-31 (F-1.02): the fast firmware applies every valid frame; v2.05 only the first one
     after the Bluetooth toggle.  Emulator test test_ble_clock.py.
  6. SD card file manager and synced folder (firmware implemented: IMP-36 file requests, IMP-37 settings, emulator tests
     test_bft_files.py / test_bft_settings.py all pass; verified working on a meter 2026-11-05 with F-1.05 and the companion:
     LIST 0.1 s, INFO, a download of 169384 bytes in 163 s (1038 B/s) byte for byte equal to the file written, GET of 19
     settings, PUT of the display level and back with read-back; owner request 2026-11-04; owner chose the synced folder over a drive mount,
     which would need macFUSE / WinFsp / FUSE and is slow for file browsers at about 1 KB/s): list, download, delete and
     rename files, and a "sync" that copies new or changed files of the card into a normal folder on the computer.
     Firmware change (fast build): the transfer protocol of 2.10 gains list / read / delete / rename requests, using
     FatFs R0.16 (f_opendir / f_readdir / f_read / f_unlink / f_rename); only while logging is off and outside
     calibration mode, as 2.10.  Speed about 1 KB/s (measured for 2.10: 155 kB in 159 to 172 s).
  7. Extended link diagnosis (implemented in F-1.15, IMP-44, `ble/xdiag.s`; emulator tests test_xdiag.py and, for the
     overrun fix OF-71, test_ble_overrun.py; companion 1.2.15; the counters verified working on a meter 2026-11-06: the frame F9
     answered with the counters; the overrun that OF-71 clears has not been seen on a meter): a setting of the companion
     ("Extended diagnosis", off by default) makes it send the key codes 0x93 / 0x94 / 0x95 of the key frame (as 0x90 ..
     0x92, `F4 39 33 39 33` and so on; echoed first). 0x93 clears the counters and switches counting on (a RAM flag, 0 at
     every reset, never stored), 0x94 switches it off, 0x95 is answered with the frame `F9` (20 bytes) while counting is
     on. The eight u16 counters (saturating at 65535) are bytes received on USART2, overruns, noise flags and framing
     errors (from the status register of the receive interrupt), bytes discarded while the system clock is the crystal
     (card sessions), rejected key / set-clock frames, page Ld packets answered "CRC wrong", and answers not queued
     because the transmit queue was full; the ninth value is the battery voltage in 0.01 V. They are also the page Ld
     STATUS values 40 .. 48. Purpose: a user's report with damaged data (GitHub issue 9) must show whether the damage
     happens in the meter, on the radio or in the computer. Older firmware ignores the three codes; the companion sends
     them only to F-1.15 or newer.
- Decoding rules (plan review 2026-11-04): the decimal point and unit prefix per mode and range are not in the frame
  (only the range index): taken from the firmware's range tables, not from the official app (they differ for modes 12,
  13, 14, 18, 23, ble_packet.md 8); the magnitude has 18 bits (bytes [5] bits 7..6, [7], [8]); the bar count [14] is
  clamped to 25 (OF-65: 45..55 on an overload); frames arrive split over several notifications and are reassembled by
  start byte, length (F2 19, F4 5, F8 15, F6 7, F7 7, F9 20, bft B5 5B) and checksum, with a resync after a frame abandoned under NF-04;
  no frames come while the main digits are blank and while page Ld is shown.
- Safety of the local program: every request that sends anything to the meter (version request, clock, file operations,
  firmware transfer) needs a custom request header, so no web page can trigger it; one Bluetooth central at a time (not
  together with another Bluetooth app or bridge); reconnect after the meter's auto power-off.
- Packaging: bleak and its platform backends bundled (hidden imports), the macOS Bluetooth usage text in Info.plist.
- Design (owner choice "bench instrument"): matte black, the 121GW yellow as the only accent, hairlines instead of
  boxes, large tabular digits for the reading, oscilloscope-style grid for the trend graph; dense, no rounded cards, no
  shadows, no decorative gradients; system fonts only (works offline).
- Platform notes: the Bluetooth library is bleak (CoreBluetooth on macOS, WinRT on Windows, BlueZ on Linux); the macOS
  application needs the Bluetooth usage text in its Info.plist; only macOS can be tested against a meter here, Windows and
  Linux connections need a tester with Bluetooth there.

### 2.12 12-hour clock (implemented, IMP-13; verified working on a meter)
- Where: SETUP page `CL`, item 25, after `dSP` (after `bH`, `LP`, `Pt` or `HUnt` in their functions), before the limit pages: `CL 24` (v2.05, default) or `CL 12`.
- What is shown: the time page (item 7) keeps its form `HH-MM` with the blinking separator; with `CL 12` the hour is 1..12
  (0 -> 12, 13..23 -> 1..11) with the leading zero blank (` 2-30`). No AM/PM mark (decision, 2026-11-02: the five
  characters are all used by `HH-MM`, and morning and afternoon are told apart by context).
- How: `fn_080188A0` (the only routine that draws the time; time page, its edit and the RTC module) converts the hour it
  is given. The clock chip, the hour edit (0..23 internally), the log timestamps and the BLE clock command stay 24-hour.
- Storage: bit 3 of the byte 0x020 (shared with 2.3; each page's save changes only its bit, `set_b20_store`).

### 2.13 Continuity beep hold time (implemented, IMP-16; verified working on a meter)
- Request (forum, 2026-11-03): the continuity beep latches a little too long; a setting for it.
- Where: SETUP page `bH`, item 26, offered in BEEP only (between `dSP` and `CL`): `bH100` (v2.05, default), `bH 50`,
  `bH 25`, `bHOFF`.
- What it does: v2.05 keeps the tone 100 TIM3 ticks after the last reading that passed the threshold
  (`pe7_on_with_timeout(100)`, 0x08007902 / 0x08007920), so a short contact gives an audible beep. The page sets that
  time to 100, 50 or 25 ms, or 15 ms (`bHOFF`: the shortest hold that never chops a steady contact; a steady contact
  re-arms the tone with every result, which comes every 3.91 ms in BEEP, measured on a meter 2026-11-10; the emulator
  with that timing keeps the tone unbroken at 15 ms, test_beep_hold.py). The threshold, the detection per
  conversion (IMP-04) and the time to the tone are unchanged.
- Storage: one byte 0x021 (0 = 100 ms); a value above 3 reads as 0.

### 2.14 Current-loop percent for DC mA (implemented, IMP-24)
- Request (forum, 2026-11-03): show a 4-20 mA (or 0-20 mA) signal as 0-100 %.
- Where: SETUP page `LP`, item 37, offered in DCmA only (between `dSP` and `CL`): `LPOFF` (v2.05, default), `L4-20`,
  `L0-20`.
- What is shown: in DCmA the main display shows p = (I - 4 mA) / 16 mA x 100 % (or I / 20 mA x 100 %) with 0.01 %, rounded
  half away from zero, the % sign on and the A sign off; below 4 mA negative (-25.00 % at 0 mA). DCmA range 0 (5.0000 mA,
  0.1 uA) and range 1 (50.000 mA, 1 uA) are both used. REL keeps its own display; HOLD freezes the display; an overload
  shows OFL.
- How: `ui/loop.s` replaces the draw of D in `fn_08016E08` like the REL percent view (2.3) and shares its sign mask; logging,
  MIN/MAX and the BLE frame keep the current in counts.
- Storage: one byte 0x028 (0 = off); a value above 2 reads as 0 (EEPROM_MAP.md 4.1).
- Not in calibration mode: there DCmA shows the current.

### 2.15 Platinum RTD temperature in OHM (implemented, IMP-25)
- Request (forum, 2026-11-03): read a PT100 / PT1000 sensor as a temperature.
- Where: SETUP page `Pt`, item 38, offered in OHM only (between `dSP` and `CL`): `PtOFF` (v2.05, default), `Pt100`, `P1000`.
- What is shown: in OHM the main display shows the sensor temperature with 0.1 degree, in degC or degF as TEMP (SETUP page
  of the temperature unit), with the degC or degF sign on and the ohm and k signs off; -200.0 .. 850.0 degC, outside that
  ` OFL ` / `-OFL`. The conversion follows IEC 60751 (Callendar-Van Dusen, A = 3.9083e-3, B = -5.775e-7,
  C = -4.183e-12): a table of R / R0 every 5 degC (`mtmp/rtd_table.s`, generated by `tools/gen_rtd_table.py`) with linear
  interpolation; the conversion error is at most 0.0074 degC before the rounding to 0.1 degree (checked by the generator
  at every 0.01 ohm of a Pt100). OHM ranges 0..3 are used (Pt100 normally 500.00 ohm, 0.01 ohm = 0.026 degC; Pt1000 normally
  5.0000 kohm, 0.1 ohm = 0.026 degC).
- 2-wire: the lead resistance adds to the sensor (0.1 ohm = about 0.26 degC on a Pt100, 0.026 degC on a Pt1000). REL
  removes it: select the sensor's range with RANGE (REL fixes the range), short the leads, press REL, connect the sensor;
  the view converts the REL reading. With REL in percent (`rEL-P`) the percent view is shown instead.
- How: `ui/rtd.s` replaces the draw of D in `fn_08016E08` like the loop view (2.14); `ui_relpct_mask` lights degC / degF
  instead of %. Logging, MIN/MAX and the BLE frame keep the resistance in counts. Not shown while logging, in the MEM view
  or in calibration mode; HOLD freezes the display; an overload shows OFL.
- Storage: one byte 0x029 (0 = off); a value above 2 reads as 0 (EEPROM_MAP.md 4.1).

### 2.16 Battery voltage trim (implemented, IMP-27)
- Request (GitHub issue 2, 2026-11-03; owner): the battery reading differs from a reference meter by a few percent.
- Facts: since OF-52 the battery value follows the nominal divider (R69 1 M, R70 330 k, 3.300 V reference); part tolerances
  remain and nothing calibrates them: one meter read 5.2 V at 5.0 V (+3 %), another 0.1 V low at 4 to 6 V (-2 %).
- Where: the battery page (SETUP item 1, `BAT5.0`), editable in the production image only (v2.05 refuses the edit). Long
  SETUP: the page shows `bA` and the trimmed voltage in 0.01 V (`bA5.03`); REL +0.2 %, PEAK -0.2 % (stops at +-10 %, no
  wrap); long SETUP saves; SETUP short leaves without saving; the edit timeout re-reads the EEPROM.
- How: `pwr_bat_trim` (pwr/battery.s) scales the filtered value by (1000 + 2 t) / 1000 before the low-battery limit and the
  page, so the 4.1 V limit acts on the trimmed (more accurate) voltage; the reading history stays untrimmed, so a new trim
  shows at the next reading (200 ms).
- Storage: one byte 0x02A = t + 100 (t = -50..+50); any value outside 50..150 (0x00, 0xFF included) means no trim
  (EEPROM_MAP.md 4.1).

### 2.17 Capacitor leakage test (future feature, not started)
- Request (owner, 2026-11-03): a selectable leakage mode that uses the DIODE test source; `LEAK` on the sub display, the
  leakage current on the main digits, RANGE switching between the two source voltages.
- Facts: the DIODE source is not a constant current: 3 V setting 1.4 mA, 15 V setting 7 mA, limited by a nominal 2.2 kOhm
  of PTC and resistors (user manual, 3 March 2025, p. 51 and the specification table). The 15 V setting switches the
  RT9271 boost U10 on (PF6 = ENB high, PE15 low; `brd/frontend.s` from the v2.05 drivers); its output is set by the fixed
  divider R40 47 k / R83 680 and also supplies U9 (HEF4053) through R81, so the firmware can only switch it on or off, not
  set other voltages (`analysis/frontend_netlist.md`, U10 rows). The HY3131 row is the same in both settings.
- Principle: once the capacitor has charged (up to the source current), only the leakage flows; it drops
  I_leak x R_series below the open-circuit voltage, so I_leak = (V_open - V_cap) / R_series. With about 2.2 kOhm and the
  1 mV resolution of the DIODE reading: about 0.45 uA per mV, up to the source current (a leak near 1 mA is plainly bad).
- To measure on a meter before any design: open-circuit voltage at 3 V and 15 V, short-circuit current at both (gives
  R_series), the drift of the boost output over a few minutes (drift reads as leakage), and a 1 MOhm resistor as a known
  leak (about 15 uA at 15 V). The PTC resistance changes with temperature, which bounds the accuracy of the uA scale.
- Limits to document: 15 V overstresses capacitors rated below it; the capacitor stays charged after the test; polarity
  (+ on the VOhm jack); a test at 15 V does not prove a capacitor good at its rated voltage.
- ESR is not measurable on this hardware (the CAP mode gives the firmware only counter times, AD1 is not read there and
  is far too slow for a step), so it is not part of this feature.

### 2.18 exFAT, long file names and card format (implemented, IMP-32, F-1.04; format verified working on a meter 2026-11-04/05)
- Facts: DESIGN.md section 10, IMP-32 (FatFs R0.16 with exFAT and long file names, translated by hand), IMP-33 and IMP-34
  (the SD fixes found on the way, 5 Bluetooth transfers with 0 failed writes and 0 failed card start-ups in 220 start-ups).
- What it does: the meter reads and writes FAT12, FAT16, FAT32 and exFAT cards with long file names. The SETUP page `Fr`
  (item 40, after `Ld`) formats the card as exFAT after a confirmation, only with the two-part bootloader installed:
  EEVblog's bootloader cannot read exFAT, so its card update would stop working. `Fr --` while it works, `Fr oK`; `FrE n` a
  FatFs failure, `FrE L` refused while logging or in calibration mode (`set/fmt.s`).
- Format from the 121GW Companion (IMP-39, F-1.09): on the page `Ld-bt` the companion's CARD view has "Format card"; after
  the user types FORMAT the meter formats the card exactly as the page `Fr` does (request 0x15 of `ble/bftsd.s`, same
  conditions: two-part bootloader, not while a firmware transfer runs).  The meter cannot report progress meanwhile (its
  link is deaf during card work); the companion shows a window whose OK unlocks when the meter answers.
- Card clock (F-1.12, IMP-41, OF-69, OF-70; GitHub issue 5): v2.05 runs every card session on the 4 MHz crystal with the PLL at
  a 48 MHz VCO, where RM0038 6.2 requires 96 MHz for the SDIO; on a meter block writes stopped with a transmit underrun.  Card
  sessions now run on the PLL (VCO 96 MHz, SDIOCLK 48 MHz, the CPU at 32 MHz, our choice) and the clock is raised in steps
  below 4x (OF-70, also at reset).  Verified working on a meter 2026-11-05: three formats of a 32 GB card in 16 s each
  without a failed block (40 s at ClockDiv 4 before), 100 s of logging, the file downloaded over Bluetooth.

### 2.19 Capacitance anti-hunting (implemented, IMP-45, F-1.16; off by default)
- Request (EEVblog forum, firmware thread, 2026-11-06): with a small ceramic capacitor of about 100 nF the CAP auto range
  keeps changing range, the digits stay blank and only the decimal point moves.
- Facts: DESIGN.md section 10, IMP-45. In auto range, range 1 (100 nF) gets no counter result within the no-signal timeout
  (2.5 s since IMP-43), so the timeout jumps to range 2 (1 uF); there the capacitor reads below 1000 counts (below
  0.1000 uF), so the decision steps down to range 1, and so on. Every range change blanks the digits (OF-33). No such
  capacitor has been measured on a meter, so why range 1 gets no result is not proven; the emulator reproduces the behaviour
  with a model setting for a capacitor that cannot be measured in time on a range (`cap_slow_ranges`).
- What it does (CAP, auto range, page `HUnt` on): after two consecutive range-1 timeouts the meter stays on range 2 and
  shows the value as long as the reading is 10.0 to 99.9 nF on range 2 (100..999 counts). It lets go (normal ranging
  again) when the reading changes by more than 20 % (and 50 counts), when a result arrives on range 1, when the range is
  changed by hand (also REL), on a mode change, with the setting off, and at power-off. Open leads (a zero reading) never
  lock. Everything else is unchanged: the up step, the other ranges, the other modes.
- Where: the SETUP page `HUnt` (item 41, CAP mode only, after `dSP`, before `CL`). The four letters leave no room for the
  value on the sub display, so the sub display shows `HUnt` and the main display `on` or `oFF`, as the pages `Sd`, `tHI`
  and `tLo` show their values on the main display. Long SETUP edits (the sub display blinks), REL or PEAK switches, long
  SETUP saves, SETUP short leaves without saving; the edit timeout re-reads the EEPROM.
- How: `mres/antihunt.s` (state in RAM: counted timeouts, lock, reference), hooks in `mres/cap.s` (count, result),
  `ar/arfast.s` (`ar_sample` and `ar_apply`) and `ar/autorange.s`; the page in `set/relp.s`, its main display text in
  `ui/hunt.s`. Storage: EEPROM 0x020 bit 4 (1 = on; an erased byte reads as off). The companion (1.2.16) shows and
  changes it on the METER view.

### 2.20 Run clock measured against the crystal (implemented, IMP-46, F-1.17; verified working on a meter 2026-11-07)
- Reason (GitHub issue 9, 2026-11-07): a user's report shows single damaged bytes on the Bluetooth link, each looking like a
  byte read with the wrong bit timing (not proven). The meter's serial line to its Bluetooth module (19200 baud) runs from
  the processor's RC oscillator (MSI, 4.194304 MHz nominal; +-0.5 % from the factory, +-3 % over temperature, data sheet
  Table 32), and v2.05 computes the baud from the nominal value, so any oscillator error goes into the baud. The same
  error is in the 10 ms tick, the 1 ms tick, the HY3131 bit timing and every delay.
- What it does: at power-on and at every wake from auto power-off the meter counts its RC oscillator against its 4 MHz
  crystal (TIM11 captures the crystal divided by 16; 8.2 ms per measurement), trims the oscillator towards 4.194304 MHz one
  measured step at a time (MSITRIM; a step is kept only if it measured better), and gives the serial line the measured
  frequency, so the baud is within 0.23 % of 19200 on every meter (the step of the baud register). If the crystal does not
  start, no signal comes, or the oscillator is more than 6 % off, nothing changes: the meter works as before. Nothing is
  written to the EEPROM or the flash. Start-up and wake take about 10 ms longer (up to about 0.25 s with a far-off oscillator).
- The result: page `Ld` STATUS 49 .. 55 and the frame FA (key code 0x96); the companion (1.2.18) puts it into the report
  (section "meter clock": the oscillator as found, after the trim, the trim, the baud on the line), with SETTINGS
  "Extended diagnosis" on.
- How: `sys/msical.s`, called from `sys_system_init`; `fn_0801FE2A` (`sys/clock.s`) returns the measured value to
  USART_Init; OF-72 (`ble/usart.s`) fixed with it.

### 2.21 Leave the page Ld from the companion (implemented, IMP-47, F-1.17; verified working on a meter 2026-11-07)
- Reason (owner, 2026-11-07): while the page `Ld-bt` owns the Bluetooth link, keys sent by the companion do not reach the
  meter, so only a SETUP press on the meter gave the readings back.
- What it does: the page Ld takes a request LEAVE (type 0x19): the meter answers and goes to the next SETUP page, as a SETUP
  press does; the readings and the keys work again. The companion (1.2.18) offers it as "Leave Ld-bt" on the CARD view.

### 2.22 Wake from auto power-off with a key, Bluetooth kept (OF-73 fixed, IMP-48, F-1.18; verified working on a meter 2026-11-07)
- After "-oFF-" a key press or a dial turn switches the meter on again (F-1.17 and v2.05: the restart hung, only the dial
  off and on started the meter, OF-73), and Bluetooth comes back on when it was on before the power-off (IMP-48).

### 2.23 Auto power-off time (implemented, IMP-49, F-1.18; verified working on a meter 2026-11-07)
- Request (owner, 2026-11-07): the auto power-off after 1, 15, 30 or 60 minutes instead of always 30.
- What it does: the SETUP page APO steps through `APO.oF`, `APO. 1`, `APO.15`, `APO.30`, `APO.60`; the time is doubled
  while MIN/MAX is on; the warning beeps start 60 s before the power-off (15 s with the 1-minute time). EEPROM 0x016 keeps
  on / off as v2.05 stores it, 0x02B the time (EEPROM_MAP.md 4.1). The companion (1.2.19) shows and changes it.

### 2.24 Careful mode for the old Bluetooth module (implemented, IMP-50, F-1.19)
- Reason (GitHub issues 9 and 14): meters with the Bluegiga BLE112-A module (early v.01 boards) deliver single damaged
  bytes to the computer; the newer BGM220S module (v.03 boards) does not. The damage happens inside the old module
  (its own sleep and clock handling, per the Bluegiga and TI documents); the meter cannot keep it awake.
- What it does: the 121GW Companion (1.2.20) recognises the old module by the packet size the link negotiates (MTU 23)
  and switches careful mode on: the card file list and downloads come in small pieces, each asked for again when
  damaged. Newer meters are not affected (nothing changes for them). (Until F-1.30 the meter also sent every status
  frame twice for the companion to keep the copy that checks out; link 2, 2.36, replaced that in F-1.31.)

### 2.25 DIODE contact chirp (implemented, IMP-51, F-1.21; off by default; idea: GitHub PR 22)
- Request (GitHub PR 22): in DIODE the double beep reports a jump of the reading (v2.05: more than 1000 counts against
  the last beep's reading, at most once per second), so touching a diode beeps, lifting the probes beeps, and a reading
  that settles or drifts can beep again. The idea: one beep per diode contact, nothing else.
- What it does (page `CHIrP` on): one double beep when a diode is connected (two means in a row, about 0.3 s, between
  the short-circuit window -999..999 counts and the full scale), nothing while it stays connected (settling, drift),
  nothing with open leads or a reverse diode (overload), nothing when the probes are lifted; after two means in a row
  with open leads or a short, the next contact beeps again, so a bounce of the probe gives no second beep. The
  short-circuit tone and the buzzer setting are unchanged. On the 15 V range a forward voltage below 1 V is inside the
  short-circuit window (counts with 3 decimals), as in v2.05. Off (default): v2.05's jump chirp, unchanged.
- Where: the SETUP page `CHIrP` (item 42, DIODE only, after `dSP`, before `CL`); like `HUnt` the name fills the sub
  display and the main display shows `on` or `oFF`. Long SETUP edits, REL or PEAK switches, long SETUP saves, SETUP
  short leaves without saving; the edit timeout re-reads the EEPROM. Bluetooth setting id 0x02C (companion 1.2.23).
- How: `mres/chirp.s` (contact state in RAM), one check in `mres/diode.s` before v2.05's jump rule (0x08007EF6), the
  page in `set/chirp.s`, its value on the main display in `ui/hunt.s`; storage EEPROM 0x02C (0 off, 1 on; any other
  value reads as off). Emulator `test_diode_chirp.py` (off: the counts of beeps per phase of the production build
  before IMP-51; on: one per contact), `test_bft_settings.py` (id 0x02C).

### 2.26 Two SETUP walks (implemented, IMP-52, F-1.22; GitHub issue 24)
- Request (GitHub issue 24): the SETUP walk had about twenty pages; date and time came round every time.
- What it does: SETUP short walks the measurement pages (item 0, the function's v2.05 pages 10..12, `rEL`, `tc`,
  `dSP`, the function page, the limit test, `tr`, `Ch`, `In`, the MIN/MAX pages) and ends on a new page `SEt`; a long
  SETUP on `SEt` opens the meter pages (v2.05 items 1..8, with `bAt` (2.40) after the battery page, `bL`, `bt`, `Ld`, `Fr`, `CL`), after whose last page SETUP
  returns to item 0. Every page edits as before; a function or range change and switching off start again with item
  0 (or 10) as in v2.05. Holding SETUP at power-on was not used to enter the meter pages: in v2.05 it enables the
  calibration date code (a year or month save then writes EEPROM 0x001).
- How: `set/setup.s` fn_08015410 (the port's dispatch in front of v2.05's sequence: item 0 enters v2.05's sequence as
  from item 9, item 8 goes to `bL`, the log interval `In` (item 9) follows `tr` / `Ch` with v2.05's entry action, a
  wrap goes to `rEL`), `set/menu.s` (page `SEt`, item 43), `key/long.s` (long SETUP on `SEt`). Emulator
  `test_setup_walks.py`. The companion's settings are unchanged (they do not use the pages).

### 2.27 Bluetooth on after an update over Bluetooth (implemented, IMP-53, F-1.22 with bootloader B-1.14; GitHub issue 23)
- Reason (GitHub issue 23): a release firmware starts with Bluetooth off, so after an update over Bluetooth the
  companion could not reconnect to confirm it; the user had to hold PEAK.
- What it does: the start that follows an update over Bluetooth switches Bluetooth on, as a long PEAK does; every
  other start is unchanged.
- How: bootloader DESIGN.md 6.5.1. The bootloader B-1.14 leaves a note in RTC_BKP1R when a Bluetooth transfer ends
  (and relays it across its own start); the firmware's end of the first install leaves it too (`ble/blcmd.s`
  blcmd_bt_note from `ble/bft.s` bft_poll); the firmware reads it in `sys_system_init` before the RTC domain resets
  (`blcmd_bt_note_read`, `sys/main.s` sys_bt_note) and calls blcmd_ble_on at the start. No EEPROM, flash or
  calibration access. An older bootloader leaves no note: the start is as before.

### 2.28 Buzzer setting qUiEt (implemented, IMP-54, F-1.24; GitHub issue 28)
- Reason (GitHub issue 28): with `b-OFF` the diode beeps were silent together with the keys (OF-63); a user wanted the
  keys silent and the diode beeps sounding.
- What it does: SETUP page 3 has a third value `qUiEt`: the key beeps silent; the diode double beep and contact chirp,
  the diode short tone, the auto-hold capture beep, the limit test verdicts, the auto power-off warning and the
  power-off beep sound.  `b-On` and `b-OFF` are unchanged.  Continuity and the safety warnings always sound.
- How: DESIGN.md IMP-54 (a class with each beep, two gates).  The same EEPROM byte 0x01E (value 2); calibration, serial
  and options untouched.  Bluetooth setting id 0x01E 0..2; the companion offers `quiet` for F-1.24 and newer.

### 2.29 Data rate that follows the link (implemented, IMP-55, F-1.25; GitHub issue 30)
- Reason (GitHub issue 30, link tests on two meters): the old BLE112 module carries about 150 bytes a second.  At
  `bt 20` (380 bytes a second) about a quarter of the bytes arrived damaged; the settings came as one 68-byte answer
  that almost never arrived intact.
- What it does: key codes 0x99..0x9C set the rate of the readings (2, 4, 10, 20 a second) for this power-on, without
  writing the EEPROM; the settings request GET takes start(1) max(1) and answers in pages.  The companion uses both on
  BLE112 meters: the reading rate follows the damage of the link (never above the saved `bt`), the settings come in
  pages that shrink until they arrive; the card list and files already did (careful mode, F-1.19).
- How: DESIGN.md IMP-55.  No EEPROM, calibration or option change.

### 2.30 Link watch (implemented, IMP-56, F-1.26; GitHub issue 23)
- Reason: Windows was seen to keep the connection after the companion let go; the meter did not advertise and could
  not be found until Bluetooth was switched off and on, and no program on the computer can end such a link.
- What it does: the companion writes 0xFE ("still here") every 5 s when it has written nothing else; after it, the
  meter switches its Bluetooth module off for 5 s and on again when nothing has come for 15 s, which ends the radio link.
  0xFD before a clean disconnect switches the watch off.  Older firmware ignores both bytes; other Bluetooth apps never send
  them.  The companion asks the meter when no byte has come for 8 s and reconnects without an answer, and reports a
  meter unreachable for a minute.
- How: DESIGN.md IMP-56, `ble/heartbeat.s`.  No EEPROM, calibration or option access.

### 2.31 Page bAcK (implemented, IMP-57, F-1.26; GitHub issue 31)
- The meter walk ends with a page `bAcK` after `CL`; SETUP there, short or long, goes to the temperature page that
  starts the measurement walk.

### 2.32 Service paths need two held keys (implemented, IMP-58, F-1.27; GitHub issue 32, OF-77)
- Request (owner, 2026-11-08): a single MODE pressed by chance right after a start showed CAL1 (issue 32); calibration
  must still be reachable, by two keys held together at power-on; the other window paths too.
- What it does: each service path needs two keys held together while the dial switches the meter on, 0.5 s long (accept
  beep): MODE + REL calibration mode, MODE + SETUP date-code editing, MEM + PEAK the cal.bin menu (then REL save or PEAK
  restore, then MODE, as before), RANGE + MIN/MAX all segments.  A single key in the window starts nothing; keys held at
  power-on give no short or long press; after a wake from auto power-off there is no service path.  MEM + HOLD stays the
  bootloader's card update.  No EEPROM access (DESIGN 7.1).
- Test: emulator `test_power_pairs.py` (P1..P4, S1..S6), `test_calbin_ident.py`; HARDWARE_TEST 46.

### 2.33 Two stop bits to the Bluetooth module (experimental, IMP-59, F-1.28; GitHub issue 30)
- Request (owner, 2026-11-08): a meter with the old BLE112 module lost 8 % of its bytes; each damaged byte was the sent
  byte shifted right by 1 to 3 bits, only bytes that follow another byte.
- What it does: the meter sends every byte with two stop bits, so the module sees one bit time of idle line before each
  start bit.  About 9 % less throughput (11 instead of 10 bit times per byte); reception from the module is unchanged.
- Test: emulator `test_bt_upload.py`, `test_careful.py`, `test_ble_overrun.py`; HARDWARE_TEST 47 (a BLE112 meter: the
  companion's report, damaged bytes before and after).

### 2.34 Status frames with error correction (IMP-60, F-1.29; replaced by 2.36 in F-1.31)
- Request (owner, 2026-11-08): readings from the old BLE112 module still arrive damaged about 3 % of the time, often in the
  digits that change, which the companion's repair of 1.2.33 cannot restore; repair data inside each reading.
- What it does: while the companion asks (key code 0x9D, only on BLE112 links), every reading is sent as an F5 frame:
  the 17 value bytes and three repair bytes (Reed-Solomon).  The companion corrects any one damaged byte of a reading
  and drops a reading with two, never showing a wrong value.  21 instead of 19 bytes per reading; the companion keeps
  the rate at 4 a second at most on the old module (it carries about 150 bytes a second).  Other apps never ask and
  keep the F2 frames; 0xFD (the companion's goodbye) and Bluetooth off / on end it.
- Test (until F-1.30; the test went with the feature): emulator `test_fec.py`; companion tests (every single damaged
  byte, 20000 double damages); HARDWARE_TEST 48.

### 2.35 Link-only reading rates 5 to 8 a second (IMP-61, F-1.30; replaced by 2.36 in F-1.31)
- Request (owner, 2026-11-09): with error correction every reading of the old BLE112 module arrived at 4 a second;
  find the highest rate each meter's link carries, starting at 7, and keep it.
- What it does: key codes 0xA1..0xA4 set 5, 6, 7 or 8 readings a second for the link (the saved bt rate and page bt keep
  2 / 4 / 10 / 20).  The companion starts at the rate it saved for that meter, else 7; a window that loses readings
  (after error correction) moves it one rate down; three windows with every reading arrived and the rate is saved for
  the meter in the companion's settings.
- Test (until F-1.30; the test went with the feature): emulator `test_fec.py` E8 (each rate's frame count); companion
  tests (RateSearch); HARDWARE_TEST 49.

### 2.36 Link 2 for the old BLE112 module (experimental, IMP-62, F-1.31; GitHub issue 30)
- Request (owner, 2026-11-09): one design for everything the meter sends instead of a fix per feature; each kind of
  data at the rate it changes (the serial once, settings on change, the battery seldom, the reading as a difference);
  done the way proven protocols do it (research: ATM cell delineation, Sparkplug birth certificate, IEC 60870-5-104
  report by exception, CCSDS Reed-Solomon blocks).
- What it does: on request (key code 0xA8; the companion asks only on old-module links) the meter sends 20-byte blocks
  with three repair bytes at a steady pace: STATE (settings and serial, on change and every 2 s), READ (a full reading,
  then differences; each block decodes on its own) and TEXT (the answers).  One damaged byte per block is repaired, two
  are always detected; a lost block costs only its readings.  At the default 5 blocks a second the meter's 20 readings a
  second fit in about 100 bytes a second (emulator: 260 of 263 readings delivered, the other 3 still queued at the end).
  Removed with it: the doubled frames (2.11 careful mode's F3), F5 (2.34) and the link-only rates (2.35); their key codes
  are accepted and do nothing.  Other apps never ask and keep the original status frames.
- Page Ld (F-1.32): the card and settings answers travel in TEXT blocks too (repaired like the rest), so the companion
  asks for them in the large pieces of a new module; no readings while the page is shown, a STATE first when it is left.
- Test: emulator `test_link2.py` (L1..L10); companion tests (decoder, pace, a card answer in damaged TEXT blocks);
  HARDWARE_TEST 50.

### 2.37 Packed card reads and packed updates (experimental, IMP-63, F-1.32 and bootloader B-1.15; GitHub issue 30)
- Request (owner, 2026-11-09): compression for card downloads and for firmware and bootloader updates, done properly
  and nothing left half finished.
- Card: the companion reads files with READZ; the meter packs each piece of up to 4 KiB with deflate at the highest
  setting (owner 2026-11-09, "max compression level": the search of zlib's level 9 and Huffman codes built for each
  piece, or the fixed code when that is shorter) and sends it only when that is shorter; the companion unpacks and
  checks the CRC-32 of the original bytes.
- Updates: the companion packs the image in pieces of 2 KiB (deflate, about 64 % of the firmware image); the meter's page
  Ld (F-1.32) and the bootloader's update mode (B-1.15) unpack each piece and handle its bytes exactly as before, so the
  checks at the end (CRC-32 of the file or of the flash, image check, firmware mark) are unchanged.  A damaged stream ends
  the transfer with LdE10 (page Ld) or LdE 7 (update mode, which stays in update mode).  Older firmware and bootloaders
  refuse the packed START before anything is erased, and the companion sends them the plain transfer.
- Measured in the emulator (2026-11-09): a log file of 28268 bytes packed by the meter to 4001 (14.2 %; 23.9 % with the
  first packer, the fixed code only); the F-1.32 image in 500 packets instead of 778 on page Ld; through the bootloader
  66.8 s instead of 100.1 s (487 packets instead of 764).
- Test: emulator `test_packed.py` (Z1..Z5: the meter's packed bytes equal those of the reference model
  `emulator/tools/zdyn.py` in every window), bootloader `test_bootloader.py` B10..B12, companion tests; HARDWARE_TEST 51.
- Fault found 2026-12-18 (ZF-1, reading BLE112.BIN over Bluetooth): F-1.32 .. F-1.46 built the fixed code from 286
  literal / length lengths instead of the 288 of RFC 1951 3.2.6, so in a fixed block literals 144..147 gave an invalid
  stream and 148..255 decoded as the literal minus 4.  The companion's CRC-32 check refused every such window, so no
  wrong file was written; the download stopped instead.  The fixed code is now built from 288 lengths (src/sys/zdef.s
  zd_fixlen288; test_packed.py Z5 HIGH1 / HIGH2), and the companion reads a window plain when its packed form fails
  the CRC-32 three times (card.py PackedMismatch), so meters with the old firmware download such files too.

### 2.38 Continuity with a threshold and hysteresis of your own (implemented, IMP-64, F-1.33)
- Request (owner, 2026-11-09): a continuity option that picks the threshold, beeps on a short or on an open, with about
  5 ohm of hysteresis; beep-on-open finds intermittent connections (it sounds when the connection breaks); a user-set
  threshold and hysteresis.  Owner's choice (a): 1 ohm steps 1..500 ohm, a two-byte Bluetooth setting; EEPROM
  0x02D..0x02F approved ("ok just don't break calibration").
- Where: the threshold page (item 10 in BEEP) has two more codes, `DNUSr` (code 16, after `DN300`: tone at or below the
  threshold, a short) and `UPUSr` (code 17, after `UP300`: tone at or above it, an open).  While one of them is chosen
  the BEEP walk shows two pages after `bH`: `th` (item 45, the threshold, `th  1` .. `th500` ohm) and `HY` (item 46, the
  hysteresis, `HY 0.1` .. `HY25.0` ohm, default `HY 5.0`).  REL and PEAK step by 1 ohm or 0.1 ohm and wrap around; holding
  the key repeats faster (the key auto-repeat of every page).
- What it does: the tone starts at the threshold T and, once on, stays on up to T + H (`DNUSr`) or down to T - H
  (`UPUSr`, at least 0.01 ohm), the same rule as the fixed thresholds (`mres/beep.s` `fn_08007940`, `set/cu.s`
  `set_cu_thr`).  The 16 fixed codes, the per-conversion decision (IMP-04) and the hold time `bH` are unchanged.  An
  open input reads above 1119 ohm in BEEP (emulator, 2026-11-09), so `UPUSr` up to 500 ohm sounds on every open.
- Storage: 0x02D..0x02E the threshold (u16 big endian; 0 or above 500 reads as 30 ohm), 0x02F the hysteresis in tenths
  of an ohm (0 or above 250 reads as 5.0 ohm), 0x014 the code (0..17).  The word 0x02C..0x02F holds only these and the
  chirp byte 0x02C (EEPROM_MAP.md 4.1); the NVM allow table gained exactly these three bytes.
- Bluetooth: the status frame sends the codes as 0xBA / 0xBB with the threshold in ohm in the value bytes.  The remote
  settings (2.11) offer 0x02F as a one-byte setting and 0x02D through new two-byte forms (GET start max flags = 1, PUT
  id value(2)); older companions see neither the two-byte forms nor 0x02D.
- Test: emulator `test_cont_user.py` (T1 decision of all 18 codes, T2 load and defaults, T3 pages and saves with the
  whole EEPROM compared, T4 status frame, T5 remote settings), `test_bft_settings.py`, companion tests; HARDWARE_TEST 52.

### 2.39 Meter API over Bluetooth (implemented, IMP-65, F-1.33)
- Request (owner, 2026-11-09): "make yourself a interface in the meter that can directly choose the settings and allow
  inputs directly"; "its like a meter api with all commands in it you can run".  Found in the continuity meter test: in
  BEEP every SETUP page sends the threshold code in the status frame, so a script cannot tell which page is shown, and
  every setting needed the walk to page Ld.
- Packets: the B5 5B packets of the file transfer (2.11) with at most 4 payload bytes are taken on every screen; the key /
  clock parser of the USART2 handler collects them (first byte 0xB5) and drops a packet cut short after 100 ms without a
  byte.  Requests: GET 0x16 and PUT 0x17 as on page Ld; WHERE 0x1B (dial position, meter_mode, set_item, set_edit,
  flags: page Ld, logging, MEM view, calibration mode, MIN/MAX, power-on window, restart due); SHOW 0x1C item (the same
  steps as SETUP presses, `fn_08015410`, and on SEt what a long SETUP does for a meter-walk page; a page that does not
  exist in the present function answers 0x22 and the meter walks back).  WHERE and SHOW also work on page Ld.
- Refusals (status 3): calibration mode; for PUT and SHOW also logging, the MEM view, the power-on window (where short
  SETUP does not walk either) and a page being edited.
- The logging interval 0x018 (0..999 s) is a two-byte setting (GET flags 1, the 4-byte PUT); its save is the page's own
  (`fn_08015AC0` action 100: EEPROM 0x018..0x019 big endian, already in the NVM allow table).
- Host: `emulator/tools/btft.py` (`where_packet`, `show_packet`, `parse_where`), `emulator/tools/meter_api.py` (command
  line over Bluetooth).  The companion is not changed (owner 2026-11-09).
- Test: emulator `test_meter_api.py` (WHERE, SHOW against the keys in six functions, refusals, the parser with 0xF4 /
  0xF8 / 0xFD / 0xFE inside a packet and a cut packet, PUT of 0x018 with the whole EEPROM compared, page Ld),
  `test_bft_settings.py`, `test_cont_user.py`.

### 2.40 Battery type, battery voltage and low-battery beep at power-on (implemented, IMP-67; GitHub issue 36)
- Request (GitHub issue 36): a setting for the battery type (alkaline or NiMH), the battery voltage shown at power-on and a
  low-battery warning at power-on.  Owner decisions 2026-11-10: byte 0x023 approved; the EEPROM write refusal stays at 4.1 V
  for both types; the text and the beep also after an auto power-off wake; never in calibration mode or date-code mode; the
  beep follows the buzzer setting; the V sign lights with the text; the page texts `bAtAL` and `bAtnH`.
- Facts: v2.05 shows low battery by the symbol only, after about 2.3 s (11 readings of 200 ms, `pwr/battery.s`), with no
  beep and no message.  The font has no M, so NiMH is `nH` (`lcd/font.s`).
- Where: the page `bAt` (item 47) right after the battery page in the meter walk (1 -> 47 -> 2); the value is on the sub
  display (`bAtAL` alkaline, default; `bAtnH` NiMH).  Long SETUP starts the edit (blinks), REL or PEAK switches, long SETUP
  saves, SETUP short leaves without saving (the saved type acts again at the next reading), the edit timeout re-reads the
  EEPROM.
- Two flags: 0x200080F9 stays "below 4.1 V" for both types (it gates every EEPROM write, `nvm/nvm.s`, and the bootloader
  update, `ble/bft.s`; a NiMH owner at 4.5 V can still change the setting back).  A new flag `pwr_bat_warn` (below 4.1 V
  alkaline, below 4.7 V NiMH) feeds the debounce of the symbol 0x2000803B, so the symbol, the logging refusal and stop
  (`LoBAt`) and the Bluetooth low-battery bit follow the type.  For alkaline the two flags are equal: the behaviour is that
  of v2.05.
- Battery text: when the power-on window closes with the version on the display (also after an auto power-off wake), the
  sub display shows only the trimmed voltage, `  4.95`, with the V sign (owner 2026-11-10: "it does not need to say bA
  only the voltage") for 2 s (10 readings), as long as the version before it (owner: "the same duration"), held the way
  the version is held (`ui/refresh.s` `ui_bat_service`: the refresh skips its sub-display blocks) and drawn again at every
  reading.  It ends at once with any key press, a change of the mode by the dial, a SETUP page, a log message or the MEM
  view; then the live sub display and its units are redrawn.  It is shown in every function, also on the item-10 default
  page of the AC and current functions (owner 2026-11-10: the first form left them out and was not seen on a meter whose V
  position was ACV), but not in the VA functions (their V / A alternation draws the sub display directly), in
  calibration mode or in date-code mode.
- Beep: at the same moment, with the warning flag set (the mean of the readings of the window), the symbol is set at once
  and the double beep of a measurement function sounds once (`bzb_func_double`: silent with the buzzer off, sounding with
  `qUiEt`); never in calibration mode or date-code mode.  The combinations of the window are not disturbed: the text and the
  beep start after it.
- Storage: byte 0x023 (0 alkaline, 1 NiMH; any other value reads as alkaline and is left as found); it lies in the
  `cal.bin` range, so a backup carries it (EEPROM_MAP.md 4.1).  Bluetooth: remote setting id 0x023 (0..1), SHOW 47; older
  companions see one more unknown id.
- Test: emulator `test_battery_type.py` (the page and its saves with the whole EEPROM compared, the display and its ends,
  the service states, the beep and the symbol per type and voltage, the buzzer setting), `test_setup_walks.py`,
  `test_bft_settings.py`, `test_meter_api.py`.

### 2.41 Current clamp mode (implemented, IMP-68, F-1.35; GitHub issue 39)
- Request (GitHub issue 39): read a current clamp with a voltage output (a Hall clamp, a shunt with an amplifier) in the voltage
  modes and see amperes.  Owner decisions 2026-11-13: the design below; the setting `1 V per A` as well; bits 7..5 of the free
  EEPROM byte 0x020 for it.
- Where: the SETUP page `CLP`, item 48, offered in DCV, ACV, DCmV and ACmV only (after `dSP`, before `Lt`).  The main display
  shows the name `CLP` while the page is selected and the sub display shows the setting, right-aligned: `oFF` (default), `1`,
  `10`, `100`, `1000`, the millivolts the clamp gives per ampere.  Long SETUP starts the edit (the sub display blinks), REL
  steps up, PEAK steps down (wrapping), long SETUP saves, SETUP short leaves without a save, the edit timeout re-reads the EEPROM.
- What is shown: the reading D keeps its counts and range; with a setting the main display shows the current of the clamp, the
  volts divided by the setting.  The decimal point moves: with d the places of the voltage range (`decimal_position_for_mode_range`),
  the places of the current are d' = d + k - 4 in DCV and ACV, d' = d + k - 1 in DCmV and ACmV (k = 1..4 for 1, 10, 100, 1000 mV
  per A).  0 <= d' <= 4: the same digits with the point at d', unit A.  d' > 4: unit mA, the point at d' - 3.  d' < 0: the
  current does not fit the five digits and the main display shows ` OFL ` (the meter's own overload text; the overload flag is not
  set, the reading is valid).  The V sign is replaced by A (and the m of DCmV and ACmV by m for mA only); the AC / DC signs, the HV
  sign, the bargraph and its labels, the sub display are as in the voltage mode.  Examples: DCV range 0 (d = 4) 0.2534 V at 10 mV per
  A shows 25.34 A; DCmV range 1 (d = 2) 253.40 mV at 1 mV per A shows 253.40 A; DCmV range 0 (d = 3) 50.000 mV at 100 mV per A shows
  500.00 mA; DCV range 3 (d = 1) at 1 mV per A shows ` OFL `.
- What does not change: the measurement, the counts D, MIN/MAX, statistics, PEAK, the limit test and the BLE value 0x20007D70 stay in
  volts.  REL shows the difference in amperes; HOLD keeps the amperes; REL in percent (`rEL-P`) shows the percent view, as in 2.3.  The
  pages that take the main digits (`Sd`, `tHI`, `tLo`, `HUnt`, `CHIrP`, `CLP`) and the MEM view and calibration mode show volts.  Other
  modes are not affected.
- Bluetooth: byte 13 of the status frame 0xF2 carries the setting in bits 7..5 (0 off, a mode other than DCV, ACV, DCmV, ACmV, or
  a display that shows no amperes (`Sd`, `tHI`, `tLo`, `HUnt`, `CHIrP`, `CLP`, the MEM view, calibration mode, REL in percent);
  1..4 = 1, 10, 100, 1000 mV per A),
  bits 4..0 as before; mode, range, counts, sign and overload bytes still describe the volts.  An
  app computes d' and the unit by the rule above (old apps ignore the bits and show correct volts).  Remote setting id 0x020 now
  carries the setting in bits 7..5 too (0..159; a PUT states the whole byte, so a value below 0x20 switches the clamp off; codes
  5..7 are refused), SHOW 48 reaches the page in the four modes.
- SD card (`log/csv.s`): with a setting the main reading of the four modes is written as a current: unit `A` or `mA` and the value
  with d' places (mA: d' - 3); with d' < 0 the six digits of the counts followed by -d' zeros (the value in amperes as an integer);
  the function column names the voltage mode, the sub readings are unchanged and the MAX and MIN rows follow the same rule.
- How: `ui/clamp.s` (`ui_clamp_show` replaces `lcd_show_value_pos5_9` in the three draws of D in `ui/refresh.s` and the four held draws
  of the REL key in `key/short.s`; `ui_clamp_point` for the point of a new range; `ui_clamp_kind` for the unit signs, applied by
  `ui_relpct_mask` at every full commit), `set/clp.s` (the page), `ui/hunt.s` (the name on the main display), `set/relp.s` (load and
  RAM copy `set_clamp_code`), `ble/packet.s` (byte 13), `log/csv.s` (`log_write_value_main`, `log_write_unit_main`).
- Storage: bits 7..5 of 0x020 (EEPROM_MAP.md 4.1); 5..7 and an erased byte read as off; the other pages of the byte keep the bits.
- Test: emulator `test_clamp.py` (the display, the point and the signs in the four modes at two ranges and all settings, the frame
  byte, HOLD, REL, the page and its saves with the whole EEPROM compared, the log file), `test_bft_settings.py`, `test_setup_walks.py`,
  `test_meter_api.py`.

### 2.42 Card reads: end flags kept, read stalls ended and retried (implemented, IMP-69, F-1.39 and bootloader B-1.18)
- Found (owner 2026-12-13, a meter with the BLE112 module, a 128 GB SDXC card with one 8 GB FAT32 partition): a download
  of EEVBlog.bin (185776 bytes) over page Ld stopped after 64 KB; the meter's STATUS values showed the card answering
  CMD13 with 0x00000B00 (state data, READY_FOR_DATA) for the whole poll of 268 ticks of 10 ms, then FatFs result 1.  A
  second download of the same file worked, and STATUS 12 (reads taken on the hardware counters) went from 3 to 10.
- Cause of STATUS 12 (proven in the emulator): `disk_read` polls CMD13 after each block; `sd_send_status` (port of v2.05
  0x08023408) cleared SDIO_ICR 0x5FF after the answer, which includes DATAEND and DBCKEND, so when the SDIO interrupt
  (IRQ45) had not yet run, the flags it reads were gone, the end wait ran out and the block was taken on the hardware
  counters.  With IRQ45 held back by 0 / 40 / 300 / 3000 cycles in the emulator, STATUS 12 counted 0 / 4 / 19 / 21.
  Fix: CMD13 clears only the command flags (mask 0xC5, `sd_cmd_resp1_keep`); every DPSM start already clears 0x5FF first.
- The stall itself (the card stays in the data state): its cause on the card side is not known.  `disk_read` now ends
  such a read once per sector: all SDIO interrupt sources masked, DPSM and DMA2 channel 4 off, the receive FIFO emptied,
  CMD12, the flags and IRQ45 pending cleared, CMD13 polled to the transfer state, then the sector is read again.  A
  second stall of the same sector fails the read as before (0x101, FatFs result 1).  Counter: `sd_dg_stop`, page Ld
  STATUS 56 (BFT_DIAG_N 57; in the HY_DIAG build, whose own values keep 56 .. 167, STATUS 168 and BFT_DIAG_N 169).  `sd_stop_transfer` is
  now assembled in the read-only build too, so the bootloader's card reads (B-1.18) get the same recovery.
- Calibration, serial and options: nothing here writes the EEPROM; only SDIO, DMA2 channel 4 and NVIC registers.
- Test: emulator `test_sd_read_stall.py` (R1 IRQ45 held back 300 cycles: an 8192-byte READ with STATUS 12 unchanged;
  R2 one stall: the READ works, STATUS 56 0 -> 1, STATUS 2 unchanged; R3 two stalls of one sector: the READ fails,
  STATUS 2 + 1, the next READ works; R4 the data EEPROM unchanged).  F-1.38 fails R1 (STATUS 12 0 -> 18) and R2.
- Meter test (owner's meter, F-1.39, the same card, 2026-12-13): download 1 of EEVBlog.bin correct with STATUS 2 / 12 /
  56 = 0 / 0 / 0 (the end flag fix works on the meter: F-1.38 had 3 -> 10 on STATUS 12).  Download 2 failed after 400 s:
  STATUS 2 = 1, 3 = 0x101, 56 = 1, the stall's state (values 7..11): no data end, no DMA end, CNDTR 128, DCOUNT 512 (no
  byte of the block arrived), card 0x00000B00 for 267 ticks.  So the stall recovery did not carry that read through;
  which of the two 0x101 paths ended it (the retried sector stalled again, or the card did not come back to the transfer
  state after CMD12) is not recorded in F-1.39.  F-1.40 gives the two paths their own codes and records the SDIO
  registers at the stall (IMP-70).

### 2.43 Card read stall diagnosis (implemented, IMP-70, F-1.40; the bootloader B-1.18 unchanged)
- Why: the meter test of 2.42 ended a download with 0x101, and F-1.39 writes 0x101 on two paths: the retried sector
  stalled again, or the card did not come back to the transfer state after CMD12.  What the SDIO block did at the stall
  (data path armed, interrupt sources, clock and bus width) was not recorded.
- Change (production build only; `.if !SD_READ_ONLY` in `sd/diskio.s`, so the bootloader image is the same, sha256
  checked after make): the CMD13 poll after CMD12 that runs out writes reason 4 (STATUS 3 reads 0x0401, the op in its
  low byte); 0x101 (STATUS 3 0x0101) is now only the second stall of a sector.  At each stall, before the abort,
  `sd_dg_stall_regs` keeps the low 16 bits of SDIO_POWER, CLKCR, DCTRL, DLEN, STA, FIFOCNT, MASK, the high 16 bits of
  DTIMER and DMA2 channel 4 CCR; `sd_read_abort` keeps the CMD12 result of `sd_stop_transfer` (0 answered, 1 CRC,
  3 no answer, 0x10 wrong index), SDIO_RESPCMD and SDIO_RESP1 after it.  Page Ld STATUS 57 .. 69 in that order
  (BFT_DIAG_N 70; HY_DIAG build 169 .. 181, 182).  A second stall of the same sector replaces the values of the first.
  No register with a read side effect is read (SDIO_FIFO is not).
- Calibration, serial and options: register reads and halfword stores into `.bss_port.sddiag` (zeroed at reset), no
  EEPROM path.
- Companion: the diagnosis report names reason 4 and shows STATUS 57 .. 69 (F-1.40 and newer); iPhone and Android
  name reason 4.
- Test: emulator `test_sd_read_stall.py`: R2 checks the stall values (SDIO_POWER 3, DCTRL 0x9B, DLEN 512, no data
  error flag, DMA channel enabled; CMD12 error 0, RESPCMD 12, R1 state data); R3 STATUS 3 = 0x0101; R5 (card fault
  `stop_ignored`: the card answers CMD12 but stays in the data state) STATUS 3 = 0x0401.  The same build with only the
  reason 4 branch removed fails R5 (0x0101).

### 2.44 Link 2: a second 0xA8 no longer stops the meter's transmission (implemented, IMP-71, F-1.41)
- Found (owner's meter, F-1.40, companion 1.3.11, 2026-12-13): right after a firmware update the companion switched link
  2 on, missed the echo of 0xA8 and sent 0xA8 again; from then on the meter sent no byte at all, also to the
  companion's next connection, until a clean disconnect (0xFD).  Emulator: after the second 0xA8, 0 bytes in 5 s.
- Cause (`ble/link2.s`): `l2_request` set `l2_req` also while link 2 was on; `l2_step` then waited for an empty answer
  queue before `l2_start`, but while link 2 runs only `l2_build_text`, after that wait, empties the queue.  No block,
  no byte, for ever; 0xFE kept the meter's watch fed, so it never reset the module; only `l2_off` (0xFD, Bluetooth off
  and on) ended it.  Firmware F-1.31 to F-1.40.
- Fix: `l2_request` with the interrupts masked: link 2 off as before (`l2_req`); link 2 on: only `l2_state_due` (a
  STATE block next, for a companion with a new decoder), the echo leaves in a TEXT block as any answer.
- Companion 1.3.11, iPhone and Android apps: 0xA8 is sent again only when plain status frames show that the meter's
  link 2 is off, never while link 2 blocks arrive or when nothing arrives; the dead-link reconnect sends 0xFD first,
  which frees a meter with F-1.31 to F-1.40 caught in the state.
- Calibration, serial and options: not touched (link 2 RAM bytes only).
- Test: emulator `test_link2.py` L11: a second 0xA8 while link 2 runs: 21 blocks in 3 s, its echo in a TEXT block, a
  STATE, then a 0x90 answered; the F-1.40 link code fails L11 (0 bytes in 3 s).  Companion tests: no second 0xA8 while
  blocks arrive, a second 0xA8 when plain frames show the first was lost, none into silence; 0xFD before the dead-link
  reconnect, none on page Ld or in the bootloader.

### 2.45 Supply dip counter (implemented, IMP-72, F-1.42; the bootloader B-1.18 unchanged)
- Found (owner's meters, 2026-12-13): the read stalls of F-1.38 .. F-1.41 follow one 128 GB card in the meter with the
  old Bluetooth module (BLE112); the owner reports that the newer revision does not show them.  The card's supply VDD_P
  (CN4 pin 4) is the output of U2 NJU7200U33 through R10 (0 ohm), shared with the MCU and, through Q7, the Bluetooth
  module.  On the rail (121GW_circuit_diagram.pdf): C116 100 nF at the card, C10 10 uF and C11 100 nF at U2's output,
  the MCU's 100 nF capacitors (C35, C36, C89, C90 among them); U2's input is B+ (the 6 V battery) with C8 10 uF and C9
  100 nF.  The NJU7200 is rated for 15 mA output current (Nisshinbo product page; 100 mA is its absolute maximum, not
  an operating rating); its +3.3 V table gives load regulation only from 1 to 20 mA (at most 120 mV) and a dropout of
  0.33 V typical, 0.80 V maximum at 10 mA; an SD card may draw up to 150 mA while reading (a card maker's datasheet).
  No scope is at hand, so nobody has seen the supply during a stall.  F-1.42 counted no dip (2.46).
- What the meter counts (`sd/diskio.s`, production build only): the PVD of the MCU compares VDD_P with one of three
  levels (PLS 2.7 / 2.9 / 3.1 V, RM0038 5.4.1; datasheet typical falling thresholds 2.64 / 2.83 / 3.05 V), rotated
  from one sector or window to the next.  A dip is EXTI line 16's pending bit (a fall below the level) or PVDO at the
  start or end.  Six categories: card read, card write, and 1 s windows without card access, each with the Bluetooth
  module supply (PF15, BT_CTL) off or on.  Counters since the reset, u16, saturating.
- Page Ld STATUS: 70 + 3c + l watched, 88 + 3c + l of them with a dip (category c 0..5, level l 0..2), 106 the last
  stalled sector (level bits 1:0, category 4:2, dip 8, PVDO at its end 9, not watched 15, bit 14 set), 107 sectors not
  watched (PVD just switched on, or VREFINT not ready after STOP).  HY_DIAG build: 182 .. 219.
- No-card-access windows: started from the 10 ms step of the main loop; a window opens one tick after the last level
  change (time for the PVD to settle at the new level), lasts 100 ticks, and is dropped uncounted by any card access
  (sector, card start-up, card power-off), by the STOP preparation, or when PF15 changed during it.
- STOP: the line-16 interrupt line is off and its pending bit clear before STOP (`brd/stop.s` `sd_pv_drop`), so that a
  latched dip cannot end the STOP wait (it waits for EXTI_PR & EXTI_IMR).
- Companion: the diagnosis report shows STATUS 70 .. 107 per category (F-1.42 and newer); iPhone and Android apps
  show values 0 .. 25 and 56 only, as before.
- Calibration, serial and options: not touched (RAM counters only, EEPROM not written).

### 2.46 Card reads in ST's order (implemented, IMP-73, F-1.43; the bootloader B-1.18 unchanged)
- Found (2026-12-14): the 128 GB card stalls on F-1.42 with no supply dip counted (3 downloads, 0 dips at 2.7 / 2.9 /
  3.1 V while reading).  The block read is v2.05's copy of ST's SPL V3.5.0 SD_ReadBlock: the receiver is armed before
  CMD17, but the SDIO interrupts, DMAEN and DMA2 channel 4 come only after CMD17's answer has been polled; hardware
  flow control is off (CLKCR 0x0101), so a card that starts sending at once fills the 32-word FIFO with nothing
  draining it.  ST's later driver (stm324xg_eval_sdio_sd.c V1.1.1, 2013) sets up the interrupts and the DMA before
  CMD16; a community.st.com thread on the V3.5.0 examples reports transfers that stop with words left in the FIFO
  when time passes between CMD17 and the DMA setup.
- `sd/sdcard.s` `sd_read_block` (production build only): every static SDIO flag cleared (ICR 0x7FF) and words left in
  the receive FIFO by an errored block dropped; interrupts, DMAEN and DMA2 channel 4 set up; CMD16; data path; CMD17.
  The answers of CMD16 / CMD17 clear only the command flags (as CMD13, IMP-34).  An error answer switches the
  interrupts, data path and DMA channel off again and `disk_read` fails the sector with reason 5 (STATUS 3 = 0x0501)
  at once instead of waiting out the end polls (v2.05 recorded those as reason 3).
- Bootloader: `.if SD_READ_ONLY` keeps v2.05's body byte for byte; its image keeps B-1.18's sha256.
- Companion, iPhone and Android name reason 5.  Emulator `test_sd_read_stall.py` R8: at every CMD17 DMAEN, MASK
  0x32A, DMA2 channel 4 enabled with CNDTR 128; a card with read latency 0 and the CPU held 1 ms at CMD17 reads clean
  (F-1.42: FIFO overrun); a block with a CRC error, then a clean read of correct data.
- Calibration, serial and options: not touched.

### 2.47 What the card said while a read stalled (implemented, IMP-74, F-1.44; the bootloader B-1.18 unchanged)
- Found (2026-12-14, F-1.43, 128 GB card): read stalls still happen, and all of them are ended and read again, but now
  with the whole block in the meter (STA DBCKEND only, FIFOCNT 0, MASK 0) while the card answers CMD12 with state data.
  The SD Physical Layer Simplified Specification 6.00 (4.3.3) says the card returns to the transfer state after a
  CMD17 block.  The stall snapshot (2.44) kept only CMD12's answer; what the card answered to the CMD13 polls was lost:
  `sd_get_state` keeps a card status only when it has no error bit, and most error bits clear when they are read.
- `sd/diskio.s` (production build only): at every poll of a block whose answer is CMD13's (SDIO_RESPCMD 13) the card
  status (SDIO_RESP1) is ORed into a word, the first one kept, the answers and the failed polls (sd_get_status 2)
  counted; at a stall these and the sector go into the snapshot: STATUS 108 / 109 the OR, 110 / 111 the first status,
  112 polls with an answer, 113 failed polls, 114 / 115 the sector (HY_DIAG build: 220 .. 227).  A CMD13 without an
  answer leaves the previous answer in the registers; it counts again and adds nothing new to the OR.
- Companion and emulator `btft.py`: each status with its state and the name of every set bit (PLS 6.00 Table 4-42).
  Emulator: card fault `status_err` (the next CMD13 answers carry ERROR); `test_sd_read_stall.py` R2 checks the OR,
  the first status, the counts and the sector against the stalled CMD17.
- Bootloader: everything under `.if !SD_READ_ONLY`; its image keeps B-1.18's sha256.
- Calibration, serial and options: not touched (the new variables are in `.bss_port`, zero at every reset).

### 2.48 No status question while the card sends a block (implemented, IMP-75, F-1.45; the bootloader B-1.18 unchanged)
- Found (2026-12-15, F-1.44, 128 GB card, sector 9304): at a read stall the meter had the whole block (data end and DMA
  end seen, nothing left to move) while the card answered every one of 65535+ CMD13 polls with state data and no
  error bit, then CMD12 in state data; the sector read again correctly.  The SD specification (PLS 6.00 4.3.3) has the
  card return to the transfer state by itself after a CMD17 block.  The meter sent its first CMD13 right after CMD17's
  answer, while the card was still sending; ST's drivers (stm32l152d_eval_sdio_sd.c V1.0.1, SD_WaitReadOperation)
  wait for the end of the block first, and Linux does not ask the card's status after a read.
- `sd/diskio.s` (production build only): `sd_read_wait` after CMD17's answer waits, sending nothing, until the SDIO
  data end and the DMA end are both seen or an SDIO data error comes, for at most 250 ms (25 ticks of 10 ms; above
  the 100 ms SDHC / SDXC read access limit of PLS 6.00 4.6.2.1) with a poll backstop; then the CMD13 polling, the end
  wait and the stall handling (CMD12, the sector read again) run as before.  STATUS 116 counts the blocks whose end
  did not come within the 250 ms (HY_DIAG build: 228): a card that sends nothing, or a lost data-end / DMA-end
  interrupt (such a block then also goes through the end wait as before).  The polling start (sd_dg_t0) is taken
  after the wait, so the ticks of a failure (diagnosis value 15) no longer include it.
- Companion and emulator `btft.py`: STATUS 116 in the diagnosis text.  Emulator: card fault `read_hang` (the block sent
  completely, the card stays in the data state), counter `cmd13_in_data` (CMD13 received in the data state);
  `test_sd_read_stall.py`: R1 / R8 no CMD13 during a block, R2 / R3 STATUS 116 counts the blocks that never came, R9 a
  hanging card ended by CMD12 with STATUS 116 unchanged.
- Bootloader: everything under `.if !SD_READ_ONLY`; its image keeps B-1.18's sha256 (its own read path keeps v2.05's
  order).
- Calibration, serial and options: not touched (`sd_dg_rwait` is in `.bss_port`, zero at every reset).
- Meter test (2026-12-15, F-1.45 / B-1.18, 128 GB card): 10 downloads of EEVBlog.bin, all 10 equal to the card's
  file (731 - 746 s); STATUS 56 (read stalls) and STATUS 116 both 0 after each, STATUS 2 = 0.  Before: F-1.44 1 stall
  in 6 downloads, F-1.43 4 stalls in 3.

### 2.49 BLE112 bodge: hardware flow control and module flash read-out (implemented, BW-2 / BW-3 / BW-6 / BW-9; run on the owner's meter 2026-12-17 / 2026-12-18)
- Hardware (owner 2026-12-15, `reports/ble112_bodge_wiring.png`): five wires and one cut on meters with the Bluegiga
  BLE112-A module (chip antenna; BLE112 data sheet v1.48: one pinout for the -A, -E and -N modules, RF pin 31 not
  connected on -A), no resistors; wires stay off the antenna's copper clearance area (data sheet 5.3): module RTS -> PD3 (pin 117, USART2_CTS AF7), module CTS -> PD4 (pin 118, USART2_RTS AF7),
  module RESET -> PE14, debug clock DC (P2_2) -> PF12 (pin 50), debug data DD (P2_1) -> PA0 (pin 34).  The public dump
  of the module's firmware has its UART at 19200 baud with flow control on, so the module drives RTS and honours CTS.
- `ble/usart.s` (BW-2): USART2 with CR3 CTSE and RTSE.  PD4 is a push-pull output driving 0 before the module supply
  PF15 rises, then AF7; PD3 AF7 with pull-down, so on an unmodified meter (PD3 open) CTS reads "clear" and nothing
  changes.  `ble_cts_guard` (TIM2, every 500 ms): a byte held by CTS for three ticks in a row with no CTS toggle in
  between turns CTSE off for the rest of that link (STATUS 119 counts it); a module that pauses and resumes keeps
  flow control.  Before every system clock switch (`sys/clock.s`) the transmitter is drained: a byte still held is
  sent with CTSE off for that byte (STATUS 118); the pump starts a byte only while RCC_CFGR SW and SWS both name MSI,
  so no byte leaves the line at a clock it was not timed for.  STATUS 117 counts CTS toggles.  Bluetooth off: PD3, PD4, PD5 analog.
- `ble/bledump.s` + `brd/ccdbg.s` (BW-3): key code 0xB3 reads the module's whole flash to `0:BLE112.BIN` over the
  CC2540 debug interface (TI SWRU191D chapter 3): GET_CHIP_ID first (CHIP_ERASE is disabled from then on until a
  reset), READ_STATUS (a locked chip is left alone), CHIPINFO0 for the size, bank 0 from the common area 0x0000-0x7FFF,
  every further bank through FMAP at 0x8000, byte by byte with MOVC.
  Only commands 0x68, 0x34 and DEBUG_INSTR are ever sent; erase, write and config command bytes are rejected at
  assembly time.  Result in STATUS 120: 1 done, 2 not a CC2540, 3 locked, 4 card error, 5 no answer (unmodified
  meter), 6 refused (page Ld active or Bluetooth off), 7 size; STATUS 121 chip ID, 122 CHIPINFO0.  The module is then
  power-cycled and the link comes up again.  DD hand-over: the DD pin turns to input four instructions after the DC
  falling edge where the chip takes DD, with interrupts masked (bounded to 16 core cycles by the emulator test).
- Role map (BW-9, owner 2026-12-17: "switch the lines around on the fly"): key codes 0xB6..0xBB run the same read-out
  with map 0..5, which puts RESET, DC and DD on PE14 / PF12 / PA0 in every order (0xB3 = 0xB6 = map 0: RESET PE14,
  DC PF12, DD PA0; 0xB7 PE14 / PA0 / PF12; 0xB8 PF12 / PE14 / PA0; 0xB9 PF12 / PA0 / PE14; 0xBA PA0 / PE14 / PF12;
  0xBB PA0 / PF12 / PE14).  Each run writes the output type and speed of all three pins (the DD pin push-pull at 40
  MHz; before BW-9 PA0 kept its reset speed, the 400 kHz class).  STATUS 123: pin levels, nibble k = bit 0 PE14,
  bit 1 PF12, bit 2 PA0, bit 3 taken: 0 after the RESET release that follows the two DC pulses, 1 DD at the first
  ready check of GET_CHIP_ID, 2 at the end with RESET low and DC / DD pulled down, 3 with all three pulled down (the
  module running).  A pin on R60 (1k) reads 1 pulled down, an open wire 0.  STATUS 124: the map of the last run.
- Bootloader (BW-6): `bl_reset` drives PD4 low before its early PF15 high (B-1.16), `bl_ble_on` again before the link.
- Calibration, serial and options: not touched (new RAM in `.bss_port`; the read-out writes only the card file).
- Emulator: USART CTS / RTS model (`emu/periph/usart.py`), safety rule for the DD hand-over (`emu/safety.py`);
  `test_flow.py` F1..F14 (CC2540 debug model of 128 KB and 32 KB, file equal to its flash; CTS pausing often keeps
  flow control; the model wired as role maps 1 and 3 read with keys 0xB7 and 0xB9), `test_bootloader.py` B10 PD4 check.
- The wait between the last command bit and a valid DD ready level (tdir_change) has no value in the CC2540
  datasheet's AC table; the firmware samples 15 instructions after the edge, and the read-out on the owner's meter
  (2026-12-18, proven.md) ran with it.  Flow control ran on the owner's meter 2026-12-17 (proven.md).

### 2.50 BLE112 at 115200 baud on the bodged meter (BM-1t run on the owner's meter, proven.md 2026-12-18; BM-1n page 62 write built, not run on the meter; build switch only)
- Owner decision 2026-12-18 ("Build switch, my meter"): `BLE_BAUD_PROBE` in `src/inc/config.inc`, default 0.  The
  release build (0) is the link of 2.49: 19200, the module is not touched at power-on and there is no write command.
  The owner's meter runs the image built with `make BLE_BAUD_PROBE=1` (the Makefile's switch mechanism; the objects go
  to `build/obj/BLE_BAUD_PROBE=1`, the image to `build/EEVBlog.bin` as for every build).  Design: `design.md` "BM-1t
  design", "Critique (BM-1t)", "BM-1t revised".
- Baud probe (D1, `ble/blewrite.s` bb_probe, called once by `sys/main.s` after `lcd_init`): over the debug interface
  with role map 0 the module's two UART set-up records 0x1FF07..0x1FF09 and 0x1FF31..0x1FF33 (U1UCR, BAUD_E,
  BAUD_M each) are read; BAUD_E / BAUD_M 0B D8 in both records selects 115200, 09 3B in both 19200, any other pair,
  two different pairs or any failure 19200.  RESET stays low from the read to the module's
  power-off, no level steps.  The answer stays in RAM (`ble_baud_fast`); a wake from auto power-off does not read again.
  `ble/usart.s` usart2_init_pf15_high (renamed from usart2_init_19200_pf15_high, callers `ble/commands.s`
  fn_0800C51A and `ble/bledump.s` bd_run) then gives USART_Init 115200 (BRR 0x24 on MSI) and the byte gap ARR 100
  (96.3 us) instead of 19200 and 597.
- Write (key code 0xB4, F4 42 34 42 34, `ble/blewrite.s` bw_run): every page among 62 (0x1F000..0x1F7FF, GATT data
  and script) and 63 (0x1F800..0x1FFFF, hardware / device data) of the module's flash that differs from `0:BLEW.BIN`,
  page 62 first (BM-1n, design.md "BM-1n design"; before it page 63 only).  Refused unless the card mounts (f_mount
  result 0), `0:BLE112.BIN` (the 0xB3 read-out of this module)
  is on the card with 131072 bytes, the file is 131072 bytes, the chip says 128 KB, the file's 0x1FFF0..0x1FFFF are all
  0xFF, the file's 0x1FFC0..0x1FFFF equal those of `0:BLE112.BIN`, `0:BLE112.BIN` equals the file over
  0x00000..0x18FFF (card file against card file; with the module compare below this ties `0:BLE112.BIN` to the chip on
  the bench; page 62 is left out because the file may change it, pages 50..61 as in the module compare), the battery passes the bootloader-install rule
  (low-battery flag clear, at least 4.80 V), the file equals the module below page 62 (pages 50..61, the stack's data
  store, not compared), any difference in page 62 is taken (no tail rule there), each module byte m in
  0x1FFC0..0x1FFFF equals the file byte f or is a state on the way to it ((m AND f) = f: flash writes only clear bits,
  an erased byte is 0xFF, SWRU191F 6.2), and page 62 or 63 differs (result 13 when neither does).  So a key or address
  that is not this module's is never written, and after a failed erase or write (results 19..25 or 28, or power lost)
  the same file written again repairs pages 62 and 63.  Then WR_CONFIG 0x22, two DMA descriptors in the CC2540 RAM
  (read back), the first page to write of the file into the CC2540 RAM by 8 BURST_WRITE commands of 256 bytes, that
  RAM read back against the file, 20 new battery readings (the whole history of `pwr/battery.s` adc_ch5_process) and
  the battery rule again before the first erase; the marker file `0:BLEW.RUN` created on the card and found there by
  f_stat (else result 4, nothing erased); per page FADDRH = page << 1 (0x7C for 62, 0x7E for 63), FADDRL 0,
  page erase (first FCTL poll after 25 ms), DMA write (first poll after 15 ms), ABORT 0, DMA channel 1 done; when both
  pages differ, page 63 is loaded into the CC2540 RAM and read back the same way in a card session after page 62's
  write, its last 64 bytes in the CC2540 RAM must equal 0x1FFC0..0x1FFFF of `0:BLE112.BIN` with the last 16 all 0xFF,
  and 20 new battery readings and the rule come again before its erase (any of these failing: result 28, page 63 not
  erased); then the whole flash read back against the file; on result 1 (or 13, the module already equal to the file)
  `0:BLEW.RUN` is deleted; the baud probe state from the records read back (when page 63's erase was not sent, from
  the records read by the compare before the write), 19200 after a failure once page 63's erase was sent; power
  cycle, link up.  Power-on repeat (this build only, `ble/blewrite.s` bw_boot, called by `sys/main.s` after the baud
  probe): when `0:BLEW.RUN` is on the card, 20 battery readings, then the same write with the same file, without the
  link (Bluetooth is not on yet) and with the module left off at the end; so a write stopped by a power loss or a
  fault is repeated at the next power-on until it reads back equal.  No card, no FAT volume or no marker: one card
  session and the power-on goes on.  The release build has neither the write nor the marker.  The commands that start the erase and the write and every FCTL poll wait
  up to 3072 ready checks for DD (`brd/ccdbg.s` brd_cc_cmd r1 bits 31:8; at least 55.2 ms on MSI by the instruction
  count in the `ble/blewrite.s` header), the other commands up to 64.  Interrupts are masked while each burst's 258
  bytes are clocked out (8 bursts, card clock 32 MHz): at least 0.959 ms per burst, 30702 cycles from the instruction
  count of `brd/ccdbg.s` cc_out at one cycle per instruction (worked out in the `ble/blewrite.s` header); no
  measurement on the meter.  The first erase poll comes at least 28.3 ms and the first write poll at least 17.0 ms
  after the command (bw_delay_ms at the fastest MSI, 4445962 Hz).  The 20 new battery readings refuse with 14 when
  any of their ADC end-of-conversion waits timed out (`brd/adc.s` brd_adc_eoc_late).  Command bytes are constants checked at assembly time: CHIP_ERASE never,
  WR_CONFIG only as 0x1D 0x22, BURST_WRITE only as 0x81 0x00.  The design names one BURST_WRITE of 2048 bytes (0x80
  0x00) from a 2048-byte meter buffer; `.bss_port` had 0x674 bytes left in the linker map of 2026-12-18 02:46
  (`__bss_port_end` 0x2000B98C, limit 0x2000C000), so the page goes in 256-byte bursts into the same single-mode DMA
  channel of 2048 transfers (SWRU191F 8.2.7).
- STATUS (this build only): 125 low byte the write result, high byte: bit 6 page 62 differs, bit 7 page 63 differs
  (set once the whole-flash compare passed), bits 5:0 the 2 KB page of the difference that stopped it (11, 12, 18,
  24, 27), else the page last worked on (1, 5 from the erase / write step, 19..23, 25, 26, 28), else 0; so 0x7E01 =
  page 62 written, 0xBF01 = page 63 written, 0xFF01 = both;
  126 low byte the probe result, high byte the module's byte at 0x1FF07; 127 the bytes 0x1FF08 << 8 | 0x1FF09.  Write
  results: 1 written and read back equal, 2 not a CC2540, 3 locked, 4 card, 5 no answer, 6 refused, 7 size, 8
  oscillator, 9 file size, 10 file lock bytes, 11 a module byte in 0x1FFC0.. has a 0 bit where the file has a 1, 12
  below page 62 differs, 13 nothing to write, 14 battery (before the compare or after the new readings), 15 clock,
  16 descriptors, 17 DMA channel 0, 18 CC2540 RAM, 26 controller busy, 27 `0:BLE112.BIN` missing (other open errors:
  4), not 131072 bytes, its 0x1FFC0..0x1FFFF not the file's, or not equal to the file over 0x00000..0x18FFF (high
  byte the 2 KB page of the difference) (all these: the module untouched); 19 erase, 20 erase aborted, 21 write, 22
  write aborted, 23 DMA channel 1, 24 read-back differs, 25 read-back not finished, 28 page 62 written and page 63's
  RAM load or its pre-erase FCTL step failed, page 63 not erased (an erase was sent: write the same file or the backup
  again).  Probe results: 1 115200 (both records), 4 19200 (both records), 6 other bytes or the
  records differ, 2 / 3 / 5 / 7 / 8 as above, 9 after a failed write.
- The image for the meter test: `bm1t/a1_115200.bin` of the session scratchpad (the module's backup with 0x1FF08,
  0x1FF09, 0x1FF32, 0x1FF33 changed to 0B D8), copied to the card as `BLEW.BIN`.  BM-1n: `bm1t/a2_115200_notify.bin`
  (a1 with the data characteristic's properties byte at 0x1F708 0x28 -> 0x38, write + notify + indicate; design.md
  "BM-1n design").  Way back: the backup `BLE112.BIN` (key 0xB3) copied as `BLEW.BIN`, key 0xB4 again.
- RAM: `.bss_port.blewrite` (bw_buf 256 bytes, bw_ref 64 bytes and 31 bytes of state, `ble_baud_fast` among them;
  `.bss_port.adc` 4 bytes brd_adc_eoc_late in both builds; `__bss_port_end` 0x2000BD00 with the switch 1, 0x2000BBA0
  with 0, limit 0x2000C000, linker maps of the BM-1n builds 2026-12-18; BM-1n adds no RAM);
  calibration, serial and options stay in the v2.05 RAM below 0x200080FC, which does not move; no EEPROM access.
- Open: CC2540 receive tolerance at 115200 (not published, design.md "BM-1t revised" F); the module's own check over its
  script and hardware block (design.md "BM-1t design" F).  Meter test: HARDWARE_TEST.md 53.

### 2.51 SD card log: every flush read back and repaired (implemented, V1i-1 / V1i-1e / V1i-1f, OF-79; V1i-1 / V1i-1e / V1i-1f emulator tested; power loss out of scope, the owner's decision 2026-12-18)
- What changes for the user: a log row the card stores wrong no longer stays in the file unnoticed.  In v2.05 the
  read back of a flush returned "equal" for every differing byte, wrote the earlier bytes of the file's last sector
  back from one unchecked read, never read the closing MIN / MAX rows back, and after a failed read back lost the
  rows and took back 60 row numbers and a block whatever was written (ORIGINAL_FIRMWARE_ISSUES.md OF-79 1-6).
- Read back (`log/files.s` log_verify_file, log_verify_rounds, log_rewrite_flush): a differing byte now ends the read
  back with 8 at once; the whole flush (`log_buf`) is then written again at its start and read back, up to 2 rounds.
  When every round fails, the end of the good data and the counters `log_pending`, `log_row_no`, `log_blocks` saved
  before the write (log_save_flush_state) are restored, so the next attempt writes the same rows with the same numbers
  at the same place.
- First sector (log_read_prefix, log_write_prefix, log_open_and_seek): the p = `log_file_size` AND 0x1FF bytes of the
  file's last sector before the end are read twice, each with its own open, seek and close, and compared; a difference
  or a FatFs error skips the write (code 5, the rows stay pending).  The write then starts at the sector boundary and
  writes those bytes first, through the same routine as every row, so the read back covers them too.
- After a rollback (V1i-1e): the two equal reads are kept in RAM (`log_prefix_good`, with its sector and length).  A
  rollback on that same end of data sets `log_prefix_dirty`; the next attempt then makes no card read and writes the
  saved copy, because the failed rounds had rewritten those bytes unchecked.  A flush that reads back equal clears the
  flag.
- Closing MIN / MAX rows: each of the 20 closing tries takes the same read twice, write and read back; a failed try is
  one of the 20.
- Logging start clears `log_pending` (rows left by a run that stopped after 40 failed sessions no longer go into the
  next run's file).  The copy and its flag are kept until the next new file is chosen (V1i-1f, below).
- Repair of the old file (V1i-1f, log_repair_prefix): the cases V1i-1e left open are fixed.  When the run moves to a new
  file (after 20 failed sessions, or the first session after logging start) while `log_prefix_dirty` is set, the
  session first writes the saved copy back into the old file at its sector boundary and reads it back (up to 2 rewrite
  rounds); then the copy and the flag end, so they never reach the new file.  When the closing loop gives up after 20
  tries with the flag set, the file is closed and the same repair runs; if it fails the flag stays and the first
  session of the next run repairs again.  The copy is written only on the same card: the rollback that sets the flag
  saves the card's volume serial number from its boot sector (`log_prefix_vsn`; exFAT offset 100, FAT32 67, FAT12 /
  FAT16 39), and the repair writes only when the mounted card has that serial, the file of that name exists and is at
  least as long as the copy's end.  Otherwise, or when the repair does not read back equal, nothing more is tried and
  the display shows SdE09 (`log_error_code` 9, a code v2.05 never used); a short key clears it as every SdE code.
- The byte copy counter of the write routine (log_write_bytes) is 16 bits (v2.05: 8 bits, endless for a count above
  255; the prefix is up to 511 bytes).
- RAM: `.bss_port.ylog`, 0x219 bytes at 0x2000A298 in build/121gw.map before V1i-1f; V1i-1f adds the u32
  `log_prefix_vsn` (0x21D bytes by the source; the map is read again after the next build).  Calibration, serial and
  options stay in the v2.05 RAM below 0x200080FC.  No path of the change writes the EEPROM (OF-79).
- Emulator: `test_log_verify.py` C1..C13 (read and write faults by LBA in `emu/sdcard.py`), all pass 2026-12-18.
  V1i-1f: C10 rewritten (repair of a valid copy at logging start), C14 / C14b (repair after phase 1, good / failing),
  C15 / C15b (repair at the closing give-up, good / failing then repaired by the next run), C16 (file shorter than the
  copy's end), C17 (another volume serial), C6 / C8 updated; every case passes 2026-12-18 (release build, C1..C17 in
  six groups, each "RESULT ALL PASS").
- Out of scope, the owner's decision 2026-12-18: a power loss while the flag is set loses the RAM copy, so bytes
  [s, s + p) of the old file can stay as the card stored them; the proposed sidecar file is not made.  Nothing
  truncates the file: after a rollback or 20 failed closing tries its directory size can include unchecked bytes past
  the good data, which the next session writes over.  The attempt that rolled back returned 8.
- First flush of a forced new file (V1i-1d, OF-80, F-1.51): v2.05 wrote the header line of the new file and returned
  (files.s 0x0801D91A), and the rows taken from the ring for that flush were never written, up to 60 at every forced
  new file.  The header is now followed in the same flush by the pending rows.  Emulator: `test_log_verify.py` C18
  (a forced new file while the ring is full, the reading rising 10 mV a second so each row is told apart): the new file
  holds the header and rows 61..120 with their own readings, nothing stays pending.

### 2.52 The meter follows the speed of our BLE112 module firmware (BM-1e, F-1.51, build switch BLE_BAUD_PROBE = 1 only)
- What changes for the user: on the old meter whose BLE112 module runs our module firmware and has the debug wires,
  the companion apps can set the module's speed (19200 or 115200) and the meter follows it by itself; the apps can
  also back up the module and install our module firmware or a backup through the meter.  The release build is
  unchanged: every module at 19200, and key code 0xBD is ignored there (the removed-code list of `ble/commands.s`).
- Which speed (`ble/blewrite.s` bb_ours_speed, bb_rec_good, bb_apply): after the six bytes of the probe read, the
  meter reads page 62 of the module (0x1F000, 56 records of 36 bytes, our module firmware's `src/flash.c`) from slot
  55 down to 0, skips a slot whose first byte is 0xFF and takes the first good record: byte 0 = 24, byte 1 = 1, the
  mark 5A A5 C3 3C at 32..35, CRC-16 (0x1021, start 0xFFFF) of bytes 0..27 at 28..29 low byte first, power 0..15 or
  0xFF, speed 0 or 1, name length 1..18: the same record the module itself loads (set_load takes the last good one).
  Results (STATUS 126 low byte): 10 ours at 19200, 11 ours at 115200, 12 the mark at 0x1F020 with no good record
  (ours, 19200, the module's own default); no mark: the original firmware, decided by page 63 as before.
- When: at every power-on probe, after every module write (0xB4, 0xBC) by reading the module written, and at every
  switch-on of Bluetooth while the module is ours, off and the clock is MSI (`ble/blewrite.s` bb_switch_on, called by
  `ble/commands.s` fn_0800C51A).  `ble_module_ours` is set or cleared only by a successful read.
- Speed change by the apps: they write the module's settings characteristic, end the link without the byte 0xFD so
  the meter's link watch (`ble/heartbeat.s`) switches the module off after 15 s and on after 5 s more; at that
  switch-on the meter reads the new speed.
- Key code 0xBD (F4 42 44 42 44): answered FB 01 FA (`ble/commands.s` ble_follow_frame), not handed to the key
  routine; the apps send it only to F-1.51 and newer.
- STATUS 120: low byte the result of the last read-out, high byte `bd_runs`, the count of read-outs (0xB3) and
  whole-image writes (0xBC) started, so the apps can tell a step the meter ran from one it never got.
- RAM: `bb_rec` 36 bytes in `.bss_port.blewrite` (BLE_BAUD_PROBE = 1 only); calibration, serial and options stay in
  the v2.05 RAM below 0x200080FC; no EEPROM access.
- Emulator: `test_module_settings.py` S1..S12 (the records of each case, the switch-on, 0xBD in both builds, the run
  counter), `test_ble_ours.py` O1 / O3 updated (a good 115200 record; the mark alone).

### 2.53 No received command frame lost or torn (RQ-1, OF-81, F-1.52, both builds)
- v2.05 kept one received frame: a second one before the main loop took the first overwrote it or tore it, and a
  second key frame within 10 ms replaced the first key code (ORIGINAL_FIRMWARE_ISSUES OF-81).
- Now each complete frame goes into a queue of eight slots (seven frames wait at most; a frame arriving while seven
  wait is dropped).  The USART2 handler writes only the newest slot and moves `rxq_tail` after the copy; the main loop
  (step 11, `fn_0800C332`) takes the oldest into `ble_cmd_buf` and moves `rxq_head` after the copy, one frame per
  pass and none while a remote key still waits for the key step.  No interrupt is masked for it.  Bluetooth off
  (`ble_link_reset`) empties the queue.
- RAM: `rxq_head`, `rxq_tail`, `rxq_len` (8), `rxq_buf` (8 x 20) in `.bss_port.ble`; calibration, serial and options
  stay in the v2.05 RAM below 0x200080FC; no EEPROM access.
- The apps need no change: they wait for the echo of each command, which stays as it was.
- Emulator: `test_rx_queue.py` Q1..Q5 (two, a key and a clock, seven, and one and a half frames back to back; the
  queue empty after Bluetooth off and on); `test_link2.py` L5 sends its two frames back to back again.

### 2.54 Bluetooth at power-on, SETUP page btOn / btOFF (IMP-76, F-1.54, production image; GitHub issue 51)
- Request (GitHub issue 51): Bluetooth was on at every start since F-1.48 (config.inc BLE_AT_POWERUP 1), with no
  choice.  Owner decisions 2026-12-24: a SETUP page with On / Off, default Off; EEPROM byte 0x2D8; texts `btOn` /
  `btOFF`; the page right after `bt` in the meter walk.
- Page: item 49, meter walk `bt` (21) -> 49 -> `Ld` (39).  Sub display `btOFF` or `btOn `; long SETUP starts the edit
  (the sub display blinks), REL or PEAK switches, long SETUP saves, SETUP short leaves without a save; an edit that
  times out reads the EEPROM again.  Outside an edit the page always shows the saved value (`set/btpon.s`
  `set_btpon_draw`).
- Start: `sys/main.s` reads `set_btpon_saved` (loaded from EEPROM 0x2D8 by `set_state_reset`): 1 calls `blcmd_ble_on`
  as a long PEAK does; any other value leaves Bluetooth off as v2.05.  The note of an update over Bluetooth (IMP-53)
  still switches it on once; a wake from auto power-off keeps the state Bluetooth had before (IMP-48).  The switch
  BLE_AT_POWERUP is gone.
- Storage: EEPROM 0x2D8 (EEPROM_MAP.md 4.1), 1 = on; 0, 0xFF and any other value read as off and the byte is left as
  found.  Written only by the save (`set_nvm_store`, class SETTINGS, refused below 4.1 V like the other settings).
- Remote: the card settings request GET lists 0x2D8 and PUT 0x2D8 saves it (`ble/bftset.s`, page Ld), so the apps show
  the setting with the meter's other settings.
- RAM: `set_btpon_on`, `set_btpon_saved` in `.bss_port.set`; calibration, serial and options stay in the v2.05 RAM below
  0x200080FC.
- Emulator: `test_bt_poweron.py` B1..B9; the tests that walk the meter pages or list the settings follow the new page
  (`test_setup_walks.py`, `test_bft_settings.py`, `test_bft_files.py`, `test_meter_api.py`, `test_apo_wake.py`,
  `test_bt_upload.py`, `test_link2.py`, `test_ble_rate.py`, `test_cont_user.py`, `test_xdiag.py`, `test_msical.py`,
  `test_backlight_timer.py`: Bluetooth switched on by a long PEAK only while it is off).

### 2.55 Clock chip test, run only when an app starts it (IMP-77, F-1.55, both builds; GitHub issue 52)
- Request (GitHub issue 52: the time on the SETUP pages runs 4 to 5 times slow on one meter; owner 2026-12-29): a Clock
  test button in the apps, and the test also in the meter, active only while an app runs it and off after it, a full
  test of the clock chip.
- The chip: NJU6350 U7 with its own crystal X4 (32.768 kHz); its FOUT pin is not connected, so the test times the
  seconds register.  The test only reads the chip: a write stops its timer and clears its divider (datasheet).
- Meter API (`ble/bfapi.s`, on every screen; page Ld routes 0x1D / 0x1E as 0x1B): type 0x1D CLKTEST, payload 0 start
  (a start while a test runs starts it again), 1 stop; refused with status 3 while logging (a card session switches
  the run clock), status 0x22 for any other payload.  Type 0x1E CLKRESULT: status 0x20 before any test since power-on,
  0x26 with the steps counted so far while it runs, 0 with the result once it has ended.
- Registers: at the start the seven time registers are read twice; a pair that differs is read once more, a pair that
  still differs counts as a mismatch, a value outside its BCD range as invalid.  Day of week keeps 4 bits; its bit 3
  (DC) is the chip's low-supply flag.
- Speed: `ct_step` runs right after the 10 ms seconds read of `sys/main.s` step 4 and timestamps each change of the
  seconds register with its own TIM2 tick counter (`ct_ticks`, counted by `sys/isr_tim2.s` only while a test runs)
  and TIM2_CNT: one count is 261 MSI cycles, converted with the MSI frequency `sys/msical.s` found against the 4 MHz
  crystal (nominal 4194304 Hz when it has none).  60 seconds are timed; each step is checked to be the next second.
- Ends: 60 steps; no change for 5 s (stopped, or more than 5 times slow); 150 s in all; stopped by the app; the run
  clock switched (`sys/clock.s` `sys_clock_select`); the chip written (`rtc/nju6350.s` `fn_0801016C`: the apps' clock
  setting, the date and time pages); the meter went to STOP (`pwr/poweroff.s`).  After the end nothing runs: the only
  cost outside a test is one load and compare in `ct_step` and in `ct_tim_tick`.
- Result: 30 bytes plus 2 per step (150 at most), layout in the header of `rtc/clktest.s`: end reason, steps, steps
  that were not the next second, steps longer than 1.5 s, mismatches, invalid values, DC, the registers, the run clock
  status and frequency, the total in TIM2 counts, longest and shortest step, largest gap between two main loop passes,
  each step in ms.
- Nothing is written to the clock chip, the EEPROM or the flash; the variables are in `.bss_port.clktest`, clear of the
  calibration, serial and option RAM below 0x200080FC.
- Apps (companion 1.3.15, iPhone 1.3.8, Android 1.2.9): a Clock test button; a notice to leave the meter alone while
  it runs (up to 3 minutes), then the verdict (normal within 3 %, slow, fast or stopped, with the other findings) and an
  anonymised log file for a GitHub issue; the apps also count the chip's seconds against their own clock.
- Emulator: `emu/nju6350.py` test controls (rate, halted, a skipped second), `test_clock_test.py` T1..T10.

### 2.56 Autorange while logging, optional, SETUP page LrnG / LAuto (IMP-78, F-1.56, production image; GitHub issue 53)
- Request (GitHub issue 53: a frequency log started on the 100 Hz range shows OFL at 170 Hz; the reporter asked for an
  option to log with autorange; owner 2026-12-30: "can't we show it when autorange changes that would keep it
  accurate", then "make that autorange optional so we need a settings change").
- Page item 50 (`set/lrng.s`), measurement walk tr -> Ch (with tr-Ch) -> `LrnG` / `LAuto` -> In; sub display only, long
  SETUP edits, REL / PEAK switch, long SETUP saves EEPROM 0x2D9 (1 = LAuto; any other value LrnG, left as found);
  Bluetooth GET / PUT of 0x2D9 (`ble/bftset.s`).
- `LrnG` (default): `log_start` freezes the range as v2.05 does.  `LAuto`: when the range is automatic at the start
  (`range_manual` 0; RANGE, REL, HOLD, MIN/MAX and the limit test fix it), `log_start` leaves it automatic and sets
  `log_ar`; `log_stop` clears it.  RANGE stays refused while logging.
- Every record already stores mode + 32 * range per reading (`log_compose_mode_range`), and the CSV rows format each
  value with its own range.  While a range change is under way in such a log (`log_ar_busy`: an apply pending, or the
  display shows no fresh value: the blank request, the settle count or the blank flag of v2.05's rule) no record is
  composed or taken and tr-Ch does not test, so a record never pairs a new range with an old reading.
- MEM view (`ui/memview.s` `fn_080170AC`, every log): each record is drawn with its own mode and range (decimal point,
  units, annunciators through `fn_0801772E`).
- MAX / MIN rows (`log/files.s`, every log): compared by value with `log/scale.s` `log_scaled` = counts * 10^(4 - dp
  + p), p the unit step of `log_write_unit` (kHz, kohm, Mohm, uF, VA); an overload saturates to the largest or smallest
  64-bit number.
- tr-Ch (`log/trigger.s`): in a LAuto log a record whose range differs from the last record's is written.
- Apps (companion 1.3.16, iPhone 1.3.9, Android 1.2.10): the setting "Range while logging" in the settings list.
- Emulator: `test_log_autorange.py` T1..T6.

| Offset | Feature | Meaning | Default (0x00) | Word shared with | Status |
|---|---|---|---|---|---|
| 0x00F | 2.8 thermocouple | 0 K, 1 J, 2 T, 3 N, 4 R, 5 S | K | 0x00C..0x00E rotary memory | approved, implemented |
| 0x011 | 2.2 dBm | 0 600 ohm, 1 50 ohm, 2 75 ohm, 3 dBV | 600 ohm | 0x010 temperature unit, 0x012 DIODE flag | approved, implemented |
| 0x013 | 2.4 display | 0 level 1, 1 level 2 | level 1 | as 0x011 | approved, implemented |
| 0x015 | 2.5 BLE | 0 2/s, 1 4/s, 2 10/s, 3 20/s | 2/s | 0x014 continuity code, 0x016 APO | approved, implemented |
| 0x017 | 2.9 backlight | bits 6..0: 0 OFF, 1 30 s, 2..100 1..99 min; bit 7: on/off state | OFF, dark | as 0x015 | approved, implemented |
| 0x020 | 2.3, 2.6, 2.12, 2.19, 2.41 | bit 0 REL percent, bits 2..1 log trigger, bit 3 12-hour clock, bit 4 CAP anti-hunting, bits 7..5 current clamp setting (0 off, 1..4 = 1, 10, 100, 1000 mV per A) | v2.05 | none (free word 0x020..0x023) | approved, implemented (bits 7..5 approved 2026-11-13) |
| 0x021 | 2.13 continuity | hold code 0..3 (100 / 50 / 25 ms / off = 15 ms) | 100 ms | as 0x020 | approved, implemented (the limits of 2.1 are RAM only) |
| 0x022 | 2.6 | change threshold 1..255 | 1 | as 0x020 | approved, implemented |
| 0x023 | 2.40 battery type | 0 alkaline (warning below 4.1 V), 1 NiMH (below 4.7 V) | alkaline | as 0x020 | approved 2026-11-10, implemented |
| 0x028 | 2.14 loop | view code 0..2 (off / 4..20 / 0..20 mA) | off | none (free word 0x028..0x02B) | approved, implemented (planned for the LO limit of 2.1, which stays RAM only) |
| 0x029 | 2.15 RTD | view code 0..2 (off / Pt100 / Pt1000) | off | as 0x028 | approved, implemented |
| 0x02A | 2.16 battery | trim t + 100 (t = -50..+50, 0.2 % steps) | no trim | as 0x028 | approved, implemented |
| 0x02B | 2.23 APO time | 0 30 min, 1 1 min, 2 15 min, 3 60 min | 30 min | as 0x028 | approved, implemented |
| 0x02C | 2.25 DIODE chirp | 0 off (v2.05 jump chirp), 1 on (contact chirp) | off | none (free word 0x02C..0x02F) | approved, implemented (planned for the HI limit of 2.1, which stays RAM only) |
| 0x02D..0x02E | 2.38 continuity | user threshold 1..500 ohm, u16 big endian | 30 ohm | 0x02C chirp, 0x02F | approved 2026-11-09, implemented |
| 0x02F | 2.38 continuity | user hysteresis 1..250 tenths of an ohm | 5.0 ohm | 0x02C chirp, 0x02D..0x02E | approved 2026-11-09, implemented |
| 0x2D8 | 2.54 Bluetooth at power-on | 1 on; 0, 0xFF and any other value off (left as found) | off | none (word 0x2D8..0x2DB, no other used byte) | approved 2026-12-24, implemented |
| 0x2D9 | 2.56 range while logging | 1 LAuto; 0, 0xFF and any other value LrnG (left as found) | LrnG | 0x2D8 Bluetooth at power-on | owner 2026-12-30 (the recommended byte), implemented |

With 0x023 every byte of the three free words is used. Every offset above is in the never-accessed list of EMAP 4. The alternative locations 0x4B0..0x4CF (32
bytes, never accessed by any code, outside `cal.bin`) would keep the settings out of a restored backup, but EMAP 9.1 item 2
forbids writing them, so they are not proposed. Items that need no byte: 2.7, the on/off state of 2.1, the time stamps of 2.6.

## 4. Setup item numbers

| Item | Page | Shown | Editable |
|---|---|---|---|
| 20 | `bL` backlight | always | yes (implemented) |
| 21 | `bt` | always | yes (implemented) |
| 22 | `rEL` | always | yes (implemented) |
| 23 | `tc` | TEMP mode only | yes (implemented) |
| 24 | `dSP` | always | yes (implemented) |
| 25 | `CL` | always | yes (implemented) |
| 26 | `bH` | BEEP mode only | yes (implemented) |
| 27 | `Lt` | always | yes (implemented) |
| 28 | `Lo` | always | capture (implemented) |
| 29 | `HI` | always | capture (implemented) |
| 30 | `tr` (log trigger) | always | yes (implemented) |
| 31 | `Ch` | with `tr-Ch` | yes (implemented) |
| 36 | verdict `PASS`/`HI`/`Lo` | while the limit test is on (shown when it is switched on) | no (implemented) |
| 37 | `LP` 4..20 mA view (after `dSP`) | DCmA mode only | yes (implemented) |
| 38 | `Pt` PT100 / PT1000 view (after `dSP`) | OHM mode only | yes (implemented) |
| 39 | `Ld` firmware over Bluetooth (after `bt`) | always (only the transfer needs Bluetooth on, logging off, not calibration mode) | transfer (implemented) |
| 40 | `Fr` card format (after `Ld`) | only with the two-part bootloader | yes, after a confirmation (implemented) |
| 41 | `HUnt` CAP anti-hunting (after `dSP`) | CAP mode only; name on the sub display, `on` / `oFF` on the main display | yes (implemented) |
| 42 | `CHIrP` DIODE contact chirp (after `dSP`) | DIODE mode only; name on the sub display, `on` / `oFF` on the main display | yes (implemented) |
| 43 | `SEt` the end of the measurement walk | always; a long SETUP opens the meter walk (IMP-52) | no (implemented) |
| 44 | `bAcK` the end of the meter walk | always; SETUP (short or long) goes to item 0 (IMP-57, F-1.26) | no (implemented) |
| 45 | `th` user continuity threshold (after `bH`) | BEEP mode with the code `DNUSr` or `UPUSr` only (IMP-64, F-1.33) | yes (implemented) |
| 46 | `HY` user continuity hysteresis (after `th`) | as 45 | yes (implemented) |
| 47 | `bAt` battery type (after the battery page 1, meter walk) | always; sub display `bAtAL` / `bAtnH` (IMP-67) | yes (implemented) |
| 48 | `CLP` current clamp setting (after `dSP`) | DCV, ACV, DCmV and ACmV only; name on the main display, `oFF` / `1` / `10` / `100` / `1000` on the sub display (IMP-68, F-1.35) | yes (implemented) |
| 49 | `btOFF` / `btOn` Bluetooth at power-on (after `bt`, meter walk) | always; sub display (IMP-76, F-1.54, GitHub issue 51) | yes (implemented) |
| 50 | `LrnG` / `LAuto` range while logging (after `tr` / `Ch`, measurement walk) | always; sub display (IMP-78, F-1.56, GitHub issue 53) | yes (implemented) |
| 32 | `n` count | MIN/MAX on | no |
| 33 | `Sd` | MIN/MAX on | no |
| 34, 35 | `tHI`, `tLo` | MIN/MAX on | no |

Items 32..35 are the MIN/MAX pages. v2.05 uses 0..12 and 100; the page dispatcher falls back to item 0 for an unknown item
(`fn_0801797C` end), so each new page needs its own branch before that fallback, as `.Lsd_port` does for items 20 to 25. Since
IMP-52 (2.26) SETUP short steps two walks (`fn_08015410`).  Measurement: 0 -> 10..12 (the modes that have them) -> 22 -> 23
(TEMP only) -> 24 -> 26 (BEEP only; then 45 -> 46 with a user code) / 37 (DCmA only) / 38 (OHM only) / 41 (CAP only) / 42 (DIODE only) / 48 (DCV, ACV, DCmV, ACmV only) -> 27 -> 28 -> 29 ->
36 (test on) -> 30 -> 31 (tr-Ch) -> 50 -> 9 -> 32 -> 33 -> 34 -> 35 (MIN/MAX on) -> 43 -> 0.  Meter (long SETUP on 43): 1 -> 47 -> 2 -> ... ->
8 -> 20 -> 21 -> 49 -> 39 -> 40 (two-part bootloader only) -> 25 -> 44 -> 0.  Each new page joins one of the two chains.

## 5. Order of work and checks

1. 2.9 (done): both images built, `cmp` of the strict image against the build made before the change, `make check` for both,
   the induced emulator test `emulator/scripts/test_backlight_timer.py` (30 s setting, restart by key and dial, OFF never, the
   edit writes only 0x017, STOP and wake).
2. 2.8, 2.2, 2.3, 2.4, 2.5: independent display or host-link changes; each with a routine-level test and an induced emulator test.
3. 2.1 and 2.6 together (the log trigger uses the verdict), then 2.7 with the RT fix of OF-51.
4. 2.10 after a link test on a meter (throughput and transparency of the module), together with 2.11.
For each: the owner decision on its bytes first, then EMAP 4.1 rows and `gen_nvm_allow.py`, then code, then
`OPTIMIZATIONS.md` and `DESIGN.md` entries, `make check` for both images, and a byte comparison of the strict image.

"""Induced emulator test of the SETUP page btOn / btOFF, Bluetooth at power-on (production image, FEATURES.md 2.54,
DESIGN.md 10 IMP-76, GitHub issue 51).

    python -I emulator/scripts/test_bt_poweron.py [image]      default firmware/build/EEVBlog.bin (production build)

The meter is switched on by the dial (DCV, dial 2).  EEPROM 0x2D8: 1 = Bluetooth on at every start, any other value off.
  B1 default (the synthetic EEPROM's 0x00, as a real meter's backup) and 0xFF, 0x02: the meter starts with Bluetooth off
     (key_ble_on 0 at 3 s) and sends no status frame; the page shows "btOFF"; the byte is left as found
  B2 the meter walk goes bt (21) -> btOFF (49) -> Ld (39)
  B3 long SETUP starts the edit, REL switches to "btOn ", nothing is written before the save, long SETUP saves: the
     whole-EEPROM diff is exactly 0x2D8 = 1; the edit is off
  B4 SETUP short with an unsaved edit (REL to off) leaves the EEPROM as it was and the page shows the saved "btOn " again
     (set_btpon_on follows set_btpon_saved, IS-51 critique 2)
  B5 an edit that times out (induced: the counter 0x20008070 one tick before its end) re-reads the EEPROM
  B6 0x2D8 = 1: the meter starts with Bluetooth on and status frames come; the page shows "btOn "
  B7 0x2D8 = 0 with the note of an update over Bluetooth (RTC_BKP1R = "BTON", IMP-53): Bluetooth on at the start
  B8 the remote setting: GET (page Ld) lists 0x2D8 with the saved value; PUT 0x2D8 = 1 saves it (diff exactly 0x2D8 = 1),
     the next start has Bluetooth on
  B9 every run: no unmodelled access, no safety violation
The sub display decoder reads the letter O as the digit 0 ("BT0FF", "BT0n ").  The helpers are those of
test_backlight_timer.py; the card request link of test_bt_upload.py (open_page).
RUN LIMIT: 1 run of this script (about 9 boots).
"""
import os
import sys

sys.dont_write_bytecode = True                       # keep the tree free of __pycache__
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import test_backlight_timer as T  # noqa: E402

ADDR_ITEM = 0x20008037
ADDR_EDIT = 0x2000806E
ADDR_EDIT_TIMER = 0x20008070
ADDR_BLE_ON = 0x2000802B
EE_BTPON = 0x2D8
BTON = 0x4E4F5442                                    # RTC_BKP1R note of an update over Bluetooth (ble/blcmd.s)
SYM = {}


def boot(image, patch=None, note=False):
    e = T.make(image, patch)
    if note:
        e.m.rtc.bkp[1] = BTON                        # the bootloader leaves it when a Bluetooth transfer ends
    e.command({'dial': 2})
    e.advance(3.0)
    return e


def clean(e, name):
    s = e.snapshot()
    T.check('%s: no unmodelled access, no safety violation' % name, s['unmodelled'] == 0 and not s['safety'],
            'unmodelled %r safety %r' % (s['unmodelled'], s['safety']))


def diff(before, after):
    return {i: (before[i], after[i]) for i in range(len(before)) if before[i] != after[i]}


def frames_in(e, seconds):
    n0 = len(e.ble_rx)
    e.advance(seconds)
    return bytes(e.ble_rx[n0:]).count(b'\xF2')


def page(e):
    """The page btOn / btOFF reached by keys: SETUP short up to the page SEt (43), long SETUP (item 1), SETUP short up
    to item 49 (a written set_item is drawn only while a redraw is pending, so the keys are used)."""
    for _ in range(40):
        if T.rd(e, ADDR_ITEM) == 43:
            break
        T.press(e, 'SETUP', gap=0.5)
    T.long_press(e, 'SETUP')
    for _ in range(15):
        if T.rd(e, ADDR_ITEM) == 49:
            break
        T.press(e, 'SETUP', gap=0.5)
    e.advance(0.3)
    return T.sub_text(e)


def run_tests(image):
    mp = os.path.join(os.path.dirname(os.path.abspath(image)), '121gw.map')
    for name in ('set_btpon_on', 'set_btpon_saved'):
        SYM[name] = T.symbol(mp, name)

    print('B1 default off')
    for byte in (None, 0xFF, 0x02):
        e = boot(image, None if byte is None else {EE_BTPON: byte})
        found = e.m.eeprom[EE_BTPON]
        label = 'synthetic 0x%02X' % found if byte is None else '0x%02X' % byte
        T.check('B1: EEPROM 0x2D8 = %s: Bluetooth off at the start, no status frame' % label,
                T.rd(e, ADDR_BLE_ON) == 0 and frames_in(e, 1.0) == 0, 'ble_on %d' % T.rd(e, ADDR_BLE_ON))
        txt = page(e)
        T.check('B1: EEPROM 0x2D8 = %s: page "btOFF", the byte as found' % label,
                txt == 'BT0FF' and e.m.eeprom[EE_BTPON] == found, 'sub %r byte %02X' % (txt, e.m.eeprom[EE_BTPON]))
        clean(e, 'B1 %s' % label)

    print('B2 the meter walk')
    e = boot(image)
    T.check('B2: walk to bt (item 21)', T.to_item(e, 21), 'item %d' % T.rd(e, ADDR_ITEM))
    T.press(e, 'SETUP', gap=0.6)
    T.check('B2: bt -> item 49, "btOFF"', T.rd(e, ADDR_ITEM) == 49 and T.sub_text(e) == 'BT0FF',
            'item %d sub %r' % (T.rd(e, ADDR_ITEM), T.sub_text(e)))
    print('B3 edit and save')
    before = bytes(e.m.eeprom)
    T.long_press(e, 'SETUP')
    T.check('B3: long SETUP starts the edit', T.rd(e, ADDR_EDIT) == 1)
    T.press(e, 'REL', gap=0.3)
    texts = T.sample_texts(e)
    T.check('B3: REL: "btOn " (set_btpon_on 1), the page blinks', 'BT0n ' in texts and T.rd(e, SYM['set_btpon_on']) == 1,
            'samples %r on %d' % (texts, T.rd(e, SYM['set_btpon_on'])))
    T.check('B3: nothing is written before the save', bytes(e.m.eeprom) == before)
    T.long_press(e, 'SETUP')
    e.advance(1.0)
    d = diff(before, e.m.eeprom)
    T.check('B3: the save changes exactly EEPROM 0x2D8 (0 -> 1), edit off, page "btOn "',
            d == {EE_BTPON: (before[EE_BTPON], 1)} and T.rd(e, ADDR_EDIT) == 0 and T.sub_text(e) == 'BT0n '
            and T.rd(e, SYM['set_btpon_saved']) == 1, 'diff %r sub %r' % (d, T.sub_text(e)))
    T.press(e, 'SETUP', gap=0.6)
    T.check('B2: item 49 -> Ld (item 39)', T.rd(e, ADDR_ITEM) == 39, 'item %d' % T.rd(e, ADDR_ITEM))
    print('B4 SETUP short leaves an edit unsaved')
    page(e)
    before = bytes(e.m.eeprom)
    T.long_press(e, 'SETUP')
    T.press(e, 'REL', gap=0.3)
    T.check('B4: REL in the edit: set_btpon_on 0', T.rd(e, SYM['set_btpon_on']) == 0)
    T.press(e, 'SETUP', gap=0.6)
    T.check('B4: SETUP short: edit off, item 39 (Ld)', T.rd(e, ADDR_EDIT) == 0 and T.rd(e, ADDR_ITEM) == 39,
            'item %d' % T.rd(e, ADDR_ITEM))
    page(e)
    T.check('B4: edit off, the EEPROM kept, the page shows the saved "btOn " (set_btpon_on 1 again)',
            T.rd(e, ADDR_EDIT) == 0 and bytes(e.m.eeprom) == before and T.sub_text(e) == 'BT0n '
            and T.rd(e, SYM['set_btpon_on']) == 1 and T.rd(e, SYM['set_btpon_saved']) == 1,
            'sub %r on %d saved %d' % (T.sub_text(e), T.rd(e, SYM['set_btpon_on']), T.rd(e, SYM['set_btpon_saved'])))
    print('B5 edit timeout')
    T.long_press(e, 'SETUP')
    T.press(e, 'REL', gap=0.3)
    T.check('B5: an edit started (set_btpon_on 0)', T.rd(e, ADDR_EDIT) == 1 and T.rd(e, SYM['set_btpon_on']) == 0)
    e.m.uc.mem_write(ADDR_EDIT_TIMER, bytes([0xF0]))
    e.advance(1.5)
    T.check('B5: timeout: edit off, the setting re-read from the EEPROM (1)',
            T.rd(e, ADDR_EDIT) == 0 and T.rd(e, SYM['set_btpon_on']) == 1 and T.rd(e, SYM['set_btpon_saved']) == 1)
    clean(e, 'B2-B5')

    print('B6 on at the start')
    e = boot(image, {EE_BTPON: 1})
    T.check('B6: EEPROM 0x2D8 = 1: Bluetooth on at the start, status frames come',
            T.rd(e, ADDR_BLE_ON) == 1 and frames_in(e, 1.5) >= 2, 'ble_on %d' % T.rd(e, ADDR_BLE_ON))
    T.check('B6: page "btOn "', page(e) == 'BT0n ', repr(T.sub_text(e)))
    clean(e, 'B6')

    print('B7 off, the note of an update over Bluetooth')
    e = boot(image, {EE_BTPON: 0}, note=True)
    T.check('B7: EEPROM 0x2D8 = 0 and RTC_BKP1R "BTON": Bluetooth on at the start (IMP-53)', T.rd(e, ADDR_BLE_ON) == 1,
            'ble_on %d' % T.rd(e, ADDR_BLE_ON))
    clean(e, 'B7')

    print('B8 the remote setting')
    sys.path.insert(0, os.path.join(HERE, '..', 'tools'))
    import test_bt_upload as U                       # noqa: E402  (page Ld and its request link)
    import test_bft_files as F                       # noqa: E402
    import btft                                      # noqa: E402
    e, link = U.open_page(image, U.new_card(), {EE_BTPON: 0})
    f = F.Files(link)
    a = f.ask(btft.get_packet)
    got = btft.parse_get(a) if F.status_of(a) == 0 else {}
    T.check('B8: GET lists 0x2D8 = 0', got.get(EE_BTPON) == 0, repr(got))
    before = bytes(e.m.eeprom)
    a = f.ask(btft.put_packet, EE_BTPON, 1)
    e.advance(1.0)
    d = diff(before, e.m.eeprom)
    T.check('B8: PUT 0x2D8 = 1: status 0, id and value in the answer, the EEPROM diff is exactly 0x2D8 = 1',
            F.status_of(a) == 0 and a.field == EE_BTPON and a.data == b'\x01' and d == {EE_BTPON: (0, 1)},
            '%r diff %r' % (a, d))
    clean(e, 'B8')
    ee = bytes(e.m.eeprom)
    e = boot(image, {i: ee[i] for i in range(len(T.SYNTHETIC))})   # the EEPROM file holds len(SYNTHETIC) bytes
    T.check('B8: the next start (that EEPROM) has Bluetooth on', T.rd(e, ADDR_BLE_ON) == 1, 'ble_on %d' % T.rd(e, ADDR_BLE_ON))
    clean(e, 'B8 start')


def main(argv):
    image = argv[0] if argv else os.path.join(T.ROOT, 'firmware', 'build', 'EEVBlog.bin')
    run_tests(image)
    print('RESULT', ('FAIL: ' + ', '.join(T.fails)) if T.fails else 'ALL PASS', flush=True)
    return 1 if T.fails else 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))

"""Careful mode for meters with the old BLE112 Bluetooth module (firmware F-1.19, IMP-50; GitHub issues 9 and 14):
chosen by the negotiated MTU (23 = BLE112, 247 = BGM220S), the card requests with small answers; link 2 (firmware
F-1.31, IMP-62, GitHub issue 30): key codes 0xAA + pace and 0xA8 at the connection, the pace control.  The program's settings file is the test's
own (AppCase patches app.config_path)."""
import queue
import threading
import time
import unittest

from support import FakeMeter, frames, make_client, sample_files
from test_app import AppCase, status_frame, wait
from meter121 import app as app_mod, card, report
from meter121 import settings as meter_settings


class CardPieces(unittest.TestCase):
    def setUp(self):
        old = dict(card.TIMEOUTS)
        for k in card.TIMEOUTS:
            card.TIMEOUTS[k] = 0.05
        self.addCleanup(card.TIMEOUTS.update, old)
        for name, value in (('CAREFUL_WAIT_MIN', 0.02), ('CAREFUL_WAIT_START', 0.05)):
            self.addCleanup(setattr, card, name, getattr(card, name))
            setattr(card, name, value)

    def meter(self):
        m = FakeMeter(sample_files())
        m.careful_fw = True
        m.damage_over = 100                            # a long answer never arrives intact, a short one does
        return m

    def test_plain_download_fails_on_a_damaging_link(self):
        m = self.meter()
        big = max(m.files, key=lambda n: len(m.files[n][0]))
        self.assertGreater(len(m.files[big][0]), card.CHUNK)
        with self.assertRaises(card.CardError):
            card.Card(make_client(m)).read_file(big, len(m.files[big][0]), lambda b: None)

    def test_careful_list_and_download_get_through(self):
        m = self.meter()
        c = card.Card(make_client(m), careful=True)
        names = [f['name'] for f in c.list()]
        self.assertEqual(sorted(names), sorted(n for n in m.files if card.Card.is_file(
            {'attr': 0x20, 'cut': False, 'size': 0, 'name': n})))
        lists = [p for t, p in m.sent if t == card.T_LIST]
        self.assertTrue(lists and lists[0][2] == card.CAREFUL_LIST_MAX and all(len(p) == 3 and p[2] in (4, 2, 1) for p in lists))
        big = max(m.files, key=lambda n: len(m.files[n][0]))
        got = []
        c.read_file(big, len(m.files[big][0]), got.append)
        self.assertEqual(b''.join(got), m.files[big][0])
        chunks = [p for t, p in m.sent if t == card.T_CHUNK]
        self.assertTrue(chunks and all(len(p) == 3 and p[2] in card.CAREFUL_SIZES for p in chunks))
        self.assertGreater(card.LAST_CAREFUL['again'], 0)              # 128-byte answers never arrive (damage_over 100)
        self.assertIn(64, card.LAST_CAREFUL['sizes'])                   # and the size came down to one that does

    def test_adaptive_pieces_on_random_damage(self):
        """Per-byte damage as on Excali-bur's link (about a quarter of the bytes in damaged answers): the file arrives
        intact, the size settles below the largest, and a lost piece costs the short wait, not the 5 s timeout."""
        m = FakeMeter(sample_files())
        m.careful_fw = True
        m.damage_rate = 0.004
        c = card.Card(make_client(m), careful=True)
        big = max(m.files, key=lambda n: len(m.files[n][0]))
        got = []
        old = dict(card.TIMEOUTS)
        card.TIMEOUTS[card.T_CHUNK] = 5.0
        self.addCleanup(card.TIMEOUTS.update, old)
        t0 = time.monotonic()
        c.read_file(big, len(m.files[big][0]), got.append)
        self.assertEqual(b''.join(got), m.files[big][0])
        st = card.LAST_CAREFUL
        self.assertGreater(st['again'], 0)
        self.assertLess(time.monotonic() - t0, 5.0 * st['again'])      # the waits were shorter than the timeout
        sizes = [p[2] for t, p in m.sent if t == card.T_CHUNK]
        self.assertGreater(len(set(sizes)), 1)                          # the size moved

    def test_sizes_change_only_at_aligned_offsets(self):
        """Every CHUNK idx(2) len(1) asks for bytes idx*len .. that follow on the bytes already received."""
        m = FakeMeter(sample_files())
        m.careful_fw = True
        m.damage_rate = 0.006
        c = card.Card(make_client(m), careful=True)
        big = max(m.files, key=lambda n: len(m.files[n][0]))
        got = []
        c.read_file(big, len(m.files[big][0]), got.append)
        self.assertEqual(b''.join(got), m.files[big][0])

    def test_list_pages_shrink_with_long_names(self):
        """GitHub issue 9: four entries with long names (the folders a Mac writes on a card) fill a whole answer that a
        damaging link never delivers; the pages shrink until they arrive, and the list is complete."""
        files = sample_files()
        for i in range(6):
            files['.Spotlight-V100-folder-with-a-long-name-%d.txt' % i] = (b'x', files['cal.bin'][1], files['cal.bin'][2])
        m = FakeMeter(files)
        m.careful_fw = True
        m.damage_over = 130                            # an answer above 130 data bytes never arrives intact
        names = [e['name'] for e in card.Card(make_client(m), careful=True).list_entries()]
        self.assertEqual(sorted(names), sorted(files))
        sizes = [p[2] for t, p in m.sent if t == card.T_LIST]
        self.assertEqual(sizes[0], card.CAREFUL_LIST_MAX)
        self.assertLess(min(sizes), card.CAREFUL_LIST_MAX)              # the page size came down

    def test_request_forms(self):
        self.assertEqual(card.list_request(5), b'\x05\x00')
        self.assertEqual(card.list_request(5, 4), b'\x05\x00\x04')
        self.assertEqual(card.chunk_request(2), b'\x02\x00')
        self.assertEqual(card.chunk_request(2, 48), b'\x02\x00\x30')


class PackedGates(AppCase):
    """IMP-63: packed card reads and page Ld transfers from F-1.32, packed update-mode transfers from B-1.15."""
    def test_versions(self):
        self.app.fw_kind = 'fast'
        for v, want in (('F-1.31', False), ('F-1.32', True), ('F-1.40', True)):
            self.app.version = v
            self.assertEqual(self.app.packed_fw(), want, v)
        self.app.fw_kind = 'other'                       # EEVblog's firmware
        self.assertFalse(self.app.packed_fw())
        for b, want in (('B-1.14', False), ('B-1.15', True), ('EEV', False), (None, False)):
            self.app.bl = b
            self.assertEqual(self.app.packed_bl(), want, b)


class CarefulConnect(AppCase):
    def setUp(self):
        super().setUp()
        self.meter.careful_fw = True
        self.app._frame_t = time.time() + 3600
        self.app.version = 'F-1.19'
        for name, value in (('XDIAG_WAIT', 0.2),):
            old = getattr(app_mod, name)
            setattr(app_mod, name, value)
            self.addCleanup(setattr, app_mod, name, old)

    def test_chosen_by_mtu_and_version(self):
        self.app.link.stats.mtu = 23
        self.assertTrue(self.app.careful_wanted())
        self.app.link.stats.mtu = 247                    # the newer BGM220S module
        self.assertFalse(self.app.careful_wanted())
        self.app.link.stats.mtu, self.app.version = 23, 'F-1.18'
        self.assertFalse(self.app.careful_wanted())      # older firmware does not know the requests
        self.app.link.stats.mtu = None                   # a backend that does not report the MTU
        self.app.version = 'F-1.19'
        self.assertFalse(self.app.careful_wanted())

    def test_the_three_modules(self):
        """New revision, old revision with its original firmware, old revision with our firmware."""
        self.app.version = 'F-1.46'
        st = self.app.link.stats
        ours = ('write-without-response', 'write', 'notify', 'indicate')
        for mtu, properties, kind, small, link2, fast in (
                (247, ('write', 'notify'), 'new', False, False, False), (23, ('write', 'indicate'), 'old', True, True, False),
                (23, ours, 'own', False, False, True), (23, ('write', 'notify', 'indicate'), 'own', False, False, False),
                (23, ours, 'old', True, True, False), (23, (), 'old', True, True, False), (None, (), None, False, False, False)):
            with self.subTest(mtu=mtu, properties=properties, kind=kind):
                st.connected(mtu, properties, kind == 'own')     # only our firmware has the service
                self.assertEqual((self.app.module_kind(), self.app.small_pieces(), self.app.l2_supported(), st.fast_write),
                                 (kind, small, link2, fast))
                self.assertIn('Bluetooth module ', report.build(self.app))

    def test_only_our_module_gets_packets_ahead(self):
        st = self.app.link.stats
        fast = ('write', 'write-without-response', 'notify')
        for mtu, own, want in ((23, True, True), (23, False, False), (247, False, False)):
            with self.subTest(mtu=mtu, own=own):
                st.connected(mtu, fast, own)
                self.assertEqual(self.app._new_sender().send_ahead is not None, want)

    def test_early_requests_at_the_first_bytes_only_when_our_module_holds_them(self):
        """Our module offers an MTU over 23 only when it holds a request until the meter is quiet (ble-module
        src/att.c, src/uart.c): then the next piece is asked for at the first bytes of an answer, else at 180."""
        st = self.app.link.stats
        fast = ('write', 'write-without-response', 'notify')
        for mtu, own, want in ((104, True, card.AHEAD_HELD), (23, True, card.AHEAD_BYTES), (None, True, card.AHEAD_BYTES),
                               (247, False, 0), (23, False, 0)):
            with self.subTest(mtu=mtu, own=own):
                st.connected(mtu, fast, own)
                self.assertEqual(self.app.ahead_bytes(), want)

    def test_our_module_never_gets_the_limits_of_the_others(self):
        """Not after lost answers, and not when it negotiates a larger MTU."""
        self.app.version = 'F-1.46'
        self.app.link.state = 'connected'
        st = self.app.link.stats
        for mtu in (23, 247):
            st.connected(mtu, ('write', 'write-without-response', 'notify'), True)
            with self.app._ops('test', need_desk=False) as (sender, _):
                sender.stats['timeouts'] = 9
            with self.subTest(mtu=mtu):
                self.assertEqual((self.app.module_kind(), self.app.small_pieces(), self.app.l2_supported(), st.fast_write),
                                 ('own', False, False, True))
                self.assertIsNotNone(self.app._new_sender().send_ahead)
                self.assertIn('off (our module firmware', report.build(self.app))

    def test_link_2_of_an_earlier_connection_is_ended(self):
        self.app.version = 'F-1.46'
        L = self.app.link
        L.state = 'connected'
        L.stats.connected(23, ('write', 'notify'), True)
        L.l2.locked, L.l2_expected, sent = True, True, []

        def send(data, **_kw):
            sent.append(bytes(data))
            L.plain_status += 1
        L.send = send
        self.app._link2_connect()
        self.assertEqual((sent, L.l2_expected, self.app.l2c['on']), ([app_mod.HB_OFF], False, False))

    def test_piece_statistics_in_the_report(self):
        self.addCleanup(card.LAST_CAREFUL.clear)
        card.LAST_CAREFUL.clear()
        card.LAST_CAREFUL.update(pieces=10, again=3, sizes={32: 6, 64: 4})
        self.assertIn('careful pieces   last card read: 10 pieces, 3 sent again; pieces by size: 32 bytes 6, 64 bytes 4',
                      report.build(self.app))

    def test_not_for_the_newer_module(self):
        self.app.link.stats.mtu = 247
        self.app.version = 'F-1.31'
        self.app._link2_connect()
        self.assertFalse(self.app.l2c['on'])
        self.assertNotIn(frames.key_frame(0xA8), [bytes(k) for k in self.meter.keys])
        self.assertIn('careful mode     off (MTU 247', report.build(self.app))


class KeptLinkRestart(AppCase):
    """GitHub issue 21: with the older BLE112 module the link survives the meter's restart into update mode (it dropped
    only when the bootloader gave up after 30 s).  The companion asks on the same connection instead of waiting for a
    drop; a link that drops (BGM220S) still takes the reconnection path."""
    def setUp(self):
        super().setUp()
        old = app_mod.RESTART_POLL
        app_mod.RESTART_POLL = 0.05
        self.addCleanup(setattr, app_mod, 'RESTART_POLL', old)
        self.sent = []

    def test_update_mode_found_on_the_kept_link(self):
        answers = iter([None, None, (1, 1, 3)])
        self.app._boot_probe = lambda: next(answers, (1, 1, 3))
        self.app.link.send = self.sent.append
        t0 = time.time()
        self.app._enter_update_mode()
        self.assertLess(time.time() - t0, 5.0)
        self.assertEqual((self.app.mode, self.app.bl), ('bootloader', 'B-1.13'))
        self.assertEqual(self.sent, [frames.UPDATE_MODE_REQUEST])
        self.assertTrue(any('probe on the kept link' in t for _, t in self.app.events))

    def test_new_firmware_found_on_the_kept_link(self):
        self.app.mode, self.app.version = 'bootloader', 'F-1.18'
        calls = []

        def send(data):
            calls.append(bytes(data))
            if bytes(data) == bytes(frames.VERSION_REQUEST) and len(calls) >= 3:     # the restart takes a while
                self.app._ver = 'F-1.19'
            if bytes(data) == bytes(frames.BL_VERSION_REQUEST):
                self.app._blver = 'B-1.13'
        self.app.link.send = send
        old = app_mod.VERSION_WAIT
        app_mod.VERSION_WAIT = 0.05
        self.addCleanup(setattr, app_mod, 'VERSION_WAIT', old)
        self.app._wait_restart(lambda: self.app.mode == 'firmware' and self.app.version == 'F-1.19', 'failed', 'x',
                               timeout=5.0, poll=self.app._version_kept_link)
        self.assertEqual((self.app.mode, self.app.version, self.app.bl), ('firmware', 'F-1.19', 'B-1.13'))

    def test_a_write_failing_while_the_meter_restarts_does_not_stop_the_wait(self):
        # the owner's update 2026-11-07 21:07:52: the version question on the dying connection failed (BleakError,
        # now OSError from the link); the wait goes on and ends when the reconnection has found the new firmware
        self.app.mode, self.app.version = 'bootloader', 'F-1.22'

        def send(data):
            raise OSError('write failed: BleakError: disconnected')
        self.app.link.send = send

        def come_back():
            time.sleep(0.2)
            self.app.link.state = 'lost'
            time.sleep(0.2)
            self.app.link.state = 'connected'
            self.app.version, self.app.mode = 'F-1.23', 'firmware'   # what _ask_version finds after the reconnection
        threading.Thread(target=come_back, daemon=True).start()
        self.app._wait_restart(lambda: self.app.mode == 'firmware' and self.app.version == 'F-1.23', 'failed', 'x',
                               timeout=5.0, poll=self.app._version_kept_link)
        self.assertEqual((self.app.mode, self.app.version), ('firmware', 'F-1.23'))

    def test_an_unexpected_error_ends_the_update_with_its_message(self):
        def boom():
            raise KeyError('a bug')
        self.app._update_firmware = boom
        self.app._run_update('firmware')
        self.assertEqual(self.app.update['state'], 'error')
        self.assertIn('KeyError', self.app.update['message'])

    def test_a_dropped_link_still_reconnects(self):
        self.app._boot_probe = lambda: None              # no answer on the old connection: it is going away
        self.app.link.send = self.sent.append

        def drop_and_come_back():
            time.sleep(0.2)
            self.app.link.state = 'lost'
            time.sleep(0.2)
            self.app.link.state = 'connected'
            self.app.bl, self.app.mode = 'B-1.13', 'bootloader'      # what _ask_version finds after the reconnection
        threading.Thread(target=drop_and_come_back, daemon=True).start()
        self.app._enter_update_mode()
        self.assertEqual(self.app.mode, 'bootloader')


class Link2Connect(AppCase):
    """IMP-62: on a BLE112 link with F-1.31 the companion sets the pace and switches link 2 on; older firmware gets the
    note to update; the pace follows lost blocks (down 2, up 1 after 3 clean windows) and is saved per meter."""
    def setUp(self):
        super().setUp()
        self.meter.careful_fw = self.meter.adapt_fw = self.meter.l2_fw = True
        self.app._frame_t = time.time() + 3600
        self.app.version, self.app.fw_kind, self.app.mode = 'F-1.31', 'fast', 'firmware'
        self.app.link.stats.mtu = 23
        self.app.link.state = 'connected'
        self.app.link.device = ('AA:BB:CC:DD:EE:FF', '121GW')
        self.app.settings.pop('link_paces', None)
        old = app_mod.XDIAG_WAIT
        app_mod.XDIAG_WAIT = 0.2
        self.addCleanup(setattr, app_mod, 'XDIAG_WAIT', old)
        self.t = 1000.0

    def codes(self):
        return [frames._pair(bytes(k), 1) for k in self.meter.keys]

    def window(self, lost=0, blocks=50, readings=0):
        L = self.app.link
        self.app._pace_step(self.t)
        L.l2.stats['lost'] += lost
        L.l2.stats['blocks'] += blocks
        self.app._st_n += readings
        self.t += app_mod.PACE_WINDOW
        self.app._pace_step(self.t)

    def test_switched_on_with_the_start_pace(self):
        self.app._link2_connect()
        self.assertTrue(self.app.l2c['on'])
        self.assertEqual(self.codes()[-2:], [0xAA + app_mod.PACE_START, 0xA8])
        self.assertEqual(self.meter.l2_pace, app_mod.PACE_START)
        self.assertIn('link 2           on (F-1.31)', report.build(self.app))

    def test_a8_echo_missing_with_blocks_arriving_counts_as_on(self):
        """P6 (2026-12-13 13:18): the meter took 0xA8 but its echo was not seen; the blocks it then sends must stay
        decoded."""
        keys = []
        def key(code):
            keys.append(code)
            return True
        self.app._key_with_echo = key
        self.app._l2_request = lambda: keys.append(0xA8) or 'blocks'   # no echo, blocks came
        self.app._link2_connect()
        self.assertEqual(keys, [0xAA + app_mod.PACE_START, 0xA8])
        self.assertTrue(self.app.l2c['on'])
        self.assertTrue(self.app.link.l2_expected)
        self.assertTrue(any('no echo of 0xA8, but blocks arrive' in e for e in self.events()))

    def test_a8_echo_missing_without_blocks_stays_off(self):
        self.app._key_with_echo = lambda code: True
        self.app._l2_request = lambda: None
        self.app._link2_connect()
        self.assertFalse(self.app.l2c.get('on'))
        self.assertFalse(self.app.link.l2_expected)
        self.assertTrue(any('no echo of 0xA8 and no blocks' in e for e in self.events()))

    def l2_request_with(self, after_send):
        """P7: run _l2_request against a link whose answer to each 0xA8 is after_send(n) (n = 1, 2, ...); returns
        (result, number of 0xA8 sent)."""
        L = self.app.link
        sent = []
        def send(pkt, timeout=5.0):
            sent.append(bytes(pkt))
            after_send(len(sent))
        L.send = send
        return self.app._l2_request(), len(sent)

    def test_a8_not_sent_again_when_blocks_come(self):
        # P7: a second 0xA8 while link 2 runs stopped F-1.31 .. F-1.40 completely (ble/link2.s l2_request)
        L = self.app.link
        def blocks(n):
            L.l2.stats['blocks'] += 3                     # the meter switched link 2 on; its echo was lost
        self.assertEqual(self.l2_request_with(blocks), ('blocks', 1))

    def test_a8_sent_again_when_plain_frames_show_it_was_lost(self):
        L = self.app.link
        def plain_then_echo(n):
            if n == 1:
                L.plain_status += 5                       # status frames go on plain: the 0xA8 did not arrive
            else:
                self.app._key_echo = frames.key_frame(0xA8)
        self.assertEqual(self.l2_request_with(plain_then_echo), ('echo', 2))

    def test_a8_not_sent_again_into_silence(self):
        self.assertEqual(self.l2_request_with(lambda n: None), (None, 1))

    def events(self):
        return [text for _, text in self.app.events]

    def test_older_firmware_gets_the_note(self):
        self.app.version = 'F-1.30'
        self.app._link2_connect()
        self.assertFalse(self.app.l2c['on'])
        self.assertNotIn(0xA8, self.codes())
        self.assertIn('update the firmware', self.app.link2_note())

    def test_pace_down_on_loss_up_after_clean_windows_saved(self):
        self.app._link2_connect()
        self.window(lost=2)
        self.assertEqual(self.app.l2c['pace'], app_mod.PACE_START - app_mod.PACE_DOWN)
        self.assertEqual(self.app.settings['link_paces'], {'AA:BB:CC:DD:EE:FF': app_mod.PACE_START - app_mod.PACE_DOWN})
        for _ in range(app_mod.PACE_UP_CLEAN):
            self.window()
        self.assertEqual(self.app.l2c['pace'], app_mod.PACE_START - app_mod.PACE_DOWN + 1)
        self.assertEqual(self.meter.l2_pace, self.app.l2c['pace'])

    def test_saved_pace_used_and_cleared_after_an_update(self):
        self.app.settings['link_paces'] = {'AA:BB:CC:DD:EE:FF': 5}
        self.app.settings['link_paces_by'] = report.app_version()
        self.app._link2_connect()
        self.assertEqual(self.app.l2c['pace'], 5)
        self.app.settings['link_paces_by'] = 'companion-v1.2.37'
        self.app.l2c = {'on': False}
        self.app._link2_connect()
        self.assertEqual(self.app.l2c['pace'], app_mod.PACE_START)

    def test_a_stalled_link_saves_a_slower_pace(self):
        self.app._link2_connect()
        self.app._pace_fail('the link stalled')
        self.assertEqual(self.app.settings['link_paces'], {'AA:BB:CC:DD:EE:FF': app_mod.PACE_START - app_mod.PACE_DOWN})

    def test_asked_again_when_the_meter_left_link_2(self):
        self.app._link2_connect()
        n = self.codes().count(0xA8)
        self.window(blocks=0, readings=20)                 # readings, but no block: plain frames again
        self.assertEqual(self.codes().count(0xA8), n + 1)
        self.assertTrue(any('link 2 set again' in e for _, e in self.app.events))

    def test_small_pieces_with_link_2(self):
        self.assertTrue(self.app.small_pieces())          # before link 2: careful pieces
        self.assertEqual(self.app._l2_block_time(), 0.0)
        self.app._link2_connect()
        self.assertTrue(self.app.small_pieces())          # F-1.31 pauses link 2 on page Ld: its answers go plain
        self.app.version = 'F-1.32'
        self.assertTrue(self.app.careful_wanted())
        self.assertTrue(self.app.small_pieces())          # issue 49: a lost block loses a whole answer, link 2 or not
        block = app_mod.PACE_TICKS[app_mod.PACE_START] * frames.L2_TICK_S
        self.assertAlmostEqual(self.app._l2_block_time(), block)
        self.assertIn('careful mode     on: card and settings answers in adaptive small pieces (old BLE112 module, '
                      'MTU 23), link 2 on', report.build(self.app))
        c = card.Client(lambda _b: None, None)
        c.block_time = block
        self.assertAlmostEqual(c.l2_wait(), 2.0 * 17 * block + 1.0)                       # 243 bytes: 17 blocks
        self.assertAlmostEqual(c.l2_wait(card.ANSWER_HEAD + 16), 2.0 * 2 * block + 1.0)   # a 16-byte piece: 2
        c.block_time = 0.1
        c.answers = queue.Queue()
        t0 = time.monotonic()
        with self.assertRaises(card.CardError):
            c.request(card.T_CHUNK, card.chunk_request(0, 16), timeout=0.1, retries=1, answer=card.ANSWER_HEAD + 16)
        dt = time.monotonic() - t0
        self.assertGreaterEqual(dt, 1.4)                   # raised to 2 x 2 blocks x 0.1 s + 1 s
        self.assertLess(dt, 3.0)                           # not to the 243-byte wait (4.4 s)

    def test_careful_pieces_and_pages_ask_for_their_own_wait(self):
        """A careful CHUNK names 11 + its piece size, a paged GET 11 + entries x 4 (issue 49)."""
        seen = []

        class Rec:
            cancelled = False

            def request(self, rtype, payload=b'', timeout=None, retries=1, answer=card.ANSWER_MAX, early=False):
                seen.append((rtype, answer))
                raise card.CardError('no answer')
        with self.assertRaises(card.CardError):
            card.Card(Rec(), careful=True)._careful_chunks(100)
        self.assertEqual({a for t, a in seen if t == card.T_CHUNK},
                         {card.ANSWER_HEAD + s for s in card.CAREFUL_SIZES if s <= card.CAREFUL_START})
        seen.clear()
        with self.assertRaises(card.CardError):
            meter_settings.Settings(Rec(), paged=True)._paged_get()
        self.assertEqual(seen[0][1], card.ANSWER_HEAD + 4 * meter_settings.GET_PAGE_FIRST)

    def test_paused_on_page_ld(self):
        """F-1.31 sends its page Ld answers plain (no blocks): page Ld windows are not judged (P8 (d))."""
        self.app._link2_connect()
        self.app.desk = True
        self.window(lost=5)
        self.assertEqual(self.app.l2c['pace'], app_mod.PACE_START)
        self.assertIsNone(self.app.l2c.get('want'))

    def ld_start(self):
        """P8: F-1.32 (TEXT blocks on page Ld), link 2 on, page Ld shown; the keys sent so far."""
        self.app.version = 'F-1.32'
        self.app._link2_connect()
        self.app.desk = True
        return len(self.codes())

    def leave_ld(self):
        self.app.desk = False
        self.app._pace_step(self.t)

    def test_page_ld_loss_lowers_after_leaving_and_saves_at_once(self):
        n = self.ld_start()
        self.window(lost=3)
        down = app_mod.PACE_START - app_mod.PACE_DOWN
        self.assertEqual(len(self.codes()), n)                         # no key while page Ld owns the link
        self.assertEqual(self.app.l2c['pace'], app_mod.PACE_START)
        self.assertEqual(self.app.l2c['want'], down)
        self.assertEqual(self.app.settings['link_paces'], {'AA:BB:CC:DD:EE:FF': down})
        self.leave_ld()
        self.assertEqual(self.codes()[-1], 0xAA + down)
        self.assertEqual(self.app.l2c['pace'], down)
        self.assertIsNone(self.app.l2c['want'])

    def test_page_ld_clean_windows_one_step_up_saved_once_sent(self):
        n = self.ld_start()
        for _ in range(app_mod.PACE_UP_CLEAN + 3):                     # more clean windows: still one step
            self.window()
        self.assertEqual(len(self.codes()), n)
        self.assertEqual(self.app.l2c['want'], app_mod.PACE_START + 1)
        self.assertNotIn('AA:BB:CC:DD:EE:FF', self.app.settings.get('link_paces') or {})   # untried: not saved
        self.leave_ld()
        self.assertEqual(self.codes()[-1], 0xAA + app_mod.PACE_START + 1)
        self.assertEqual(self.app.l2c['pace'], app_mod.PACE_START + 1)
        self.assertEqual(self.app.settings['link_paces'], {'AA:BB:CC:DD:EE:FF': app_mod.PACE_START + 1})

    def test_page_ld_windows_without_blocks_not_judged(self):
        self.ld_start()
        for _ in range(app_mod.PACE_UP_CLEAN + 1):
            self.window(blocks=0)                                      # page shown, no answer queued
        self.assertIsNone(self.app.l2c.get('want'))
        self.assertEqual(self.app.l2c['clean'], 0)

    def test_wanted_pace_waits_for_the_card_job(self):
        self.ld_start()
        self.window(lost=1)
        self.app.desk = False
        self.app.card_st['busy'] = True                                # the job still holds the link after _close_ld
        n = len(self.codes())
        self.app._pace_step(self.t)
        self.assertEqual(len(self.codes()), n)
        self.assertEqual(self.app.l2c['want'], app_mod.PACE_START - app_mod.PACE_DOWN)
        self.app.card_st['busy'] = False
        self.app._pace_step(self.t)
        self.assertEqual(self.codes()[-1], 0xAA + app_mod.PACE_START - app_mod.PACE_DOWN)
        self.assertIsNone(self.app.l2c['want'])

    def test_page_ld_window_of_only_damaged_blocks_is_a_loss(self):
        self.ld_start()
        self.window(lost=2, blocks=0)                                  # every block of the window failed to decode
        self.assertEqual(self.app.l2c['want'], app_mod.PACE_START - app_mod.PACE_DOWN)

    def test_failed_send_of_the_wanted_pace_kept_noted_once(self):
        self.ld_start()
        self.window(lost=1)
        self.app.desk = False
        def busy(idx, why):
            raise RuntimeError('the link is busy')
        self.app._pace_change = busy
        for _ in range(3):
            self.app._pace_step(self.t)
        self.assertEqual(self.app.l2c['want'], app_mod.PACE_START - app_mod.PACE_DOWN)
        self.assertEqual(sum('the link is busy' in e for _, e in self.app.events), 1)

    def test_a_stall_clears_the_wanted_pace(self):
        self.ld_start()
        for _ in range(app_mod.PACE_UP_CLEAN):
            self.window()
        self.assertEqual(self.app.l2c['want'], app_mod.PACE_START + 1)
        self.app._pace_fail('the link stalled')
        self.assertIsNone(self.app.l2c['want'])
        self.assertEqual(self.app.l2c['pace'], app_mod.PACE_START - app_mod.PACE_DOWN)



if __name__ == '__main__':
    unittest.main()

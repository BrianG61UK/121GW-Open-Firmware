"""The meter API of firmware F-1.33 on (ble/bfapi.s): the program opens page Ld itself for a card operation (SHOW 39)
and shows the page before again afterwards, WHERE and SHOW as commands, LEAVE while the version is not known, and the
decoding of link-2 blocks the meter still sends from an earlier connection."""
import time
import unittest

from support import card, frames
from test_app import AppCase, wait
from meter121 import app as app_mod, link
import test_frames as TF


class ApiCase(AppCase):
    def setUp(self):
        super().setUp()
        self.meter.api_fw = True
        self.meter.on_ld = False
        self.meter.item = 0
        self.app.version = 'F-1.38'
        self.app.desk = False
        self.app._frame_t = time.time() + 3600         # status frames "arriving": the desk watcher does not ask
        old = app_mod.SHOW_WAIT, app_mod.LD_OPEN_WAIT
        app_mod.SHOW_WAIT, app_mod.LD_OPEN_WAIT = 0.3, 0.5
        self.addCleanup(lambda: (setattr(app_mod, 'SHOW_WAIT', old[0]), setattr(app_mod, 'LD_OPEN_WAIT', old[1])))

    def types(self):
        return [t for t, _ in self.meter.sent]


class OpenLd(ApiCase):
    def test_card_list_opens_page_ld_and_shows_the_page_before_again(self):
        self.meter.item = 22
        st = self.card_op({'card_list': True})
        self.assertIsNone(st['error'])
        self.assertTrue(st['files'])
        shows = [p[0] for t, p in self.meter.sent if t == card.T_SHOW]
        self.assertEqual(shows, [39, 22])
        self.assertEqual(self.meter.item, 22)
        self.assertFalse(self.meter.on_ld)
        self.assertFalse(self.app.desk)
        self.assertTrue(self.app.state()['meter_api'])

    def test_page_ld_already_shown_is_left_shown(self):
        self.meter.item, self.meter.on_ld = 39, True
        st = self.card_op({'card_list': True})
        self.assertIsNone(st['error'])
        self.assertNotIn(card.T_SHOW, self.types())
        self.assertTrue(self.meter.on_ld)

    def test_refusal_names_the_reason_and_runs_nothing(self):
        self.meter.where_flags = 1 << 1                # logging
        st = self.card_op({'card_list': True})
        self.assertIn('it is logging', st['error'])
        self.assertNotIn(card.T_LIST, self.types())
        self.assertEqual(self.meter.item, 0)

    def test_page_ld_silent_after_show_goes_back(self):
        self.meter.item, self.meter.show_ld_late = 24, True
        st = self.card_op({'card_list': True})
        self.assertIn('did not answer on page Ld', st['error'])
        self.assertEqual([p[0] for t, p in self.meter.sent if t == card.T_SHOW], [39, 24])
        self.assertEqual(self.meter.item, 24)

    def test_cancel_while_page_ld_is_opened_still_shows_the_page_before(self):
        self.meter.item = 22
        send = self.meter.send
        def cancelling(pkt, timeout=None):
            if bytes(pkt)[2:3] == bytes([card.T_SHOW]) and bytes(pkt)[6] == 39:
                self.app.card_cancel()                 # the user's Cancel while the program shows page Ld
            return send(pkt, timeout)
        self.app.link.send = cancelling
        self.card_op({'card_list': True})
        self.assertEqual([p[0] for t, p in self.meter.sent if t == card.T_SHOW][-1], 22)
        self.assertEqual(self.meter.item, 22)
        self.assertFalse(self.meter.on_ld)

    def test_show_39_answer_lost_page_shown_before_again(self):
        self.meter.item, self.meter.lose_show_answers = 24, 2
        st = self.card_op({'card_list': True})
        self.assertIn('did not answer the request to show page Ld', st['error'])
        self.assertEqual(self.meter.item, 24)
        self.assertFalse(self.meter.on_ld)
        self.assertNotIn(card.T_LIST, self.types())

    def test_leave_while_the_operation_showed_page_ld(self):
        self.app.card_st['busy'] = True                # a card operation that opened page Ld runs
        self.addCleanup(self.app.card_st.__setitem__, 'busy', False)
        self.assertEqual(self.app.command({'leave_ld': True}), {'ok': True})

    def test_plain_bytes_on_page_ld_take_the_decoder_out(self):
        self.app.link.l2_expected = True
        self.app._plain_on_ld()
        self.assertFalse(self.app.link.l2_expected)
        self.app.link.l2_expected, self.app.link.l2.locked = True, True
        self.app._plain_on_ld()
        self.assertTrue(self.app.link.l2_expected)

    def test_older_firmware_still_needs_page_ld(self):
        self.app.version = 'F-1.32'
        with self.assertRaises(RuntimeError) as e:
            self.app.command({'card_list': True})
        self.assertIn('show the SETUP page Ld', str(e.exception))
        self.assertEqual(self.meter.sent, [])

    def test_settings_need_no_page_ld(self):
        items = self.app.command({'settings_get': True})['items']
        self.assertTrue(items)
        self.assertNotIn(card.T_SHOW, self.types())
        self.assertFalse(self.meter.on_ld)


class WhereShow(ApiCase):
    def test_where(self):
        self.meter.item = 48
        r = self.app.command({'where': True})
        self.assertEqual((r['item'], r['dial'], r['flags']), (48, 2, 0))

    def test_show_page(self):
        r = self.app.command({'show_page': 21})
        self.assertEqual(r['item'], 21)
        self.assertEqual(self.meter.item, 21)

    def test_show_page_not_reachable(self):
        self.meter.unreachable = {30}
        with self.assertRaises(RuntimeError) as e:
            self.app.command({'show_page': 30})
        self.assertIn('does not exist in this function', str(e.exception))
        self.assertEqual(self.meter.item, 0)

    def test_show_page_refused_while_edited(self):
        self.meter.edit = 1
        with self.assertRaises(RuntimeError) as e:
            self.app.command({'show_page': 21})
        self.assertIn('being changed', str(e.exception))

    def test_show_page_range(self):
        for bad in (13, 19, 49, -1, True, '21'):
            with self.assertRaises(ValueError):
                self.app.command({'show_page': bad})
        self.assertEqual(self.meter.sent, [])

    def test_older_firmware_has_no_api(self):
        self.app.version = 'F-1.32'
        for c in ({'where': True}, {'show_page': 21}):
            with self.assertRaises(RuntimeError):
                self.app.command(c)
        self.assertEqual(self.meter.sent, [])


class LeaveUnknown(AppCase):
    """Connected while page Ld was shown: the version is not known (it is asked once the page is left), LEAVE is tried."""
    def setUp(self):
        super().setUp()
        self.app.version, self.app.fw_kind = None, 'unknown'
        self.go_desk()

    def test_leave_sent_and_taken(self):
        self.meter.fast_leave = True
        self.assertTrue(self.app._leave_possible())
        self.assertEqual(self.app.command({'leave_ld': True}), {'ok': True})
        self.assertFalse(self.meter.on_ld)

    def test_firmware_without_leave_gets_the_old_message(self):
        with self.assertRaises(RuntimeError) as e:
            self.app.command({'leave_ld': True})
        self.assertIn('press SETUP on the meter', str(e.exception))


class KeptLink2(unittest.TestCase):
    """IMP-62: the meter keeps link 2 over a Bluetooth disconnect; a new connection decodes its blocks from the start."""
    def test_new_connection_decodes_a_link_2_left_on(self):
        got = []
        L = link.MeterLink(lambda kind, f, t: got.append((kind, f)))
        L.new_connection()
        self.assertTrue(L.l2_expected)
        L._rx(TF.state_block(0) + TF.read_block(1) + TF.block(2, 2, [5] + list(frames.key_frame(0xB2))), time.time())
        self.assertEqual([f for k, f in got if k == frames.STATUS], TF.EXPECT)
        self.assertIn((frames.KEY_ECHO, frames.key_frame(0xB2)), got)
        self.assertTrue(L.l2.locked)


if __name__ == '__main__':
    unittest.main()

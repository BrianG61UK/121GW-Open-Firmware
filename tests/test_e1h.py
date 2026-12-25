"""A damaged card answer on link 2 is asked for again once the meter has been quiet frames.L2_QUIET, not at the timeout
(design E1h, 2026-12-15: on the old BLE112 module bytes are lost when the radio stalls; F-1.46 trace).  card.Client's
early end, the link 2 decoder's partial-block watch (frames.Link2.mark_partial, link.MeterLink), the app wiring."""
import queue
import threading
import time
import unittest

from support import FakeMeter, card, frames, make_client, sample_files
from test_app import AppCase
from test_frames import block

QUIET = frames.L2_QUIET
SLACK = 0.8                                            # allowed lateness of the early send (0.05 s slices, scheduling;
#   0.3 was passed by 0.355 s on the macOS x86_64 runner, run 51709137579).  QUIET + SLACK = 1.3 s stays below the
#   gap a send at the timeout would give in every test here (smallest: test 2, 3.0 - 1.45 = 1.55 s), so "early, not
#   at the timeout" is still what the check proves.


class Damage:
    """The (lost + partial, last_rx) a test drives, as link.MeterLink.l2_damage gives it."""
    def __init__(self):
        self.lost, self.last_rx = 0, 0.0

    def __call__(self):
        return self.lost, self.last_rx

    def notify(self, loss=0):
        self.lost += loss
        self.last_rx = time.monotonic()


def seq_of(pkt):
    return pkt[3] | pkt[4] << 8


class ClientEarlyEnd(unittest.TestCase):
    """card.Client.request with early=True: tests (1) .. (6), (9), (13) of design.md E1h."""

    def setUp(self):
        self.answers = queue.Queue()
        self.sends = []
        self.dmg = Damage()
        self.on_send = []                              # per send: a function (pkt) run after the send is recorded
        self.c = card.Client(self._send, self.answers)
        self.c.damage = self.dmg

    def _send(self, pkt):
        self.sends.append(time.monotonic())
        n = len(self.sends)
        if n <= len(self.on_send) and self.on_send[n - 1]:
            self.on_send[n - 1](pkt)

    def later(self, delay, fn):
        t = threading.Timer(delay, fn)
        t.daemon = True
        t.start()
        self.addCleanup(t.cancel)

    def answer_to(self, pkt):
        self.answers.put(card.answer_packet(seq_of(pkt), card.ST_OK, 0, b'ok'))

    def test_1_loss_then_quiet_sends_again_after_quiet(self):
        self.on_send = [lambda p: self.later(0.1, lambda: self.dmg.notify(1)), self.answer_to]
        r = self.c.request(card.T_CHUNK, b'\x00\x00', timeout=3.0, retries=2, early=True)
        self.assertEqual(r[0], card.ST_OK)
        self.assertEqual(len(self.sends), 2)
        gap = self.sends[1] - self.dmg.last_rx
        self.assertGreaterEqual(gap, QUIET)
        self.assertLessEqual(gap, QUIET + SLACK)

    def test_2_no_second_send_while_notifications_go_on(self):
        def stream(p):
            self.later(0.05, lambda: self.dmg.notify(1))
            for i in range(1, 8):                          # every 0.2 s for 1.4 s more
                self.later(0.05 + 0.2 * i, self.dmg.notify)
        self.on_send = [stream, self.answer_to]
        self.c.request(card.T_CHUNK, b'\x00\x00', timeout=3.0, retries=2, early=True)
        self.assertEqual(len(self.sends), 2)
        gap = self.sends[1] - self.dmg.last_rx
        self.assertGreaterEqual(gap, QUIET)
        self.assertLessEqual(gap, QUIET + SLACK)
        self.assertGreaterEqual(self.sends[1] - self.sends[0], 1.4 + QUIET)

    def test_3_no_loss_waits_the_timeout(self):
        self.on_send = [lambda p: self.later(0.1, self.dmg.notify), self.answer_to]
        self.c.request(card.T_CHUNK, b'\x00\x00', timeout=1.5, retries=2, early=True)
        self.assertGreaterEqual(self.sends[1] - self.sends[0], 1.5)

    def test_4_a_whole_answer_is_taken_even_with_a_loss_after_it(self):
        def whole_then_loss(p):
            self.answer_to(p)
            self.dmg.notify(1)
        self.on_send = [whole_then_loss]
        r = self.c.request(card.T_CHUNK, b'\x00\x00', timeout=3.0, retries=2, early=True)
        self.assertEqual(r, (card.ST_OK, 0, b'ok'))
        self.assertEqual(len(self.sends), 1)

    def test_5_without_damage_waits_the_timeout(self):
        self.c.damage = None
        self.on_send = [lambda p: self.later(0.1, lambda: self.dmg.notify(1)), self.answer_to]
        self.c.request(card.T_CHUNK, b'\x00\x00', timeout=1.5, retries=2, early=True)
        self.assertGreaterEqual(self.sends[1] - self.sends[0], 1.5)

    def test_6_a_loss_without_a_notification_after_the_send_waits_the_timeout(self):
        self.dmg.notify()                                  # the last notification before the send
        self.on_send = [lambda p: setattr(self.dmg, 'lost', self.dmg.lost + 1), self.answer_to]
        self.c.request(card.T_CHUNK, b'\x00\x00', timeout=1.5, retries=2, early=True)
        self.assertGreaterEqual(self.sends[1] - self.sends[0], 1.5)

    def test_9_a_loss_counted_during_the_send_counts(self):
        def loss_in_send(p):
            self.dmg.lost += 1                             # before the send returns
            self.later(0.1, self.dmg.notify)               # then one notification after it
        self.on_send = [loss_in_send, self.answer_to]
        self.c.request(card.T_CHUNK, b'\x00\x00', timeout=3.0, retries=2, early=True)
        gap = self.sends[1] - self.dmg.last_rx
        self.assertGreaterEqual(gap, QUIET)
        self.assertLessEqual(gap, QUIET + SLACK)

    def test_13_format_keeps_its_full_wait(self):
        self.on_send = [lambda p: self.later(0.1, lambda: self.dmg.notify(1))]
        t0 = time.monotonic()
        with self.assertRaises(card.CardError):
            self.c.request(card.T_FORMAT, b'', timeout=1.5, retries=1)
        self.assertGreaterEqual(time.monotonic() - t0, 1.5)


class CarefulCallers(unittest.TestCase):
    """Tests (14) and (15): the careful CHUNK and LIST requests use the early end (card.py passes early=True)."""

    def setUp(self):
        old = dict(card.TIMEOUTS)
        for k in card.TIMEOUTS:
            card.TIMEOUTS[k] = 3.0
        self.addCleanup(card.TIMEOUTS.update, old)
        for name in ('CAREFUL_WAIT_MIN', 'CAREFUL_WAIT_START'):
            self.addCleanup(setattr, card, name, getattr(card, name))
            setattr(card, name, 3.0)
        self.m = FakeMeter(sample_files())
        self.m.careful_fw = True
        self.dmg = Damage()
        self.times = []

    def client(self, rtype):
        """A client whose first request of `rtype` is swallowed (its answer damaged on the way): a loss and one
        notification 0.1 s after the send, then quiet."""
        state = {'done': False}

        def send(pkt, timeout=None):
            if pkt[2] == rtype:
                self.times.append(time.monotonic())
                if not state['done']:
                    state['done'] = True
                    t = threading.Timer(0.1, lambda: self.dmg.notify(1))
                    t.daemon = True
                    t.start()
                    return
            self.m.send(pkt)
        c = card.Client(send, self.m.answers)
        c.damage = self.dmg
        return c

    def check(self):
        self.assertGreaterEqual(len(self.times), 2)
        gap = self.times[1] - self.dmg.last_rx
        self.assertGreaterEqual(gap, QUIET)
        self.assertLessEqual(gap, QUIET + SLACK)

    def test_14_careful_chunk(self):
        name = 'LOG0001.CSV'
        data = self.m.files[name][0]
        got = bytearray()
        card.Card(self.client(card.T_CHUNK), careful=True, packed=False).read_file(name, len(data), got.extend)
        self.assertEqual(bytes(got), data)
        self.check()

    def test_15_careful_list(self):
        names = {e['name'] for e in card.Card(self.client(card.T_LIST), careful=True).list()}
        self.assertIn('LOG0001.CSV', names)
        self.check()


def text_blocks(data, seq0):
    """The TEXT blocks of `data` (15 bytes each, firmware ble/link2.s), sequence numbers from seq0 (mod 64)."""
    out, seq = b'', seq0
    for i in range(0, len(data), frames.L2_TEXT_MAX):
        part = data[i:i + frames.L2_TEXT_MAX]
        out += block(frames.L2_TEXT, seq & 0x3F, [len(part)] + list(part))
        seq += 1
    return out, seq & 0x3F


class DecoderPartial(unittest.TestCase):
    """frames.Link2 keep-or-drop after a stale partial block: tests (12b), (12c), (12d)."""

    def locked(self, seq0=0):
        l2 = frames.Link2()
        first, nxt = text_blocks(bytes(range(30)), seq0)       # two blocks: lock, both decoded
        plain, _ = l2.feed(first)
        self.assertTrue(l2.locked)
        self.assertEqual(plain, bytes(range(30)))
        return l2, nxt

    def test_12b_exact_window_with_a_wrong_sequence_is_dropped(self):
        l2, nxt = self.locked()
        blk, _ = text_blocks(b'ABCDEFGHIJ', nxt + 1)        # the block after the expected one
        l2.feed(blk[:12])
        l2.mark_partial()
        plain, _ = l2.feed(blk[12:] + text_blocks(b'xyz', nxt + 2)[0])
        self.assertEqual(l2.stats['partial'], 1)
        self.assertNotIn(b'ABCDEFGHIJ', plain)             # the joined window was exact but out of sequence: dropped

    def test_12c_sequence_wraps_from_63_to_0(self):
        l2, nxt = self.locked(seq0=62)                     # blocks 62, 63
        self.assertEqual(nxt, 0)
        blk, _ = text_blocks(b'wrapped', 0)
        l2.feed(blk[:9])
        l2.mark_partial()
        plain, _ = l2.feed(blk[9:])
        self.assertEqual(plain, b'wrapped')                # kept: exact, sequence (63 + 1) & 0x3F
        self.assertEqual(l2.stats['partial'], 1)

    def test_12d_one_block_answer_after_a_drop_decodes_at_once(self):
        l2, nxt = self.locked()
        short = text_blocks(b'0123456789ABCDE', nxt)[0][:14]   # a block that lost its last 6 bytes
        l2.feed(short)
        l2.mark_partial()
        one, _ = text_blocks(b'one', nxt + 1)
        plain, _ = l2.feed(one)
        self.assertEqual(plain, b'one')
        self.assertTrue(l2.locked)


class LinkPartialWatch(unittest.TestCase):
    """link.MeterLink._rx with a damaged block stream: tests (7), (10), (11), (12)."""

    def setUp(self):
        from meter121 import link
        self.got = []
        self.L = link.MeterLink(lambda kind, frame, t: self.got.append((kind, frame)))
        self.L.l2_expected = True

    def rx(self, data):
        done = threading.Event()
        self.L._loop.call_soon_threadsafe(lambda: (self.L._rx(data, time.time()), done.set()))
        self.assertTrue(done.wait(2.0))

    def answers(self):
        return [f for k, f in self.got if k == frames.BFT]

    def stream(self, seqno, seq0, data=b'x' * 40):
        return text_blocks(card.answer_packet(seqno, card.ST_OK, 0, data), seq0)

    def test_7a_short_block_mid_answer_counts_lost(self):
        a, _ = self.stream(1, 0)                           # 4 blocks
        self.rx(a[:40] + a[46:])                           # block 2 lost 6 bytes: the next windows do not decode
        self.assertEqual(self.L.l2.stats['lost'], 1)       # 34 bytes after block 1: one bad window, 14 bytes held
        self.assertEqual(self.answers(), [])
        self.assertEqual(self.L.l2_damage(), (1, self.L.last_rx))

    def test_7b_short_last_block_counts_partial_and_is_dropped(self):
        a, nxt = self.stream(1, 0)
        self.rx(a[:-4])                                    # the last block lost its last 4 bytes
        time.sleep(QUIET + 0.2)
        self.assertEqual(self.L.l2.stats['partial'], 1)
        self.assertEqual(len(self.L.l2.buf), 16)           # kept until the next bytes decide
        self.assertEqual(self.L.l2_damage(), (1, self.L.last_rx))
        b, _ = self.stream(2, nxt)
        self.rx(b)
        self.assertEqual(self.answers(), [card.answer_packet(2, card.ST_OK, 0, b'x' * 40)])
        self.assertEqual(len(self.L.l2.buf), 0)            # no old bytes left
        self.assertEqual(self.L.l2.stats['lost'], 1)       # the missing block, by its sequence gap

    def test_10_block_split_under_quiet_decodes_without_a_count(self):
        a, _ = self.stream(1, 0)
        self.rx(a[:50])
        time.sleep(QUIET - 0.4)                            # 0.1 s: well under L2_QUIET also on a loaded CI runner (0.4 s
                                                           # failed on the macOS x86_64 runner 2026-12-23, run 51412503243)
        self.rx(a[50:])
        self.assertEqual(self.answers(), [card.answer_packet(1, card.ST_OK, 0, b'x' * 40)])
        self.assertEqual((self.L.l2.stats['lost'], self.L.l2.stats['partial']), (0, 0))

    def test_11_block_split_07_s_is_kept(self):
        a, _ = self.stream(1, 0)
        self.rx(a[:50])
        time.sleep(QUIET + 0.2)
        self.rx(a[50:])
        self.assertEqual(self.answers(), [card.answer_packet(1, card.ST_OK, 0, b'x' * 40)])
        self.assertEqual((self.L.l2.stats['lost'], self.L.l2.stats['partial']), (0, 1))

    def test_12_block_short_by_its_last_byte_is_dropped(self):
        a, nxt = self.stream(1, 0)
        self.rx(a[:-1])                                    # the answer's last block lost its last byte
        time.sleep(QUIET + 0.2)
        self.assertEqual(self.L.l2.stats['partial'], 1)
        b, _ = self.stream(2, nxt)
        self.rx(b)
        self.assertEqual(self.answers(), [card.answer_packet(2, card.ST_OK, 0, b'x' * 40)])
        self.assertTrue(self.L.l2.locked)


class AppWiring(AppCase):
    """Test (7), app part: the card client of an operation reads the link's damage; the pager does not."""

    def test_card_client_has_the_link_damage(self):
        with self.app._ops('test', need_desk=False, wait=0.0) as (sender, client):
            self.assertEqual(client.damage, self.app.link.l2_damage)
            self.app.link.l2.stats['lost'] = 3
            self.app.link.l2.stats['partial'] = 2
            self.app.link.l2_expected = True
            self.assertEqual(client.damage(), (5, self.app.link.last_rx))


if __name__ == '__main__':
    unittest.main()

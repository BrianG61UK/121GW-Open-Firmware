"""Transfers with several packets on the way (our module firmware, transfer.Sender with send_ahead) against a fake meter
that behaves as the firmware's page Ld does (firmware/src/ble/bft.s): it handles one packet at a time, up to 511 more
bytes wait in its ring, and it hears nothing while it writes to the card."""
import queue
import random
import struct
import unittest
import zlib
from unittest import mock

import support      # noqa: F401  (the import path)
from meter121 import transfer
from meter121.frames import crc16

RING = 511                      # bft_ring: 512 bytes, one stays free
STAGE, PACKED_STAGE = 8192, 6144


class Meter(queue.Queue):
    """The sender's answer queue; the meter works while the sender waits in get()."""

    def __init__(self, ahead=True, lose_packets=(), lose_answers=(), damage=()):
        super().__init__()
        self.sender = transfer.Sender(self.take, send_ahead=self.take if ahead else None)
        self.sender.answers = self
        self.lose_packets, self.lose_answers, self.damage = list(lose_packets), list(lose_answers), list(damage)
        self.inbox, self.most, self.deaf, self.overrun = [], 0, 0, 0
        self.expected, self.file, self.staged, self.stream, self.writes = 0, bytearray(), 0, bytearray(), 0
        self.cancel_at = None

    def take(self, pkt):
        seq = struct.unpack_from('<H', pkt, 3)[0]
        if pkt[2] == transfer.T_DATA and seq in self.lose_packets:
            self.lose_packets.remove(seq)
            return
        self.inbox.append(bytes(pkt))
        self.most = max(self.most, len(self.inbox))
        if sum(len(p) for p in self.inbox[1:]) > RING:
            self.overrun += 1

    def get(self, *args, **kw):
        if self.empty() and self.inbox:
            self.work(self.inbox.pop(0))
        return super().get(*args, **kw)

    def work(self, pkt):
        kind, seq, n = struct.unpack_from('<BHB', pkt, 2)
        data = pkt[6:6 + n]
        assert crc16(pkt[2:6 + n]) == struct.unpack_from('<H', pkt, 6 + n)[0]
        if kind == transfer.T_START:
            self.size, self.crc = struct.unpack_from('<II', data)
            self.packed = len(data) > 8 and bool(data[8] & transfer.PACKED)
        elif kind == transfer.T_DATA:
            if seq == self.cancel_at:
                self.sender.cancelled = True
            if seq in self.damage:
                self.damage.remove(seq)
                return self.put((seq, 1, self.expected))
            if seq == self.expected:
                self.expected += 1
                self.unpack(data) if self.packed else self.plain(data)
            elif seq != self.expected - 1:
                return self.put((seq, 2, self.expected))
        elif kind == transfer.T_END:
            ok = len(self.file) == self.size and zlib.crc32(self.file) & 0xFFFFFFFF == self.crc
            return self.put((seq, 0 if ok else 0x12, 0))
        if kind == transfer.T_DATA and seq in self.lose_answers:
            self.lose_answers.remove(seq)
            return
        self.put((seq, 0, self.expected))

    def card(self):
        self.staged = 0
        self.writes += 1
        self.deaf += len(self.inbox)
        self.inbox.clear()

    def plain(self, data):
        self.file += data
        self.staged += len(data)
        if self.staged > STAGE - transfer.MAX_PAYLOAD or len(self.file) == self.size:
            self.card()

    def unpack(self, data):
        self.stream += data
        while len(self.stream) >= 4:
            raw, packed = struct.unpack_from('<HH', self.stream)
            length = packed & 0x7FFF
            if len(self.stream) < 4 + length:
                break
            if self.staged + raw > PACKED_STAGE:
                self.card()
            piece = bytes(self.stream[4:4 + length])
            self.file += piece if packed & 0x8000 else zlib.decompress(piece, -15)
            self.staged += raw
            del self.stream[:4 + length]
        if len(self.file) == self.size:
            self.card()


def sample(size=60000):
    rng = random.Random(4)
    text = b''.join(b'%d;%d\n' % (i, rng.randrange(5000)) for i in range(4000))
    return (text[:size // 2] + bytes(rng.randrange(256) for _ in range(9000)) + b'\xFF' * 20000)[:size]


class Ahead(unittest.TestCase):
    def setUp(self):
        for name, value in (('TIMEOUT_DATA', 0.05), ('AHEAD_WAIT', 0.05), ('AHEAD_SETTLE', 0.0)):
            p = mock.patch.object(transfer, name, value, create=True)
            p.start()
            self.addCleanup(p.stop)
        self.data = sample()

    def run_it(self, packed, **kw):
        m = Meter(**kw)
        m.sender.run(self.data, packed=packed)
        self.assertEqual(bytes(m.file), self.data)
        self.assertGreater(m.writes, 5)
        return m

    def test_nothing_is_lost_while_the_card_is_written(self):
        for packed in (True, False):
            with self.subTest(packed=packed):
                m = self.run_it(packed)
                self.assertGreater(m.most, 1)
                self.assertEqual((m.deaf, m.overrun), (0, 0))
                self.assertEqual(m.sender.stats['sends'], m.sender.stats['packets'])

    def test_one_at_a_time_without_send_ahead(self):
        self.assertEqual(self.run_it(True, ahead=False).most, 1)

    def test_a_lost_packet(self):
        m = self.run_it(True, lose_packets=[7])
        self.assertGreater(m.sender.stats['timeouts'] + m.sender.stats['resync'], 0)

    def test_a_lost_answer(self):
        self.run_it(True, lose_answers=[7])

    def test_a_damaged_packet(self):
        self.assertEqual(self.run_it(True, damage=[7]).sender.stats['crc_wrong'], 1)

    def test_many_losses_in_one_transfer(self):
        self.run_it(True, lose_packets=[3, 4, 20, 41], lose_answers=[9, 30], damage=[12, 33])

    def late(self, **kw):
        """The most packets on the way in the last part of a transfer."""
        m, late = Meter(**kw), []

        def take(pkt):
            m.take(pkt)
            if m.expected > 40:
                late.append(len(m.inbox))
        m.sender.send = m.sender.send_ahead = take
        m.sender.run(self.data, packed=True)
        self.assertEqual(bytes(m.file), self.data)
        return max(late)

    def test_fast_again_after_a_loss(self):
        self.assertGreater(self.late(lose_packets=[7]), 1)

    def test_one_at_a_time_when_it_keeps_losing(self):
        self.assertEqual(self.late(lose_packets=range(3, 40, 3)), 1)

    def test_cancel(self):
        m = Meter()
        m.cancel_at = 10
        with self.assertRaises(transfer.TransferError):
            m.sender.run(self.data, packed=True)

    def test_the_progress_reaches_the_end(self):
        m = self.run_it(True)
        self.assertEqual(m.sender.done, m.sender.total)


class BlankPieces(unittest.TestCase):
    def test_an_empty_area_is_packed(self):
        stream = transfer.pack_stream(b'\xFF' * 4096 + b'end', blank=True)
        self.assertLess(len(stream), 200)
        raw, packed = struct.unpack_from('<HH', stream)
        self.assertEqual((raw, packed & transfer.RAW_PIECE), (2048, 0))
        self.assertTrue(transfer._meter_takes(stream[4:4 + packed]))
        self.assertEqual(zlib.decompress(stream[4:4 + packed], -15), b'\xFF' * 2048)

    def test_only_with_our_module_firmware(self):
        data = b'\xFF' * 4096 + b'end'
        own, other = Meter(), Meter(ahead=False)
        own.sender.run(data, packed=True)
        other.sender.run(data, packed=True)
        self.assertEqual((bytes(own.file), bytes(other.file)), (data, data))
        self.assertLess(own.sender.stats['sent'], 200)
        self.assertEqual(other.sender.stats['sent'], len(data) + 3 * 4)      # raw pieces, as before


if __name__ == '__main__':
    unittest.main()

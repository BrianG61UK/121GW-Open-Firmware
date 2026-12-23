"""link.py: how a packet goes to the module: one write, or pieces without response when the module offers them."""
import asyncio
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import support      # noqa: E402,F401  (the import path)
from meter121 import link      # noqa: E402

PACKET = bytes(range(240))


class Write(unittest.TestCase):
    def writes(self, mtu, properties, data, own=True, **kw):
        got = []

        class Client:
            async def write_gatt_char(self, char, piece, response):
                got.append((bytes(piece), response))
        L = link.MeterLink.__new__(link.MeterLink)
        L.stats, L.state, L._client = link.LinkStats(), 'connected', Client()
        L.stats.connected(mtu, properties, own)
        asyncio.run(L._send_one(data, **kw))
        self.assertEqual(L.stats.writes, 1)
        return got

    def test_our_module(self):
        got = self.writes(23, ('write', 'write-without-response', 'notify'), PACKET)
        self.assertEqual(b''.join(p for p, _ in got), PACKET)
        self.assertEqual([len(p) for p, _ in got], [20] * 12)
        self.assertEqual([r for _, r in got], [False] * 11 + [True])
        self.assertEqual(self.writes(23, ('write-without-response',), b'key'), [(b'key', True)])
        self.assertEqual(len(self.writes(23, ('write-without-response',), PACKET[:21])), 2)

    def test_a_packet_sent_ahead_waits_for_no_confirmation(self):
        got = self.writes(23, ('write-without-response',), PACKET, confirm=False)
        self.assertEqual((b''.join(p for p, _ in got), {r for _, r in got}), (PACKET, {False}))
        self.assertEqual(self.writes(23, ('write',), PACKET, own=False, confirm=False), [(PACKET, True)])

    def test_unknown_mtu_pieces_of_the_smallest_size(self):
        """Not every backend reports the MTU (link.py _connect): a write without response holds at most ATT_MTU - 3
        bytes, 20 at the smallest ATT_MTU 23 (Bluetooth Core 5.3 Vol 3 Part F 3.2.8, 3.4.5.3)."""
        for kw in ({}, {'confirm': False}):
            got = self.writes(None, ('write', 'write-without-response', 'notify'), PACKET, **kw)
            self.assertEqual(b''.join(p for p, _ in got), PACKET)
            self.assertEqual([len(p) for p, _ in got], [20] * 12)

    def test_waits_for_room_in_the_systems_queue(self):
        L, answers = link.MeterLink.__new__(link.MeterLink), [False, False, True]

        class Peripheral:
            def canSendWriteWithoutResponse(self):
                return answers.pop(0)

        class Client:
            class _backend:
                _peripheral = Peripheral()
        L._client = Client()
        asyncio.run(L._write_room())
        self.assertEqual(answers, [])

    def test_the_other_modules(self):
        for mtu, properties in ((23, ('write', 'indicate')), (247, ('write', 'notify')), (None, ()),
                                (23, ('write', 'write-without-response'))):
            self.assertEqual(self.writes(mtu, properties, PACKET, own=False), [(PACKET, True)])


if __name__ == '__main__':
    unittest.main()

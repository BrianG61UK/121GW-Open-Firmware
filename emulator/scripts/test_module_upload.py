#!/usr/bin/env python3
"""Upload of a Bluetooth module image over the page Ld (firmware/src/ble/bft.s, START kind 2, build switch
BLE_BAUD_PROBE = 1): the file becomes 0:BLEF.BIN, EEVBlog.bin on the card stays as it is.

Usage: python3 -I test_module_upload.py IMAGE [--default]
  IMAGE      meter firmware built with BLE_BAUD_PROBE = 1; with --default one built without it (kind 2 is refused)
The module image sent here is a generated pattern of 131072 bytes: the upload does not look at its content (the
writer ble/blewrite.s does, test_module_write.py).
RUN LIMIT: 1 run per build.
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import test_bt_upload as U  # noqa: E402

T, btft = U.T, U.btft
SIZE = 0x20000
KIND, PACKED = 2, 0x80
OLD_MODULE = b'old module image' * 64


def pattern(seed):
    """131072 bytes: half of them hard to pack, half of them blank flash (0xFF), as a module image has both."""
    out, x = bytearray(), seed
    for _ in range(SIZE // 2):
        x = (x * 1103515245 + 12345) & 0x7FFFFFFF
        out.append(x >> 16 & 0xFF)
    return bytes(out) + b'\xFF' * (SIZE // 2)


def send(link, data, kind, stream=None, crc_xor=0):
    """START, DATA, END; returns the answer that ended it (END's, or the first one that is not status 0)."""
    start = bytearray(btft.start_packet(data, kind))
    if crc_xor:
        payload = bytearray(start[6:-2])             # B5 5B type seq(2) len(1), payload, crc16(2)
        payload[4] ^= crc_xor
        start = btft.packet(btft.T_START, 0, bytes(payload))
    a = link.send(bytes(start))
    if a is None or a[1] != 0:
        return a
    pkts = btft.data_packets(data if stream is None else stream)
    for p in pkts:
        a = link.send(p, timeout=20.0)
        if a is None or a[1] != 0:
            return a
    return link.send(btft.packet(btft.T_END, len(pkts)), timeout=120.0)


def flash(e):
    """The meter's whole program flash as the emulator holds it."""
    return bytes(e.m.uc.mem_read(0x08000000, 0x60000))


def status(a):
    return None if a is None else a[1]


def run_probe(image):
    card = U.new_card()
    with U.Volume(card, writable=True) as v:
        v.add_file('BLEF.BIN', OLD_MODULE, U.fat_date(2026, 11, 1), U.fat_time(12, 0, 0))
    e, link = U.open_page(image, card)
    one, two = pattern(1), pattern(2)
    before = flash(e)

    print('M1 refusals: the card keeps its files')
    for n in (SIZE - 1, SIZE + 1):
        a = link.send(btft.start_packet(bytes(n), KIND))
        T.check('kind 2 with %d bytes: status 4' % n, status(a) == 4, repr(a))
    a = link.send(btft.start_packet(one, 3))
    T.check('kind 3: status 4', status(a) == 4, repr(a))
    a = send(link, one, KIND, crc_xor=1)
    T.check('kind 2 with a wrong file CRC: END status 0x12', status(a) == 0x12, repr(a))
    files = U.card_files(card)
    T.check('the old BLEF.BIN is unchanged', files.get('/BLEF.BIN') == OLD_MODULE)

    link.send(btft.start_packet(one, KIND))
    link.send(btft.data_packets(one)[0])
    a = link.send(btft.packet(4, 0))
    T.check('ABORT in a kind 2 upload: status 0', status(a) == 0, repr(a))

    print('M2 plain')
    a = send(link, one, KIND)
    e.advance(0.3)
    T.check('END: status 0, "Ld oK"', status(a) == 0 and T.sub_text(e) == 'LD oK', '%r sub %r' % (a, T.sub_text(e)))
    files = U.card_files(card)
    T.check('BLEF.BIN equals the file sent', files.get('/BLEF.BIN') == one)
    T.check('EEVBlog.bin is unchanged', files.get('/EEVBLOG.BIN') == U.OLD)
    T.check('BTLOAD.TMP deleted', '/BTLOAD.TMP' not in files, 'files %r' % sorted(files))

    print('M3 packed')
    a = send(link, two, KIND | PACKED, stream=btft.pack_stream(two))
    T.check('END: status 0', status(a) == 0, repr(a))
    files = U.card_files(card)
    T.check('BLEF.BIN equals the file sent', files.get('/BLEF.BIN') == two)
    T.check('EEVBlog.bin is unchanged', files.get('/EEVBLOG.BIN') == U.OLD)

    print('M4 kind 0 as before')
    a = send(link, one, None)
    T.check('a module image as firmware: END status 0x13', status(a) == 0x13, repr(a))
    files = U.card_files(card)
    T.check('EEVBlog.bin is unchanged', files.get('/EEVBLOG.BIN') == U.OLD)
    fw = open(image, 'rb').read()
    a = send(link, fw, PACKED, stream=btft.pack_stream(fw))
    T.check('a firmware image: END status 0', status(a) == 0, repr(a))
    files = U.card_files(card)
    T.check('EEVBlog.bin equals the firmware sent', files.get('/EEVBLOG.BIN') == fw)
    T.check('BLEF.BIN is unchanged', files.get('/BLEF.BIN') == two)
    t = T.now(e)
    e.advance(2.0)
    T.check('no restart, page Ld still shown', T.now(e) > t and T.rd(e, U.ADDR_ITEM) == 39,
            'item %d' % T.rd(e, U.ADDR_ITEM))
    T.check('the program flash is unchanged by every upload', flash(e) == before)
    s = e.snapshot()
    T.check('no unmodelled access, no safety violation', s['unmodelled'] == 0 and not s['safety'])


    del e

    print('M5 a copy that fails in every attempt (card full)')
    card = U.new_card(free_clusters=SIZE // 512 + 10)
    e, link = U.open_page(image, card)
    a = send(link, one, KIND)
    T.check('END: status 0x14', status(a) == 0x14, repr(a))
    files = U.card_files(card)
    T.check('no part of BLEF.BIN is left', '/BLEF.BIN' not in files, 'files %r' % sorted(files))
    T.check('EEVBlog.bin is unchanged', files.get('/EEVBLOG.BIN') == U.OLD)


def run_default(image):
    e, link = U.open_page(image, U.new_card())
    for kind in (KIND, KIND | PACKED):
        a = link.send(btft.start_packet(pattern(1), kind))
        T.check('default build: kind 0x%02x: status 4' % kind, status(a) == 4, repr(a))


def main(argv):
    image = [a for a in argv if not a.startswith('--')][0]
    (run_default if '--default' in argv else run_probe)(image)
    print('RESULT', ('FAIL: ' + ', '.join(T.fails)) if T.fails else 'ALL PASS', flush=True)
    return 1 if T.fails else 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))

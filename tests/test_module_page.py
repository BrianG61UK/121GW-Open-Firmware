"""module.py and module_ops.py: our BLE112 module firmware's settings, its file checks, the meter's FB answer to key
code 0xBD, and the steps of the Module page against a fake meter link."""
import contextlib
import os
import sys
import threading
import time
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import support      # noqa: E402,F401  (the import path)
from meter121 import frames, link, module, module_ops      # noqa: E402


def record(number, baud, power=15, name=b'121GW', torn=False):
    """A settings record as ble-module src/flash.c set_store writes it."""
    r = bytearray(bytes([24, 1, number & 0xFF, number >> 8, power, baud, len(name)]) + name.ljust(18, b'\0') + bytes(3))
    c = module.crc16(bytes(r)) ^ (0x0101 if torn else 0)
    return bytes(r + bytes([c & 0xFF, c >> 8, 0, 0]) + module.MARK)


def image(records=(), p63=b'\xFF'):
    f = bytearray(b'\x00' * module.P62) + bytearray(b'\xFF' * (module.FLASH - module.P62))
    for slot, rec in records:
        f[module.P62 + slot * module.REC:module.P62 + (slot + 1) * module.REC] = rec
    f[module.P63:] = (p63 * (module.FLASH - module.P63))[:module.FLASH - module.P63]
    return bytes(f)


class Settings(unittest.TestCase):
    def test_crc_check_value(self):
        """CRC-16/CCITT-FALSE check value of "123456789" is 0x29B1 (the catalogue's check value of that CRC)."""
        self.assertEqual(module.crc16(b'123456789'), 0x29B1)

    def test_encode_decode(self):
        self.assertEqual(module.encode_settings(15, 115200, '121GW'), bytes([15, 1]) + b'121GW')
        self.assertEqual(module.encode_settings('auto', 19200, 'A'), bytes([0xFF, 0]) + b'A')
        self.assertEqual(module.decode_settings(bytes([0xFF, 1]) + b'Bench'), {'power': 'auto', 'speed': 115200,
                                                                               'name': 'Bench'})

    def test_refused_values(self):
        for args in ((16, 19200, 'x'), (True, 19200, 'x'), (3, 57600, 'x'), (3, 19200, ''), (3, 19200, 'x' * 19),
                     (3, 19200, 'caf\u00e9'), (3, 19200, 'a\nb')):
            with self.assertRaises(module.ModuleError, msg=repr(args)):
                module.encode_settings(*args)
        with self.assertRaises(ValueError):                      # the page server reports ValueError
            module.encode_settings(16, 19200, 'x')
        for raw in (b'', bytes([3, 2]) + b'x', bytes([16, 0]) + b'x', bytes([3, 0])):
            with self.assertRaises(module.ModuleError):
                module.decode_settings(raw)

    def test_state(self):
        raw = bytes([2, 1, 0x13, 15, 103 - 60, 0, 1, 12]) + bytes([5, 0]) + bytes(22) + b'M-1.00'
        s = module.parse_state(raw)
        self.assertEqual((s['speed'], s['rssi'], s['end_text'], s['version']), (115200, -60, 'ended by the phone or '
                                                                                'computer', 'M-1.00'))
        self.assertEqual(s['counters'][0], {'name': 'waits that ran out', 'count': 5})
        self.assertIsNone(module.parse_state(bytes([2, 0, 0, 15, 0x80, 0, 0, 0]) + b'M-1.00')['rssi'])
        with self.assertRaises(module.ModuleError):
            module.parse_state(bytes([1, 0, 0, 0, 0, 0, 0, 0]))


class Files(unittest.TestCase):
    def test_records(self):
        self.assertEqual(module.record_good(record(1, 0)), 1)
        self.assertEqual(module.record_good(record(1, 1)), 2)
        self.assertEqual(module.record_good(record(1, 1, torn=True)), 0)
        self.assertEqual(module.record_good(record(1, 1, power=16)), 0)

    def test_our_image(self):
        self.assertTrue(module.is_our_image(image([(0, record(1, 1))])))
        self.assertTrue(module.is_our_image(image([(0, record(1, 0, torn=True)), (1, record(2, 1))])))
        self.assertFalse(module.is_our_image(image([(0, record(1, 0, torn=True))])))
        self.assertFalse(module.is_our_image(image()))

    def test_install_check(self):
        backup = image(p63=b'\x5A')                              # the module's page 63: address and lock bits
        ours = image([(0, record(1, 1))])                        # tools/mkimage.py leaves page 63 0xFF
        kind, send = module.install_check(ours, backup)
        self.assertEqual(kind, 'image')
        self.assertEqual(send[:module.P63], ours[:module.P63])
        self.assertEqual(send[module.P63:], backup[module.P63:])
        self.assertEqual(module.install_check(backup, backup), ('restore', backup))
        other = image(p63=b'\x33')
        with self.assertRaises(module.ModuleError):              # a backup of another module
            module.install_check(other, backup)
        with self.assertRaises(module.ModuleError):
            module.install_check(ours[:-1], backup)
        with self.assertRaises(module.ModuleError):
            module.install_check(ours, backup[:100])

    def test_ran(self):
        self.assertTrue(module.ran(0x0305, 0x0401))
        self.assertTrue(module.ran(0xFF05, 0x0001))
        self.assertFalse(module.ran(0x0305, 0x0301))
        self.assertFalse(module.ran(0x0305, 0x0501))


class FollowFrame(unittest.TestCase):
    def test_fb(self):
        r = frames.Reassembler()
        out = r.feed(b'\x01' + bytes([0xFB, 0x01, 0xFA]) + b'\x02')
        self.assertEqual([k for k, _ in out], [frames.FOLLOW])

    def test_fb_cut(self):
        r = frames.Reassembler()
        self.assertEqual(r.feed(bytes([0xFB])), [])
        self.assertEqual([k for k, _ in r.feed(bytes([0x01, 0xFA]))], [frames.FOLLOW])

    def test_fb_wrong(self):
        r = frames.Reassembler()
        self.assertEqual([k for k, _ in r.feed(bytes([0xFB, 0x02, 0xF9, 0xFB, 0x01, 0xFB]))], [])


class FakeLink:
    def __init__(self, app):
        self.app = app
        self.state = 'connected'
        self.device = ('AA:BB', '121GW')
        self.address = 'AA:BB'
        self.stats = link.LinkStats()
        self.stats.own_module = True
        self.chars = {link.OWN_STATE: bytes([2, 0, 0x13, 15, 0x80, 0, 0, 0]) + b'M-1.00',
                      module.OWN_SETTINGS: bytes([15, 0]) + b'121GW'}
        self.sent, self.written, self.calls = [], [], []

    def read_own(self, uuid):
        return self.chars[uuid]

    def write_own(self, uuid, data):
        self.written.append((uuid, bytes(data)))
        self.chars[uuid] = bytes(data)

    def send(self, data, **kw):
        self.sent.append(bytes(data))
        if bytes(data) == frames.key_frame(module.FOLLOW_CODE) and self.app.follows:
            self.app._follow_evt.set()
        for code in (module.BDUMP_CODE, module.BFULL_CODE):
            if bytes(data) == frames.key_frame(code) and self.app.runs:
                self.app.run_step(code)

    def disconnect(self):
        self.calls.append('disconnect')
        self.state = 'idle'

    def connect(self, address):
        self.calls.append('connect')
        st = self.chars[module.OWN_SETTINGS]
        self.chars[link.OWN_STATE] = bytes([2, 0, 0x13, 15, 0x80, 0, st[1], 0]) + b'M-1.00'
        self.state = 'connected'


class FakeApp:
    def __init__(self, version='F-1.51', follows=True, runs=True, bw_result=32):
        self.version, self.fw_kind, self.desk, self.follows = version, 'fast', False, follows
        self.mode, self.runs, self.bw_result = 'firmware', runs, bw_result
        self.folder = os.path.join(os.path.dirname(os.path.abspath(__file__)), "never-written")
        self.module_image = image(p63=b'\x5A')
        self.uploads = []
        self._follow_evt = threading.Event()
        self._hb_quiet = False
        self.link = FakeLink(self)
        self.events = []
        self.status = [0x0001, 0x0020]

    def run_step(self, code):
        """The meter runs 0xB3 / 0xBC: the link drops, the run counter moves on, the link comes back."""
        runs = ((self.status[0] >> 8) + 1) & 0xFF
        self.status[0] = runs << 8 | (1 if code == module.BDUMP_CODE else self.status[0] & 0xFF)
        if code == module.BFULL_CODE:
            self.status[1] = self.bw_result
        self.link.state = 'idle'

        def back():
            time.sleep(0.2)
            self.link.state = 'connected'
        threading.Thread(target=back, daemon=True).start()

    def _folder_arg(self, value, default):
        return value or default

    def small_pieces(self):
        return False

    def _packed_card(self):
        return False

    def packed_fw(self):
        return False

    def module_kind(self):
        return 'own' if self.link.stats.own_module else 'old'

    def _lock_reason(self):
        return None

    def event(self, text):
        self.events.append(text)

    @contextlib.contextmanager
    def _ops(self, what, need_desk=True, wait=0.0):
        app = self

        class Sender:
            def status_value(self, i):
                return app.status[0] if i == module.STATUS_BD else app.status[1]

            def run(self, data, kind=None, packed=False):
                app.uploads.append((kind, bytes(data)))
        yield Sender(), None


def finish(page, timeout=5.0):
    end = time.time() + timeout
    while page.st['busy'] and time.time() < end:
        time.sleep(0.01)
    return page.st


class Page(unittest.TestCase):
    def setUp(self):
        self._away = module_ops.AWAY
        module_ops.AWAY = 0.0
        self._arm = module_ops.WATCH_ARM
        module_ops.WATCH_ARM = 0.0

    def tearDown(self):
        module_ops.AWAY = self._away
        module_ops.WATCH_ARM = self._arm

    def test_read(self):
        app = FakeApp()
        page = module_ops.ModulePage(app)
        page.read()
        st = finish(page)
        self.assertIsNone(st['error'])
        self.assertEqual(st['settings'], {'power': 15, 'speed': 19200, 'name': '121GW'})
        self.assertTrue(st['follow'])
        self.assertEqual(st['status']['bd'], (0, 1))

    def test_no_bd_to_older_firmware(self):
        """0xBD is never sent to firmware before F-1.51: older firmware takes it as a remote key."""
        app = FakeApp(version='F-1.50')
        page = module_ops.ModulePage(app)
        page.read()
        st = finish(page)
        self.assertFalse(st['follow'])
        self.assertNotIn(frames.key_frame(module.FOLLOW_CODE), app.link.sent)

    def test_same_speed_is_written_directly(self):
        app = FakeApp()
        page = module_ops.ModulePage(app)
        page.settings(3, 19200, 'Bench')
        st = finish(page)
        self.assertIsNone(st['error'])
        self.assertEqual(app.link.written, [(module.OWN_SETTINGS, bytes([3, 0]) + b'Bench')])
        self.assertEqual(app.link.calls, [])

    def test_new_speed_through_the_watch(self):
        app = FakeApp()
        page = module_ops.ModulePage(app)
        page.settings(15, 115200, '121GW')
        st = finish(page, 10.0)
        self.assertIsNone(st['error'])
        self.assertIn(module_ops.HB_ON, app.link.sent)
        self.assertNotIn(b'\xFD', app.link.sent)                 # the watch stays on
        self.assertEqual(app.link.calls, ['disconnect', 'connect'])
        self.assertEqual(st['state']['speed'], 115200)
        self.assertFalse(app._hb_quiet)

    def test_new_speed_refused_without_follow(self):
        app = FakeApp(follows=False)
        page = module_ops.ModulePage(app)
        page.settings(15, 115200, '121GW')
        st = finish(page)
        self.assertIn('does not follow', st['error'])
        self.assertEqual(app.link.written, [])

    def _card(self, app):
        test = self

        class FakeCard:
            def __init__(self, client, **kw):
                pass

            def download(self, name, dest, size, progress):
                test.assertEqual(name, module.BACKUP_NAME)
                os.makedirs(dest, exist_ok=True)
                path = os.path.join(dest, name)
                with open(path, 'wb') as f:
                    f.write(app.module_image)
                return path
        return FakeCard

    def _with_card(self, app):
        import tempfile
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        app.folder = tmp.name
        orig = module_ops.card.Card
        module_ops.card.Card = self._card(app)
        self.addCleanup(setattr, module_ops.card, 'Card', orig)

    def test_install_needs_file(self):
        page = module_ops.ModulePage(FakeApp())
        page.install()
        self.assertIn('choose', finish(page)['error'])

    def test_backup_no_echo_counter(self):
        """0xB3 sent once without waiting for an echo; the run counter decides (design C5')."""
        app = FakeApp()
        self._with_card(app)
        page = module_ops.ModulePage(app)
        page.backup()
        st = finish(page)
        self.assertIsNone(st['error'])
        self.assertEqual(app.link.sent.count(frames.key_frame(module.BDUMP_CODE)), 1)
        self.assertTrue(os.path.basename(st['backup']).startswith('BLE112-'))

    def test_backup_not_run(self):
        app = FakeApp(runs=False)
        self._with_card(app)
        page = module_ops.ModulePage(app)
        module_ops.RUN_WAIT, old = 0.5, module_ops.RUN_WAIT
        self.addCleanup(setattr, module_ops, 'RUN_WAIT', old)
        page.backup()
        self.assertIn(module.NOT_RUN, finish(page, 30.0)['error'])

    def test_backup_needs_follow(self):
        app = FakeApp(follows=False)
        page = module_ops.ModulePage(app)
        page.backup()
        self.assertIn('does not read or write', finish(page)['error'])
        self.assertNotIn(frames.key_frame(module.BDUMP_CODE), app.link.sent)

    def test_install_image(self):
        app = FakeApp()
        self._with_card(app)
        page = module_ops.ModulePage(app)
        ours = image([(0, record(1, 1))])
        page.stage('ours.bin', ours)
        page.install()
        st = finish(page, 10.0)
        self.assertIsNone(st['error'])
        kind, sent = app.uploads[0]
        self.assertEqual(kind, module.KIND_MODULE)
        self.assertEqual(sent[module.P63:], app.module_image[module.P63:])     # page 63 from the fresh backup
        self.assertEqual(app.link.sent.count(frames.key_frame(module.BFULL_CODE)), 1)

    def test_install_stopped_after_erase(self):
        app = FakeApp(bw_result=21)
        self._with_card(app)
        page = module_ops.ModulePage(app)
        page.stage('ours.bin', image([(0, record(1, 1))]))
        page.install()
        err = finish(page, 10.0)['error']
        self.assertIn('batteries out', err)

    def test_read_without_follow_skips_status(self):
        """STATUS 125 exists only in the probe build: not asked when the meter does not answer 0xBD."""
        app = FakeApp(follows=False)
        page = module_ops.ModulePage(app)
        page.read()
        st = finish(page)
        self.assertIsNone(st['error'])
        self.assertIsNone(st['status'])

    def test_stage(self):
        page = module_ops.ModulePage(FakeApp())
        self.assertTrue(page.stage('m.bin', image([(0, record(1, 1))]))['staged']['ours'])
        with self.assertRaises(ValueError):
            page.stage('m.bin', b'\xFF' * 100)

    def test_other_meter_clears_backup(self):
        page = module_ops.ModulePage(FakeApp())
        page.connection_new('AA:BB')
        page._backup = ('x', b'')
        page.connection_new('AA:BB')                             # the same meter back after a read-out
        self.assertIsNotNone(page._backup)
        page.connection_new('CC:DD')
        self.assertIsNone(page._backup)


if __name__ == '__main__':
    unittest.main()

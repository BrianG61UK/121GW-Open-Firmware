"""The Module page: the BLE112 module with our firmware (module.py).  Reads its state and settings, changes them
(a new speed through the meter's link watch, design.md "BM-1e revised" R3), and backs up, installs and restores its
firmware through the meter (R6: key codes 0xB3 and 0xBC, the meter's debug wires to the module needed).

Every step runs in its own thread; the page follows Companion.state()['module_page'].
"""
import os
import threading
import time

from . import card, frames, link, module, releases, transfer

FOLLOW_TRIES = 2                        # key 0xBD sent this often, FOLLOW_WAIT each, before the meter counts as silent
FOLLOW_WAIT = 1.5
WATCH_ARM = 1.0                         # s after 0xFE before the settings write (R3: the meter's watch is on by then)
AWAY = 25.0                             # s without a connection: the meter's watch switches the module off after 15 s
                                        # without a byte and on again 5 s later (firmware ble/heartbeat.s HB_LIMIT, HB_OFF)
BACK_WAIT = 60.0                        # s for the link to come back after AWAY, a read-out or a write
RUN_WAIT = 600.0                        # s for a read-out or a whole-image write before the page gives up waiting
VERSION_WAIT = 20.0                     # s for the meter's version answer on a new connection
HB_ON = b'\xFE'
SPEED_LOST = 'switch Bluetooth off and on at the meter (long PEAK twice): the meter then reads the module\'s speed again'


class ModulePage:
    def __init__(self, app):
        self.app = app
        self.st = {'busy': False, 'op': '', 'message': '', 'error': None, 'follow': None, 'state': None,
                   'settings': None, 'status': None, 'backup': None, 'staged': None, 'job': 0, 'done_job': 0}
        self._gate = threading.Lock()
        self._backup = None                  # (path, bytes) of the read-out of this meter's module
        self._address = None
        self._staged = None                  # (name, bytes) of the file chosen on the page

    def snapshot(self):
        return dict(self.st)

    def connection_new(self, address):
        """A new connection: to another meter, what was read and the backup belong to the module of the old one.  The
        same meter comes back after each read-out, write and speed change: those keep it."""
        if address == self._address:
            return
        self._address = address
        self._backup = None
        self.st.update(follow=None, state=None, settings=None, status=None, backup=None, error=None, message='')

    # ------------------------------------------------------------------ helpers
    def _start(self, op, job):
        with self._gate:
            if self.st['busy']:
                raise RuntimeError('the module page is busy: %s' % self.st['op'])
            reason = self.app._lock_reason()
            if reason:
                raise RuntimeError(reason)
            if self.app.link.state != 'connected':
                raise RuntimeError('not connected to a meter')
            self.st['job'] += 1
            job_no = self.st['job']
            self.st.update(busy=True, op=op, error=None, message='')

        def run():
            try:
                job()
            except (RuntimeError, ValueError, OSError, module.ModuleError, transfer.TransferError,
                    card.CardError) as e:
                self.st['error'] = str(e)
            except Exception as e:                       # noqa: BLE001 - a bug must reach the page, not die in the thread
                self.st['error'] = 'internal error: %r' % (e,)
            finally:
                self.app.event('module %s: %s' % (op, ('failed: ' + self.st['error']) if self.st['error'] else 'done'))
                self.st.update(busy=False, op='', done_job=job_no)
        threading.Thread(target=run, name='module', daemon=True).start()
        return {'ok': True, 'job': job_no}

    def _own(self):
        if self.app.module_kind() != 'own':
            raise RuntimeError('the module of this meter does not run our module firmware')

    def _follows(self):
        """True when the meter answers key code 0xBD with FB 01 FA: it follows the module's settings and writes module
        firmware (F-1.51 built with BLE_BAUD_PROBE = 1).  0xBD is sent only to F-1.51 and newer: older firmware takes
        it as a remote key."""
        v = releases.version_of_meter(self.app.version)
        if v is None or v < module.FOLLOW_MIN or self.app.fw_kind != 'fast':
            return False
        self._leave_ld()                                 # page Ld takes every byte: no key reaches the meter there
        with self.app._ops('module 0xBD', need_desk=False, wait=2.5):
            for _ in range(FOLLOW_TRIES):
                self.app._follow_evt.clear()
                self.app.link.send(frames.key_frame(module.FOLLOW_CODE))
                if self.app._follow_evt.wait(FOLLOW_WAIT):
                    return True
        return False

    def _status(self):
        """(STATUS 120, STATUS 125) of page Ld (the page is shown for the read and the one before shown again).
        STATUS 125 exists only in the build with BLE_BAUD_PROBE = 1 (firmware ble/bft.s: the table ends at 124
        without it): call this only for a meter that answered 0xBD."""
        with self.app._ops('module status', wait=2.5) as (sender, _):
            return sender.status_value(module.STATUS_BD), sender.status_value(module.STATUS_BW)

    def _leave_ld(self):
        if self.app.desk:
            self.app.leave_ld()
            end = time.time() + 5.0
            while self.app.desk and time.time() < end:
                time.sleep(0.1)
            if self.app.desk:
                raise RuntimeError('the meter did not leave page Ld')

    def _wait_back(self, gone_first=True, timeout=BACK_WAIT):
        """The link drops (the meter powers the module off), then comes back; RuntimeError after `timeout` seconds."""
        L = self.app.link
        end = time.time() + 15.0
        while gone_first and L.state == 'connected' and time.time() < end:
            time.sleep(0.1)
        end = time.time() + timeout
        while L.state != 'connected' and time.time() < end:
            time.sleep(0.2)
        if L.state != 'connected':
            raise RuntimeError('the meter did not come back on Bluetooth within %d s' % timeout)
        end = time.time() + VERSION_WAIT                 # the version answer of the new connection: the meter talks over
        while self.app.mode != 'firmware' and time.time() < end:    # the link at the module's speed, and page Ld
            time.sleep(0.2)                              # operations know the firmware again (app._ask_version)
        if self.app.mode != 'firmware':
            raise RuntimeError('the module is back, but the meter does not answer over it within %d s' % VERSION_WAIT)

    def _key_run(self, code, what, lost=''):
        """Send a key code whose step stops the link (0xB3, 0xBC); returns STATUS 120 and 125 read after it, and
        RuntimeError(module.NOT_RUN) when the run counter did not move on by one.  `lost` is added to the error when
        the link does not come back."""
        before, _ = self._status()
        self._leave_ld()
        self.st['message'] = what
        with self.app._ops('module key', need_desk=False, wait=2.5):
            # sent once and no echo awaited (design "BM-1e revised 2" C5'): the meter cuts the module's power right
            # after its own UART has sent the echo, so the echo can be lost on the air; a second send could run the
            # step twice.  The run counter read after the reconnect tells whether the meter ran it.
            try:
                self.app.link.send(frames.key_frame(code))
            except (OSError, TimeoutError) as e:     # the meter can cut the module before the write is confirmed:
                self.app.event('module key 0x%02X: %s (the run counter decides)' % (code, e))   # go on and look
        try:
            self._wait_back(timeout=RUN_WAIT)
        except RuntimeError as e:
            raise RuntimeError('%s%s' % (e, ('.  ' + lost) if lost else '')) from e
        bd, bw = self._status()
        if not module.ran(before, bd):
            raise RuntimeError(module.NOT_RUN)
        return bd, bw

    # ------------------------------------------------------------------ steps of the page
    def read(self):
        def job():
            self._own()
            L = self.app.link
            self.st['state'] = module.parse_state(L.read_own(link.OWN_STATE))
            self.st['settings'] = module.decode_settings(L.read_own(module.OWN_SETTINGS))
            self.st['follow'] = self._follows()
            if not self.st['follow']:
                self.st['status'] = None
                return
            bd, bw = self._status()
            self.st['status'] = {'bd': module.status_parts(bd), 'bw': module.status_parts(bw),
                                 'bd_text': module.BD_TEXT.get(bd & 0xFF, 'code %d' % (bd & 0xFF)),
                                 'bw_text': module.BW_TEXT.get(bw & 0xFF, 'code %d' % (bw & 0xFF))}
        return self._start('read', job)

    def settings(self, power, speed, name):
        data = module.encode_settings(power, speed, name)

        def job():
            self._own()
            L = self.app.link
            old = module.decode_settings(L.read_own(module.OWN_SETTINGS))
            if speed == old['speed']:
                _write_settings(L, data)                     # stored by the module when the link ends
                self.st['settings'] = module.decode_settings(L.read_own(module.OWN_SETTINGS))
                self.st['message'] = 'saved; the module stores it when the connection ends'
                return
            if not self._follows():
                raise RuntimeError('this meter does not follow a new module speed (it needs firmware F-1.51 built '
                                   'with BLE_BAUD_PROBE = 1); the speed was not changed')
            self._leave_ld()
            self.st['message'] = 'changing the speed: the meter switches the module off and on (%d s)' % AWAY
            self.app._hb_quiet = True                    # no heartbeat while away; 0xFE once by hand
            try:
                L.send(HB_ON)
                time.sleep(WATCH_ARM)
                _write_settings(L, data)
                L.disconnect()                           # no 0xFD: the meter's watch stays on and cycles the module
                time.sleep(AWAY)
            finally:
                self.app._hb_quiet = False
            L.connect(L.device[0] if L.device else L.address)
            try:
                self._wait_back(gone_first=False)        # the version answer: meter frames arrive at the new speed
            except RuntimeError as e:
                raise RuntimeError('%s; %s' % (e, SPEED_LOST)) from e
            st = module.parse_state(L.read_own(link.OWN_STATE))
            self.st['state'] = st
            if st['speed'] != speed:
                raise RuntimeError('the module came back at %s instead of %d; %s' % (st['speed'], speed, SPEED_LOST))
            self.st['message'] = 'the module and the meter run at %d' % speed
        return self._start('settings', job)

    def _do_backup(self, dest):
        """0xB3: the module read out to the card as BLE112.BIN, copied to `dest` with the time in its name; the backup
        kept for the install check."""
        bd, _ = self._key_run(module.BDUMP_CODE, 'reading the module out to the card as %s' % module.BACKUP_NAME)
        if bd & 0xFF != module.BD_DONE:
            raise RuntimeError('read-out: %s' % module.BD_TEXT.get(bd & 0xFF, 'code %d' % (bd & 0xFF)))
        self.st['message'] = 'copying %s from the card' % module.BACKUP_NAME
        with self.app._ops('module backup', wait=2.5) as (_, client):
            c = card.Card(client, careful=self.app.small_pieces(), packed=self.app._packed_card())
            path = c.download(module.BACKUP_NAME, dest, module.FLASH, None)
        with open(path, 'rb') as f:
            data = f.read()
        if len(data) != module.FLASH:
            raise RuntimeError('%s has %d bytes, not %d' % (path, len(data), module.FLASH))
        stamped = os.path.join(dest, 'BLE112-%s.BIN' % time.strftime('%Y%m%d-%H%M%S'))
        os.replace(path, stamped)
        self._backup = (stamped, data)
        self.st['backup'] = stamped
        return stamped

    def _need_follow(self):
        if not self._follows():
            raise RuntimeError('this meter does not read or write the module (it needs firmware F-1.51 built with '
                               'BLE_BAUD_PROBE = 1 and the debug wires to the module)')

    def backup(self, folder=None):
        dest = self.app._folder_arg(folder, os.path.join(self.app.folder, 'module'))

        def job():
            self._own()
            self._need_follow()
            self.st['message'] = 'backup saved: %s' % self._do_backup(dest)
        return self._start('backup', job)

    def stage(self, name, data):
        """Keep a module firmware file the user chose (the page uploads it); checked against the backup at install."""
        name = ''.join(ch for ch in os.path.basename(str(name).replace('\\', '/')) if ch.isprintable())[:64] or 'file'
        if len(data) != module.FLASH:
            raise ValueError('%s has %d bytes; a module firmware file has %d' % (name, len(data), module.FLASH))
        self._staged = (name, bytes(data))
        self.st['staged'] = {'name': name, 'ours': module.is_our_image(data)}
        return {'ok': True, 'staged': self.st['staged']}

    def install(self):
        """Write the chosen module firmware file (our image, or a backup of this module) through the meter."""
        def job():
            self._own()
            if self._staged is None:
                raise RuntimeError('choose the module firmware file first')
            self._need_follow()
            # a fresh backup first (R6): BLE112.BIN on the card is then this module's read-out, which the meter
            # compares page 63 with (blewrite.s bwf_p63_same), and the computer keeps a copy of what is overwritten
            self._do_backup(os.path.join(self.app.folder, 'module'))
            name, data = self._staged
            kind, send = module.install_check(data, self._backup[1])
            self.st['message'] = 'sending %s to the card as %s' % (name, module.IMAGE_NAME)
            with self.app._ops('module file', wait=2.5) as (sender, _):
                sender.run(send, kind=module.KIND_MODULE, packed=self.app.packed_fw())
            _, bw = self._key_run(module.BFULL_CODE, 'the meter writes the module (its Bluetooth is off meanwhile)',
                                  'If the write stopped after the module was erased: ' + module.RECOVERY)
            r = bw & 0xFF
            if r in module.BW_DONE:
                self.st['message'] = '%s: %s' % ('installed' if kind == 'image' else 'restored', module.BW_TEXT[r])
                return
            text = module.BW_TEXT.get(r, 'code %d' % r)
            if r in module.STOPPED_AFTER_ERASE:
                raise RuntimeError('%s.  %s' % (text, module.RECOVERY))
            raise RuntimeError(text)
        return self._start('install', job)


def _write_settings(L, data):
    """Write the settings characteristic; a refusal names the module's two ATT error codes (ble-module src/att.c)."""
    try:
        L.write_own(module.OWN_SETTINGS, data)
    except OSError as e:
        raise RuntimeError('the module refused the settings (%s); its codes: %s' % (
            e, ', '.join('0x%02X %s' % kv for kv in sorted(module.ATT_ERRORS.items())))) from e

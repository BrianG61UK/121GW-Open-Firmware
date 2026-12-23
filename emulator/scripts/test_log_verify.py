"""Induced emulator test of the log flush unit V1i-1 (firmware log/files.s log_read_prefix, log_write_prefix,
log_verify_file, log_rewrite_flush, log_verify_rounds; ORIGINAL_FIRMWARE_ISSUES.md OF-79), production image.

    python -I emulator/scripts/test_log_verify.py [--cases 1,2,...] [image]      default every case, firmware/build/EEVBlog.bin

A 64 MiB FAT32 card image (one 512-byte sector per cluster); DCV 1 V, interval 1 s, logging started with MEM long: the
first session creates the file and writes the header, the ring is full about 60 s later and the next session writes rows
1..60 into the existing file, whose last sector already holds the header (p = header length AND 0x1FF > 0).
The card model's script-only faults (emu/sdcard.py SDCard.read_faults / write_faults: LBA -> (ordinals, byte offset))
invert one byte of a block on chosen reads of that LBA (the card sends it wrong with a good CRC) or on chosen writes (the
card stores it wrong); lba_reads / lba_writes count every read and write per LBA, so the ordinals are taken from the
counts at the moment the fault is armed, never fixed in advance.  The LBA n of a file offset comes from the FAT and the
directory of a copy of the card image (cluster chain of the file, cluster LBA + offset / 512); for a file that does not
exist yet (cases 5, 6) n comes from a clean run on a copy of the same card image.
Code hooks on the routine entries record each call with the log state (log_buf_len, log_file_size, log_flush_start,
log_row_no, log_pending, log_blocks, log_header_due, log_prefix_len, log_good_size; log_buf at each log_verify_file
entry), and hooks on the return points record the result of every log_session_once and log_verify_rounds.
Cases (each boots its own emulator; cases 5 and 6 one more for the clean run):
  1 existing file, p > 0, clean: one session, result 0, one read back, no rewrite, the flush starts at the sector
    boundary, the file holds log_buf from log_flush_start, log_buf_len of the rows flush printed
  2 write fault on a row byte (offset p + 5 of the prefix sector, first write after arming): round 1 repairs, result 0,
    file = log_buf, log_row_no = R0 + n, log_pending 0
  3 read fault on read 1 of log_read_prefix: result 5 without an open, file unchanged and the rows pending at the next
    session, which writes them (result 0, file = log_buf)
  4 write fault on every write of n: 2 rounds fail, rollback, result 8; at the next session (fault removed) log_pending,
    log_row_no, log_blocks and log_file_size are those before the write; it writes the same rows 1..60, log_blocks + 1
  5 new file, n from a clean run: write fault on a header byte: round 1 repairs, result 0, header no longer due
  6 first flush of a forced new file (20 failed sessions with 'write_crc', log_force_new_file) failing every
    round (write fault on every write of the new file's first sector): result 8, log_row_no and log_blocks unchanged,
    log_file_size 0; the next session (fault removed) writes the header at offset 0
  7 closing session with a write fault in the MIN / MAX rows (armed at log_write_minmax_rows): one rewrite round, the
    MAX and MIN rows in the file once each, log_file_size = the file's directory size
  8 bound (design V1i-1b): mode 22 (DCuVA, three readings), log_row_no set to 4000000000 (10-digit row numbers), 60 rows;
    the end-of-log check then stops logging in the same session, and 'write_crc' armed at log_stop (after the rows read
    back equal) makes all 20 closing tries fail; the largest log_buf_len at every log_verify_file entry and after every
    append (log_write_bytes entry: log_buf_len + count, which includes the exit of log_write_minmax_rows) is <= 9071
V1i-1e (design.md "V1i-1e revised": the prefix copy log_prefix_good / log_prefix_sec / log_prefix_cnt and the rollback
flag log_prefix_dirty):
  4 also: at the next session log_prefix_dirty is 1 (the rollback was on the copy's (s, p)); that session takes the
    normal write path (one read back, no rewrite, result 0) and leaves log_prefix_dirty 0
  9 write fault at an offset off < p of the prefix sector on every write of session 1, cleared at session 2: results
    [8, 0]; after session 1 the card holds byte s + off wrong; session 2 starts with log_prefix_dirty 1 and the copy =
    the file bytes [s, s + p) before session 1, and its log_read_prefix makes no card read of n; the file bytes
    [s, s + p) afterwards equal those before session 1, rows 1..N without a gap, log_prefix_dirty 0
  9b as 9 with the fault through sessions 1 and 2: results [8, 8, 0], the copy unchanged at sessions 2 and 3
  9c closing (MEM long, log_stop): write fault at off < p on every write of closing try 1 (armed at its
    log_write_minmax_rows), cleared at the next log_read_prefix (try 2): log_verify_rounds [.., 8, 0], try 2 makes no
    card read of n, the MIN / MAX write reads back equal, [s, s + p) equal to the bytes before try 1, one MAX and one
    MIN row, log_prefix_dirty 0
  10 logging stopped, log_pending = 7 and a valid copy written (log_prefix_dirty 1, (s, p) from log_file_size, the file's
    bytes [s, s + p), log_prefix_vsn = the card's serial), MEM long (log_start): the first session runs one
    log_repair_prefix with result 0, the file is unchanged (size and bytes), and at log_select_file log_pending,
    log_prefix_dirty and log_prefix_cnt are 0; a new file with the header
  11 rows flushes until p = log_file_size AND 0x1FF > 255 (at most 8), then case 9 with off = p - 1
  12 read fault on read 2 of log_read_prefix (armed at its second fat_f_open): session 1 result 5 without an open, the
    session after it 0 with the rows in the file
  13 read fault on the first read of n inside log_verify_file: 1 rewrite round, 2 read backs, result 0
V1i-1f (design.md "V1i-1f revised": log_repair_prefix writes the copy back into the old file in the new-file branch of
log_session_once and at the closing give-up, only on the card whose serial log_verify_rounds saved in log_prefix_vsn;
a failure shows SdE09 = log_error_code 9):
  6 also: when log_prefix_dirty is set at the header session of the forced file, one log_repair_prefix with result 0
  8 also: log_save_flush_state 22 (1 + 20 + the repair at the give-up), the repair 9 ('write_crc' still armed),
    log_error_code 9, ui_refresh_request 1, log_prefix_dirty 1 after the session
  14 write fault at p // 2 < p of the prefix sector on every write through phase 1 (20 sessions 8), cleared at
    log_force_new_file: at the force log_prefix_dirty 1 with the copy and the card's serial; the next session runs one
    log_repair_prefix: result 0, no card read of n before its write, the old file's [s, s + p) as before the fault,
    log_prefix_dirty / log_prefix_cnt 0 at log_select_file, a new file with the header, log_error_code 0
  14b as 14 with the fault kept through the repair: result 9, log_error_code 9, ui_refresh_request 1, the new file
  15 closing: write fault at p // 2 < p on every write from closing try 1 on: 20 tries 8, one log_repair_prefix at the
    give-up (flag 1 at its entry) with the fault cleared at its entry: result 0, [s, s + p) as before try 1, flag 0
  15b as 15 with the fault kept: result 9, SdE09, flag 1 after the session; fault cleared, MEM long: the first session
    of the next run repairs (0), [s, s + p) as before try 1, a new file with the header
  16 as 10 with log_file_size + 1024 (s + p past the end of the file of that name): result 9, SdE09, no open, the file
    unchanged
  17 as 14, and at log_force_new_file the boot sector's volume serial of the image is changed: result 9, SdE09, no open
    and no write of n by the repair, the old file still holds the faulty byte, a new file with the header
V1i-1d (design.md "V1i-1d design": the first flush of a forced new file writes the header and the pending rows):
  18 forced_run with the input rising 10 mV a second while the ring phase 1 cannot write fills: right after session
    f + 1 (no later session), result 0, log_pending 0, log_row_no + 60, the new file holds START, the header and rows
    R0 + 1 .. R0 + 60 in order whose first reading never falls and takes at least 30 values; largest log_buf_len <= 10000
The helpers are those of test_backlight_timer.py.
"""
import os
import shutil
import sys
import tempfile

sys.dont_write_bytecode = True                       # keep the tree free of __pycache__
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import test_backlight_timer as T  # noqa: E402
from emu.sdcard import format_fat32  # noqa: E402
from emu.fat32 import Volume  # noqa: E402
from unicorn import UC_HOOK_CODE  # noqa: E402
from unicorn.arm_const import UC_ARM_REG_LR, UC_ARM_REG_R0, UC_ARM_REG_R1  # noqa: E402

# v2.05 RAM (firmware/src/log/files.s .equ list)
A_LOG_BUF = 0x20001240
A_BUF_LEN = 0x20007FDA          # u16
A_BLOCKS = 0x20007D34
A_ROW_NO = 0x20007D40
A_PENDING = 0x20007D44
A_NAME_PTR = 0x20007EC8
A_FLUSH_START = 0x20007EDC
A_FILE_SIZE = 0x20007EE0
A_WRITE_REQ = 0x2000801C
A_HEADER_DUE = 0x20008026
A_LOGGING = 0x20007FE1
A_MODE = 0x2000803C
A_ERR = 0x2000801B              # log_error_code (shown as SdEnn; files.s log_write_step header)
A_REFRESH = 0x20008062          # ui_refresh_request (files.s log_write_step header)
VOLID_OFF = 67                  # FAT32 boot sector BS_VolID (emu/sdcard.py format_fat32, ff16x.inc BS_VolID32)
BOUND = 9071                    # 8560 + 511 (design V1i-1 revised 3, V1i-1b)

NAMES = ('log_session_once', 'log_set_file_time', 'log_write_step', 'log_write_session', 'log_save_flush_state',
         'log_read_prefix', 'log_open_and_seek', 'log_write_prefix', 'log_write_minmax_rows', 'log_verify_rounds',
         'log_verify_file', 'log_rewrite_flush', 'log_write_bytes', 'log_force_new_file', 'log_stop', 'log_write_state',
         'log_prefix_len', 'log_good_size', 'log_prefix_good', 'log_prefix_sec', 'log_prefix_cnt', 'log_prefix_dirty',
         'fat_f_open', 'log_repair_prefix', 'log_select_file', 'log_prefix_vsn')
DATA = ('log_write_state', 'log_prefix_len', 'log_good_size', 'log_prefix_good', 'log_prefix_sec', 'log_prefix_cnt',
        'log_prefix_dirty', 'log_prefix_vsn')
SYM = {}


def ram(uc, addr, n):
    return int.from_bytes(bytes(uc.mem_read(addr, n)), 'little')


class Rec:
    """Code hooks: every entry of the WATCH routines with the log state, the results of log_session_once (return point in
    log_write_step) and log_verify_rounds (return point in log_session_once), the largest log_buf_len."""
    WATCH = ('log_session_once', 'log_save_flush_state', 'log_read_prefix', 'log_open_and_seek', 'log_write_prefix',
             'log_write_minmax_rows', 'log_verify_rounds', 'log_verify_file', 'log_rewrite_flush', 'log_force_new_file',
             'log_stop', 'log_repair_prefix', 'log_select_file')

    def __init__(self, e):
        self.e = e
        self.session = 0
        self.calls = []                                  # (session, routine, state at entry)
        self.results = {'log_session_once': [], 'log_verify_rounds': [], 'log_repair_prefix': []}     # (session, r0)
        self.repair_out = []                             # (session, r0, log_error_code, ui_refresh_request) at its return
        self.on = {n: [] for n in self.WATCH}            # case actions run at an entry: fn(uc, state)
        self.buf_max_write = 0                           # largest log_buf_len after an append
        self.buf_max_verify = 0                          # largest log_buf_len at a log_verify_file entry
        self._rets = {'log_session_once': set(), 'log_verify_rounds': set(), 'log_repair_prefix': set()}
        uc = e.m.uc
        for n in self.WATCH:
            uc.hook_add(UC_HOOK_CODE, self._entry(n), None, SYM[n], SYM[n])
        uc.hook_add(UC_HOOK_CODE, self._append, None, SYM['log_write_bytes'], SYM['log_write_bytes'])
        # log_session_once returns into log_write_step, log_verify_rounds into log_session_once; both callers are followed
        # in files.s by the routine named as the end of the range (same section, source order)
        uc.hook_add(UC_HOOK_CODE, self._ret('log_session_once'), None, SYM['log_write_step'], SYM['log_write_session'] - 1)
        uc.hook_add(UC_HOOK_CODE, self._ret('log_verify_rounds'), None, SYM['log_session_once'],
                    SYM['log_set_file_time'] - 1)
        # log_repair_prefix returns into log_session_once (new-file branch, closing give-up); the log_verify_rounds it
        # calls returns into log_repair_prefix, outside that range, so only the rounds of log_session_once are recorded
        uc.hook_add(UC_HOOK_CODE, self._ret('log_repair_prefix'), None, SYM['log_session_once'],
                    SYM['log_set_file_time'] - 1)

    @staticmethod
    def state(uc, buf=False):
        st = {'buf_len': ram(uc, A_BUF_LEN, 2), 'file_size': ram(uc, A_FILE_SIZE, 4),
              'flush_start': ram(uc, A_FLUSH_START, 4), 'row_no': ram(uc, A_ROW_NO, 4), 'pending': ram(uc, A_PENDING, 4),
              'blocks': ram(uc, A_BLOCKS, 4), 'header_due': ram(uc, A_HEADER_DUE, 1),
              'prefix_len': ram(uc, SYM['log_prefix_len'], 2), 'good_size': ram(uc, SYM['log_good_size'], 4),
              'dirty': ram(uc, SYM['log_prefix_dirty'], 1), 'cnt': ram(uc, SYM['log_prefix_cnt'], 2),
              'sec': ram(uc, SYM['log_prefix_sec'], 4), 'vsn': ram(uc, SYM['log_prefix_vsn'], 4),
              'err': ram(uc, A_ERR, 1)}
        st['good'] = bytes(uc.mem_read(SYM['log_prefix_good'], min(st['cnt'], 512)))
        if buf:
            st['buf'] = bytes(uc.mem_read(A_LOG_BUF, st['buf_len']))
        return st

    def _entry(self, name):
        def hook(uc, address, size, user):
            if name == 'log_session_once':
                self.session += 1
            if name in self._rets:
                self._rets[name].add(uc.reg_read(UC_ARM_REG_LR) & ~1)
            st = self.state(uc, name == 'log_verify_file')
            if name == 'log_verify_file':
                self.buf_max_verify = max(self.buf_max_verify, st['buf_len'])
            self.calls.append((self.session, name, st))
            for fn in list(self.on[name]):
                fn(uc, st)
        return hook

    def _ret(self, name):
        rets = self._rets[name]

        def hook(uc, address, size, user):
            if address in rets:
                r0 = uc.reg_read(UC_ARM_REG_R0) & 0xFF
                self.results[name].append((self.session, r0))
                if name == 'log_repair_prefix':
                    self.repair_out.append((self.session, r0, ram(uc, A_ERR, 1), ram(uc, A_REFRESH, 1)))
        return hook

    def _append(self, uc, address, size, user):
        n = ram(uc, A_BUF_LEN, 2) + (uc.reg_read(UC_ARM_REG_R1) & 0xFFFF)
        self.buf_max_write = max(self.buf_max_write, n)

    def entries(self, name, session):
        return [st for s, n, st in self.calls if s == session and n == name]

    def count(self, name, session):
        return len(self.entries(name, session))

    def result(self, name, session):
        return [r for s, r in self.results[name] if s == session]

    def sessions_after(self, s0):
        return [(s, r) for s, r in self.results['log_session_once'] if s > s0]


# ---------------------------------------------------------------------- card image
def new_card():
    d = tempfile.mkdtemp(prefix='logverify_')
    p = os.path.join(d, 'card.img')
    format_fat32(p, 64 * 1024 * 1024)
    return p


def copy_card(card, tag):
    q = '%s.%s' % (card, tag)
    shutil.copyfile(card, q)
    return q


def drop_card(card):
    d = os.path.dirname(card)
    for f in os.listdir(d):
        os.remove(os.path.join(d, f))
    os.rmdir(d)


def _find(v, name):
    for p, ent in v.walk():
        if p.lstrip('/').upper() == name:
            return ent
    return None


def read_file(card, name):
    """(directory size, bytes) of the file `name` in a copy of the live card image; (None, None) when it is missing."""
    q = copy_card(card, 'read')
    try:
        with Volume(q) as v:
            ent = _find(v, name)
            if ent is None:
                return None, None
            return ent['size'], (v.read_chain(ent['cluster'], ent['size']) if ent['cluster'] else b'')
    finally:
        os.remove(q)


def csv_names(card):
    q = copy_card(card, 'names')
    try:
        with Volume(q) as v:
            return sorted(p.lstrip('/').upper() for p, ent in v.walk() if p.upper().endswith('.CSV'))
    finally:
        os.remove(q)


def lba_of(card, name, offset):
    """LBA of the sector holding byte `offset` of file `name` (FAT chain of a copy of the card image); None when the file
    or that cluster does not exist."""
    q = copy_card(card, 'lba')
    try:
        with Volume(q) as v:
            ent = _find(v, name)
            if ent is None or not ent['cluster']:
                return None
            chain = v.chain(ent['cluster'])
            ci = offset // v.csize
            if ci >= len(chain):
                return None
            return v.base + v.data0 + (chain[ci] - 2) * v.spc + (offset % v.csize) // 512
    finally:
        os.remove(q)


def file_name(e):
    ptr = T.rd(e, A_NAME_PTR, 4)
    return bytes(e.m.uc.mem_read(ptr, 12)).decode('latin1').upper()


def vol_serial(e):
    """Volume serial (BS_VolID) of the live card image: the card model reads every block from this file."""
    f = e.sdcard.f
    f.seek(VOLID_OFF)
    return int.from_bytes(f.read(4), 'little')


def set_vol_serial(e, v):
    f = e.sdcard.f
    f.seek(VOLID_OFF)
    f.write(v.to_bytes(4, 'little'))
    f.flush()


def repairs(rec, session):
    """(r0, log_error_code, ui_refresh_request) of every log_repair_prefix return in `session`."""
    return [(r, err, ref) for s, r, err, ref in rec.repair_out if s == session]


# ---------------------------------------------------------------------- meter
def meter(image, card, va=False):
    T.Emulator.sdcard_path, T.Emulator.sdcard_mb = card, 64
    e = T.make(image, {0x1E: 0, 0x18: 0, 0x19: 1})          # interval 1 s (as test_sd_errors.py)
    if va:                                                  # DCuVA: mA jack, uA position, MODE (as test_bargraph.py G3)
        e.command({'jack': 'mA', 'plugged': True})
        e.command({'dial': 7})
        e.command({'input': {'kind': 'VA', 'value': 3.05, 'amps': 0.0025, 'ac': False}})
        e.advance(2.0)
        for _ in range(4):
            if T.rd(e, A_MODE) == 22:
                break
            T.press(e, 'MODE')
            e.advance(1.5)
        T.check('mode 22 (DCuVA) reached (mode %d)' % T.rd(e, A_MODE), T.rd(e, A_MODE) == 22)
    else:
        e.command({'dial': 2})
        e.command({'input': {'kind': 'V', 'value': 1.0, 'ac': False}})
    e.advance(3.0)
    return e


def idle(e):
    return T.rd(e, SYM['log_write_state']) == 0 and T.rd(e, A_WRITE_REQ) == 0


def wait(e, cond, limit, step=0.25):
    t = 0.0
    while t < limit:
        if cond():
            return True
        e.advance(step)
        t += step
    return cond()


def setup(image, card, va=False):
    """Meter with hooks, logging started, header session done."""
    e = meter(image, card, va)
    rec = Rec(e)
    T.long_press(e, 'MEM')
    e.advance(0.5)
    T.check('logging started', T.rd(e, A_LOGGING) == 1)
    T.check('header session done', wait(e, lambda: len(rec.results['log_session_once']) >= 1 and idle(e), 20.0))
    return e, rec


def wait_rows(e, rows, limit=120.0):
    return wait(e, lambda: T.rd(e, A_ROW_NO) >= rows and idle(e), limit)


def finish(e):
    s = e.snapshot()
    T.check('no unmodelled access, no safety violation', s['unmodelled'] == 0 and not s['safety'])


def check_rows(text, label):
    lines = text.split('\r\n')
    nums = [int(ln.split(',')[0]) for ln in lines if ln[:1].isdigit()]
    T.check('%s: START header, rows 1..N without a gap or a repeat, no byte 0' % label,
            lines[0].startswith('START,') and nums == list(range(1, len(nums) + 1)) and '\x00' not in text,
            'rows %d, first %r, last %r' % (len(nums), nums[:3], nums[-3:]))
    return nums


def check_file(e, card, name, v, label):
    """The file holds log_buf of the read back v (state at a log_verify_file entry) from log_flush_start, and its
    directory size is log_file_size."""
    size, data = read_file(card, name)
    fs, buf = v['flush_start'], v['buf']
    ok = data is not None and data[fs:fs + len(buf)] == buf
    T.check('%s: file bytes from log_flush_start %d = log_buf (%d bytes)' % (label, fs, len(buf)), ok)
    T.check('%s: directory size %r = log_file_size %d' % (label, size, T.rd(e, A_FILE_SIZE, 4)),
            size == T.rd(e, A_FILE_SIZE, 4))
    return data


def prefix_sector(e, card):
    """(name, size, p, s, n) of the existing file before the next write: p = size AND 0x1FF, s = size - p, n = LBA of s."""
    name = file_name(e)
    size = T.rd(e, A_FILE_SIZE, 4)
    p = size & 0x1FF
    s = size - p
    return name, size, p, s, lba_of(card, name, s)


# ---------------------------------------------------------------------- cases
def case1(image):
    print('C1 existing file, p > 0, clean')
    card = new_card()
    e, rec = setup(image, card)
    name, size0, p, s, n = prefix_sector(e, card)
    _, before = read_file(card, name)
    T.check('p > 0 (log_file_size %d, p %d)' % (size0, p), p > 0)
    s0 = rec.session
    T.check('rows flush done', wait_rows(e, 60))
    T.check('one session, result 0', rec.sessions_after(s0) == [(s0 + 1, 0)], repr(rec.sessions_after(s0)))
    T.check('one read back, no rewrite', rec.count('log_verify_file', s0 + 1) == 1 and
            rec.count('log_rewrite_flush', s0 + 1) == 0)
    vs = rec.entries('log_verify_file', s0 + 1)
    if vs:
        v = vs[0]
        T.check('flush from the sector boundary s = %d' % s, v['flush_start'] == s)
        T.check('log_buf starts with the prefix (the file bytes s .. s + p)', before is not None and
                v['buf'][:p] == before[s:s + p])
        print('  log_buf_len of the rows flush (prefix %d + 60 rows): %d' % (p, v['buf_len']))
        data = check_file(e, card, name, v, 'C1')
        if data is not None:
            check_rows(data.decode('latin1'), 'C1')
    finish(e)
    del e
    drop_card(card)


def case2(image):
    print('C2 write fault on a row byte: round 1 repairs')
    card = new_card()
    e, rec = setup(image, card)
    name, size0, p, s, n = prefix_sector(e, card)
    off = p + 5
    T.check('LBA of the prefix sector found, offset %d in it' % off, n is not None and off < 512, 'n %r' % n)
    if n is None or off >= 512:
        del e
        drop_card(card)
        return
    k = e.sdcard.lba_writes.get(n, 0) + 1
    e.sdcard.write_faults[n] = ({k}, off)
    s0 = rec.session
    T.check('rows flush done', wait_rows(e, 60))
    T.check('the fault was met once', e.sdcard.fault_hits == [('write', n, k)], repr(e.sdcard.fault_hits))
    T.check('one session, result 0', rec.sessions_after(s0) == [(s0 + 1, 0)], repr(rec.sessions_after(s0)))
    T.check('one rewrite round, two read backs', rec.count('log_rewrite_flush', s0 + 1) == 1 and
            rec.count('log_verify_file', s0 + 1) == 2)
    st = rec.entries('log_session_once', s0 + 1)[0]
    T.check('log_row_no = R0 + n (%d + %d), log_pending 0' % (st['row_no'], st['pending']),
            T.rd(e, A_ROW_NO, 4) == st['row_no'] + st['pending'] and T.rd(e, A_PENDING, 4) == 0)
    vs = rec.entries('log_verify_file', s0 + 1)
    if vs:
        data = check_file(e, card, name, vs[0], 'C2')
        if data is not None:
            check_rows(data.decode('latin1'), 'C2')
    finish(e)
    del e
    drop_card(card)


def case3(image):
    print('C3 read fault on read 1 of log_read_prefix: the write is skipped, the next session writes the rows')
    card = new_card()
    e, rec = setup(image, card)
    name, size0, p, s, n = prefix_sector(e, card)
    T.check('LBA of the prefix sector found', n is not None and p > 3, 'n %r p %d' % (n, p))
    if n is None or p <= 3:
        del e
        drop_card(card)
        return
    _, before = read_file(card, name)
    k = e.sdcard.lba_reads.get(n, 0) + 1
    e.sdcard.read_faults[n] = ({k}, 3)                       # a byte inside the prefix [s, s + p)
    s0 = rec.session
    seen = {}

    def at_session(uc, st):
        if rec.session == s0 + 2 and 'file' not in seen:
            seen['state'] = st
            seen['file'] = read_file(card, name)[1]
    rec.on['log_session_once'].append(at_session)
    T.check('rows written', wait_rows(e, 60))
    res = rec.sessions_after(s0)
    T.check('the fault was met once', e.sdcard.fault_hits == [('read', n, k)], repr(e.sdcard.fault_hits))
    T.check('first session 5 (prefix reads differ), second 0', res[:2] == [(s0 + 1, 5), (s0 + 2, 0)], repr(res))
    T.check('first session: log_read_prefix ran, no open, no write', rec.count('log_read_prefix', s0 + 1) == 1 and
            rec.count('log_open_and_seek', s0 + 1) == 0 and rec.count('log_write_prefix', s0 + 1) == 0)
    if 'state' in seen:
        st = seen['state']
        T.check('at the next session: file unchanged, log_file_size %d, rows pending %d' % (st['file_size'], st['pending']),
                seen['file'] == before and st['file_size'] == size0 and st['pending'] == 60)
    vs = rec.entries('log_verify_file', s0 + 2)
    if vs:
        data = check_file(e, card, name, vs[0], 'C3')
        if data is not None:
            check_rows(data.decode('latin1'), 'C3')
    finish(e)
    del e
    drop_card(card)


def case4(image):
    print('C4 write fault on every write of n: rollback, result 8, the next session writes the same rows')
    card = new_card()
    e, rec = setup(image, card)
    name, size0, p, s, n = prefix_sector(e, card)
    off = p + 5
    T.check('LBA of the prefix sector found, offset %d in it' % off, n is not None and off < 512, 'n %r' % n)
    if n is None or off >= 512:
        del e
        drop_card(card)
        return
    e.sdcard.write_faults[n] = (None, off)
    s0 = rec.session
    seen = {}

    def at_session(uc, st):
        if rec.session == s0 + 2 and 'state' not in seen:
            e.sdcard.write_faults.clear()                   # the card works again from the next session on
            seen['state'] = st
    rec.on['log_session_once'].append(at_session)
    T.check('rows written', wait_rows(e, 60))
    res = rec.sessions_after(s0)
    T.check('first session 8, second 0', res[:2] == [(s0 + 1, 8), (s0 + 2, 0)], repr(res))
    T.check('first session: 2 rewrite rounds, 3 read backs', rec.count('log_rewrite_flush', s0 + 1) == 2 and
            rec.count('log_verify_file', s0 + 1) == 3)
    first = rec.entries('log_session_once', s0 + 1)[0]
    if 'state' in seen:
        st = seen['state']
        T.check('after the rollback: log_pending %d, log_row_no %d, log_blocks %d, log_file_size %d as before the write'
                % (st['pending'], st['row_no'], st['blocks'], st['file_size']),
                (st['pending'], st['row_no'], st['blocks'], st['file_size']) ==
                (first['pending'], first['row_no'], first['blocks'], size0))
    T.check('log_blocks + 1 after the good session', T.rd(e, A_BLOCKS, 4) == first['blocks'] + 1)
    if 'state' in seen:                                 # V1i-1e: the rollback was on the copy's (s, p)
        st = seen['state']
        T.check('C4: at the next session log_prefix_dirty %d = 1, copy (s %d, p %d) = (%d, %d)'
                % (st['dirty'], st['sec'], st['cnt'], s, p), (st['dirty'], st['sec'], st['cnt']) == (1, s, p))
    T.check('C4: the next session takes the normal write path: one read back, no rewrite',
            rec.count('log_verify_file', s0 + 2) == 1 and rec.count('log_rewrite_flush', s0 + 2) == 0)
    T.check('C4: log_prefix_dirty 0 after it', T.rd(e, SYM['log_prefix_dirty']) == 0)
    vs = rec.entries('log_verify_file', s0 + 2)
    if vs:
        data = check_file(e, card, name, vs[0], 'C4')
        if data is not None:
            nums = check_rows(data.decode('latin1'), 'C4')
            T.check('rows R0 + 1 .. R0 + 60 with R0 = %d' % first['row_no'],
                    nums[first['row_no']:first['row_no'] + 60] == list(range(first['row_no'] + 1, first['row_no'] + 61)))
    finish(e)
    del e
    drop_card(card)


def case5(image):
    print('C5 new file (n from a clean run on a copy) with a write fault on a header byte: round 1 repairs')
    card = new_card()
    ref = copy_card(card, 'ref')
    e, rec = setup(image, ref)
    name = file_name(e)
    n = lba_of(ref, name, 0)
    del e, rec
    os.remove(ref)
    T.check('clean run: LBA of the new file\'s first sector found', n is not None, 'n %r' % n)
    if n is None:
        drop_card(card)
        return
    T.Emulator.sdcard_path, T.Emulator.sdcard_mb = card, 64
    e = meter(image, card)
    rec = Rec(e)
    k = e.sdcard.lba_writes.get(n, 0) + 1
    e.sdcard.write_faults[n] = ({k}, 10)
    T.long_press(e, 'MEM')
    e.advance(0.5)
    T.check('logging started', T.rd(e, A_LOGGING) == 1)
    T.check('header session done', wait(e, lambda: len(rec.results['log_session_once']) >= 1 and idle(e), 20.0))
    T.check('the fault was met once', e.sdcard.fault_hits == [('write', n, k)], repr(e.sdcard.fault_hits))
    T.check('one session, result 0', rec.sessions_after(0) == [(1, 0)], repr(rec.sessions_after(0)))
    T.check('one rewrite round, two read backs', rec.count('log_rewrite_flush', 1) == 1 and
            rec.count('log_verify_file', 1) == 2)
    T.check('header no longer due', T.rd(e, A_HEADER_DUE) == 0)
    vs = rec.entries('log_verify_file', 1)
    if vs:
        data = check_file(e, card, file_name(e), vs[0], 'C5')
        T.check('C5: the file starts with START', data is not None and data.startswith(b'START,'))
    finish(e)
    del e
    drop_card(card)


def forced_run(image, card, n_new, ramp=False):
    """Rows 1..60 written, then 'write_crc' on every block until log_force_new_file; with n_new the new file's first
    sector then gets a write fault on every write until the session after the next; with ramp the input steps up by
    10 mV every second while the ring that phase 1 cannot write fills, so its 60 records differ.  Returns (e, rec, info)."""
    e, rec = setup(image, card)
    T.check('rows flush done', wait_rows(e, 60))
    info = {}

    def at_force(uc, st):
        if 'forced' not in info:
            info['forced'] = rec.session                    # the last failed session of phase 1
            e.sdcard.faults['write_crc'] = 0
            if n_new is not None:
                e.sdcard.write_faults[n_new] = (None, 10)

    def at_session(uc, st):
        if 'forced' in info and rec.session == info['forced'] + 2 and 'state' not in info:
            e.sdcard.write_faults.clear()
            info['state'] = st
    rec.on['log_force_new_file'].append(at_force)
    rec.on['log_session_once'].append(at_session)
    info['before'] = Rec.state(e.m.uc)
    e.sdcard.faults['write_crc'] = 10 ** 9
    if ramp:
        t, v = 0.0, 1.0
        while 'forced' not in info and t < 150.0:
            v = round(v + 0.01, 3)
            e.command({'input': {'kind': 'V', 'value': v, 'ac': False}})
            e.advance(1.0)
            t += 1.0
    T.check('new file forced after 20 failed sessions', wait(e, lambda: 'forced' in info, 150.0))
    e.sdcard.faults['write_crc'] = 0
    T.check('phase 2 done', wait(e, lambda: idle(e), 30.0))
    return e, rec, info


def case6(image):
    print('C6 first flush of a forced new file failing every round: rollback to size 0, counters unchanged')
    card = new_card()
    ref = copy_card(card, 'ref')
    e, rec, info = forced_run(image, ref, None)
    names = csv_names(ref)
    name_new = file_name(e)
    n = lba_of(ref, name_new, 0)
    del e, rec
    os.remove(ref)
    T.check('clean run: two files, LBA of the new file\'s first sector found', len(names) == 2 and n is not None,
            'files %r n %r' % (names, n))
    if n is None:
        drop_card(card)
        return
    e, rec, info = forced_run(image, card, n)
    if 'forced' not in info:
        del e
        drop_card(card)
        return
    f = info['forced']
    old = info['before']
    T.check('the fault was met', any(h[1] == n for h in e.sdcard.fault_hits), repr(e.sdcard.fault_hits[:4]))
    # V1i-1f: the new-file branch of session f + 1 repairs the old file first when phase 1 left log_prefix_dirty set
    # ('write_crc' was cleared at log_force_new_file, the new file's fault is on another LBA, so a repair reads back equal
    # without a rewrite round)
    e1 = rec.entries('log_session_once', f + 1)
    d1 = e1[0]['dirty'] if e1 else None
    print('  C6: log_prefix_dirty %r at the header session' % d1)
    rp = [(r, err) for r, err, _ in repairs(rec, f + 1)]
    T.check('C6: log_repair_prefix ran %s' % ('once with result 0, error 0' if d1 else 'not (flag clear)'),
            rp == ([(0, 0)] if d1 else []) and rec.count('log_repair_prefix', f + 1) == (1 if d1 else 0), repr(rp))
    T.check('header session on the new file: result 8 after 2 rewrite rounds',
            rec.result('log_session_once', f + 1) == [8] and rec.count('log_rewrite_flush', f + 1) == 2,
            'results %r' % rec.sessions_after(f))
    if 'state' in info:
        st = info['state']
        T.check('after the rollback: log_file_size %d = 0, log_row_no %d and log_blocks %d unchanged, header due %d'
                % (st['file_size'], st['row_no'], st['blocks'], st['header_due']),
                st['file_size'] == 0 and st['row_no'] == old['row_no'] and st['blocks'] == old['blocks'] and
                st['header_due'] == 1)
    T.check('the next session: result 0', rec.result('log_session_once', f + 2) == [0], repr(rec.sessions_after(f)))
    vs = rec.entries('log_verify_file', f + 2)
    if vs:
        T.check('the header written at offset 0', vs[0]['flush_start'] == 0)
        data = check_file(e, card, file_name(e), vs[0], 'C6')
        T.check('C6: the new file starts with START', data is not None and data.startswith(b'START,'))
    finish(e)
    del e
    drop_card(card)


def case18(image):
    print('C18 forced new file: its first flush holds the header and the 60 rows phase 1 could not write (V1i-1d)')
    card = new_card()
    e, rec, info = forced_run(image, card, None, ramp=True)
    if 'forced' not in info:
        del e
        drop_card(card)
        return
    f = info['forced']
    r0 = info['before']['row_no']
    # read at the end of session f + 1: no later session has run, so rows in the file come from that session
    T.check('only session f + 1 ran after the force (session %d, f %d)' % (rec.session, f), rec.session == f + 1)
    T.check('session f + 1: result 0', rec.result('log_session_once', f + 1) == [0], repr(rec.sessions_after(f)))
    T.check('log_pending 0 after it (%d)' % T.rd(e, A_PENDING, 4), T.rd(e, A_PENDING, 4) == 0)
    T.check('log_row_no %d = %d + 60' % (T.rd(e, A_ROW_NO, 4), r0), T.rd(e, A_ROW_NO, 4) == r0 + 60)
    T.check('largest log_buf_len %d <= 10000' % rec.buf_max_write, rec.buf_max_write <= 10000)
    names = csv_names(card)
    name_new = file_name(e)
    T.check('two files, the new one %s' % name_new, len(names) == 2 and name_new in names, repr(names))
    _, data = read_file(card, name_new)
    text = data.decode('latin1') if data is not None else ''
    lines = text.split('\r\n')
    rows = [ln for ln in lines if ln[:1].isdigit()]
    nums = [int(ln.split(',')[0]) for ln in rows]
    print('  C18: %d rows, first %r, last %r' % (len(rows), rows[:1], rows[-1:]))
    T.check('C18: the new file starts with START', text.startswith('START,'))
    T.check('C18: rows %d .. %d in order, no gap, no repeat' % (r0 + 1, r0 + 60), nums == list(range(r0 + 1, r0 + 61)),
            'first %r last %r count %d' % (nums[:3], nums[-3:], len(nums)))
    # the ring's records were taken while the input rose 10 mV a second: the reading of each row rises (row layout
    # 'number,date,time,mode,reading,unit,...': field 4, as the rows of this case print it)
    vals = []
    for ln in rows:
        try:
            vals.append(float(ln.split(',')[4]))
        except (IndexError, ValueError):
            vals.append(None)
    ok = None not in vals and vals == sorted(vals) and len(set(vals)) >= 30
    T.check('C18: the rows are the ring of the ramp (first reading never falls, at least 30 values)', ok,
            'values %r .. %r, distinct %d' % (vals[:3], vals[-3:], len(set(v for v in vals if v is not None))))
    finish(e)
    del e
    drop_card(card)


def case7(image):
    print('C7 closing session with a write fault in the MIN / MAX rows: repaired')
    card = new_card()
    e, rec = setup(image, card)
    T.check('rows flush done', wait_rows(e, 60))
    info = {}

    def at_minmax(uc, st):
        if 'n' in info:
            return
        name = file_name(e)
        fs, size = st['flush_start'], st['file_size']
        p = size - fs
        n = lba_of(card, name, fs)
        info.update(n=n, p=p, name=name, session=rec.session)
        if n is not None and p + 5 < 512:
            info['k'] = e.sdcard.lba_writes.get(n, 0) + 1
            e.sdcard.write_faults[n] = ({info['k']}, p + 5)
    rec.on['log_write_minmax_rows'].append(at_minmax)
    T.long_press(e, 'MEM')
    T.check('closing session done', wait(e, lambda: T.rd(e, A_LOGGING) == 0 and idle(e), 30.0))
    T.check('fault armed in the MIN / MAX sector (n %r, p %r)' % (info.get('n'), info.get('p')), 'k' in info)
    if 'k' not in info:
        finish(e)
        del e
        drop_card(card)
        return
    cs = info['session']
    T.check('the fault was met once', e.sdcard.fault_hits == [('write', info['n'], info['k'])], repr(e.sdcard.fault_hits))
    T.check('closing session: one rewrite round, its last read back result 0',
            rec.count('log_rewrite_flush', cs) == 1 and rec.result('log_verify_rounds', cs)[-1:] == [0],
            'rounds %r' % rec.result('log_verify_rounds', cs))
    vs = rec.entries('log_verify_file', cs)
    if vs:
        data = check_file(e, card, info['name'], vs[-1], 'C7')
        if data is not None:
            lines = data.decode('latin1').split('\r\n')
            T.check('C7: one MAX row and one MIN row',
                    sum(ln.startswith('MAX,') for ln in lines) == 1 and sum(ln.startswith('MIN,') for ln in lines) == 1)
    finish(e)
    del e
    drop_card(card)


def case8(image):
    print('C8 bound: mode 22, 10-digit row numbers, 60 rows, 20 failing closing tries: log_buf_len <= %d' % BOUND)
    card = new_card()
    e, rec = setup(image, card, va=True)
    e.m.uc.mem_write(A_ROW_NO, (4000000000).to_bytes(4, 'little'))
    info = {}

    def at_stop(uc, st):
        rv = rec.result('log_verify_rounds', rec.session)
        if 'session' not in info and rv == [0]:             # the rows of this session read back equal
            info['session'] = rec.session
            e.sdcard.faults['write_crc'] = 10 ** 9
    rec.on['log_stop'].append(at_stop)
    T.check('rows session with the end-of-log stop done',
            wait(e, lambda: 'session' in info and T.rd(e, A_LOGGING) == 0 and idle(e), 120.0))
    e.sdcard.faults['write_crc'] = 0
    if 'session' in info:
        cs = info['session']
        vs = rec.entries('log_verify_file', cs)
        T.check('rows flush with 10-digit row numbers', bool(vs) and b'4000000001,' in vs[0]['buf'])
        T.check('20 closing tries and the repair (log_save_flush_state 1 + 20 + 1 in the session)',
                rec.count('log_save_flush_state', cs) == 22, 'calls %d' % rec.count('log_save_flush_state', cs))
        # V1i-1f: the tries roll back on the copy's (s, p), so the give-up runs log_repair_prefix with 'write_crc' still
        # armed.  'write_crc' makes the card refuse every block and store nothing (emu/sdcard.py:225, 650-651), so the
        # card still holds the prefix of the last good flush: the repair reads it back equal to the copy, result 0, no
        # error code, flag cleared (measured.md 2026-12-18 test_log_verify.py)
        ent = rec.entries('log_repair_prefix', cs)
        rp = [(r, err) for r, err, ref in repairs(rec, cs)]
        T.check('C8: one log_repair_prefix at the give-up (log_prefix_dirty 1 at its entry), result 0, log_error_code 0',
                len(ent) == 1 and ent[0]['dirty'] == 1 and rp == [(0, 0)],
                repr((ent[0]['dirty'] if ent else None, rp)))
        T.check('C8: log_prefix_dirty 0 after the session (the card kept the good prefix)',
                T.rd(e, SYM['log_prefix_dirty']) == 0)
        print('  rows flush log_buf_len %d, MIN / MAX writes %d' % (vs[0]['buf_len'] if vs else -1,
                                                                   rec.count('log_write_minmax_rows', cs)))
    print('  largest log_buf_len: at a read back %d, after an append %d' % (rec.buf_max_verify, rec.buf_max_write))
    T.check('largest log_buf_len <= %d' % BOUND, 0 < rec.buf_max_write <= BOUND and rec.buf_max_verify <= BOUND)
    finish(e)
    del e
    drop_card(card)


# ---------------------------------------------------------------------- V1i-1e cases
def watch_prefix_reads(e, rec, n):
    """Card reads of LBA n inside each log_read_prefix that returned 0: list of (session, reads) counted from its entry
    to the log_open_and_seek entry that follows it (the next routine log_session_once calls after a result 0)."""
    out = []
    cur = {}

    def at_prefix(uc, st):
        cur.update(s=rec.session, c=e.sdcard.lba_reads.get(n, 0))

    def at_open(uc, st):
        if 'c' in cur:
            out.append((cur.pop('s'), e.sdcard.lba_reads.get(n, 0) - cur.pop('c')))
    rec.on['log_read_prefix'].append(at_prefix)
    rec.on['log_open_and_seek'].append(at_open)
    return out


def prefix_fault(e, rec, card, faulty, off_of, label):
    """Cases 9, 9b, 11: write fault at offset off_of(p) < p of the prefix sector n on every write of the next `faulty`
    sessions (removed at the entry of the session after them), then the checks of design.md "V1i-1e revised"."""
    name, size0, p, s, n = prefix_sector(e, card)
    off = off_of(p) if p > 0 else -1
    T.check('%s: LBA of the prefix sector found, p %d, fault offset %d inside the prefix' % (label, p, off),
            n is not None and 0 <= off < p, 'n %r' % n)
    if n is None or not 0 <= off < p:
        return
    _, before = read_file(card, name)
    orig = before[s:s + p]
    e.sdcard.write_faults[n] = (None, off)
    s0 = rec.session
    last = s0 + faulty + 1                              # the first session on a working card
    seen = {}
    reads = watch_prefix_reads(e, rec, n)

    def at_session(uc, st):
        if rec.session == s0 + 2 and 'file2' not in seen:
            seen['file2'] = read_file(card, name)[1]      # the card after the first rollback
        if rec.session == last and 'cleared' not in seen:
            e.sdcard.write_faults.clear()
            seen['cleared'] = True
    rec.on['log_session_once'].append(at_session)
    T.check('%s: sessions up to %d done' % (label, last - s0),
            wait(e, lambda: rec.result('log_session_once', last) != [] and idle(e), 120.0))
    dirty_end = T.rd(e, SYM['log_prefix_dirty'])
    res = rec.sessions_after(s0)
    want = [(s0 + i, 8) for i in range(1, faulty + 1)] + [(last, 0)]
    T.check('%s: session results %r' % (label, [r for _, r in want]), res[:faulty + 1] == want, repr(res))
    T.check('%s: the fault was met' % label, any(h[:2] == ('write', n) for h in e.sdcard.fault_hits),
            repr(e.sdcard.fault_hits[:4]))
    f2 = seen.get('file2')
    T.check('%s: after the first rollback the card holds byte s + %d wrong' % (label, off),
            f2 is not None and len(f2) > s + off and f2[s + off] != before[s + off])
    for ss in range(s0 + 2, last + 1):
        st = rec.entries('log_session_once', ss)
        T.check('%s: session %d starts with log_prefix_dirty 1 and the copy (s %d, p %d) = the file bytes [s, s + p) '
                'before the fault' % (label, ss - s0, s, p),
                bool(st) and (st[0]['dirty'], st[0]['sec'], st[0]['cnt']) == (1, s, p) and st[0]['good'] == orig,
                repr(st[0]['dirty'] if st else None))
    pr = [(ss, r) for ss, r in reads if s0 < ss <= last]
    T.check('%s: log_read_prefix read LBA n in session 1 only (reads per session %r)' % (label, pr),
            [ss for ss, _ in pr] == list(range(s0 + 1, last + 1)) and pr[0][1] > 0 and
            all(r == 0 for _, r in pr[1:]))
    T.check('%s: the good session: one read back, no rewrite' % label,
            rec.count('log_verify_file', last) == 1 and rec.count('log_rewrite_flush', last) == 0)
    vs = rec.entries('log_verify_file', last)
    if vs:
        data = check_file(e, card, name, vs[-1], label)
        if data is not None:
            T.check('%s: file bytes [s, s + p) equal to those before the fault' % label, data[s:s + p] == orig)
            check_rows(data.decode('latin1'), label)
    T.check('%s: log_prefix_dirty %d = 0 after the good session' % (label, dirty_end), dirty_end == 0)


def case9(image):
    print('C9 write fault inside the prefix in session 1: rollback, session 2 writes the copy without a card read')
    card = new_card()
    e, rec = setup(image, card)
    prefix_fault(e, rec, card, 1, lambda p: p // 2, 'C9')
    finish(e)
    del e
    drop_card(card)


def case9b(image):
    print('C9b write fault inside the prefix through sessions 1 and 2: [8, 8, 0], the copy unchanged')
    card = new_card()
    e, rec = setup(image, card)
    prefix_fault(e, rec, card, 2, lambda p: p // 2, 'C9b')
    finish(e)
    del e
    drop_card(card)


def case9c(image):
    print('C9c closing try 1 with a write fault inside the prefix: try 2 writes the copy, MIN / MAX read back equal')
    card = new_card()
    e, rec = setup(image, card)
    T.check('rows flush done', wait_rows(e, 60))
    info = {}
    snaps = []                                          # file at each log_read_prefix entry after the press

    def at_prefix(uc, st):
        if 'press' not in info:
            return
        if 'k' in info and 'cleared' not in info:       # try 2: the card works again
            e.sdcard.write_faults.clear()
            info.update(cleared=rec.session, reads0=e.sdcard.lba_reads.get(info['n'], 0))
        elif 'k' not in info:
            snaps.append(read_file(card, file_name(e))[1])

    def at_open(uc, st):
        if 'cleared' in info and 'reads1' not in info:
            info['reads1'] = e.sdcard.lba_reads.get(info['n'], 0)

    def at_minmax(uc, st):
        if 'press' not in info or 'n' in info:
            return
        name = file_name(e)
        fs, size = st['flush_start'], st['file_size']
        p = size - fs
        n = lba_of(card, name, fs)
        info.update(n=n, p=p, s=fs, name=name, session=rec.session)
        if n is not None and p > 0 and snaps and snaps[-1] is not None:
            info.update(k=True, off=p // 2, before=snaps[-1])
            e.sdcard.write_faults[n] = (None, p // 2)
    rec.on['log_read_prefix'].append(at_prefix)
    rec.on['log_open_and_seek'].append(at_open)
    rec.on['log_write_minmax_rows'].append(at_minmax)
    info['press'] = True
    T.long_press(e, 'MEM')
    T.check('closing session done', wait(e, lambda: T.rd(e, A_LOGGING) == 0 and idle(e), 60.0))
    T.check('fault armed in the MIN / MAX sector (n %r, p %r)' % (info.get('n'), info.get('p')), 'k' in info)
    if 'k' not in info:
        finish(e)
        del e
        drop_card(card)
        return
    cs, s, p, n = info['session'], info['s'], info['p'], info['n']
    rv = rec.result('log_verify_rounds', cs)
    T.check('C9c: the fault was met', any(h[:2] == ('write', n) for h in e.sdcard.fault_hits))
    T.check('C9c: closing try 1 rolled back (8), try 2 read back equal (0)', rv[-2:] == [8, 0], 'rounds %r' % rv)
    T.check('C9c: try 2 in the same session', info.get('cleared') == cs)
    T.check('C9c: try 2 log_read_prefix made no card read of LBA n',
            'reads1' in info and info['reads1'] - info['reads0'] == 0,
            'reads %r' % (info.get('reads1', 0) - info.get('reads0', 0)))
    vs = rec.entries('log_verify_file', cs)
    if vs:
        data = check_file(e, card, info['name'], vs[-1], 'C9c')
        if data is not None:
            T.check('C9c: file bytes [s, s + p) equal to those before try 1', data[s:s + p] == info['before'][s:s + p])
            lines = data.decode('latin1').split('\r\n')
            T.check('C9c: one MAX row and one MIN row',
                    sum(ln.startswith('MAX,') for ln in lines) == 1 and sum(ln.startswith('MIN,') for ln in lines) == 1)
    T.check('C9c: log_prefix_dirty 0', T.rd(e, SYM['log_prefix_dirty']) == 0)
    finish(e)
    del e
    drop_card(card)


def stopped_with_copy(image, label, size_add=0):
    """Logging stopped (closing done); then log_pending = 7 and the copy written as a rollback leaves it: log_prefix_dirty 1,
    (s, p) from log_file_size + size_add (critique m1), log_prefix_good = the file bytes [s, s + p) of the real file
    (as far as it has them), log_prefix_vsn = the card's serial.  Returns (e, rec, card, name, size, data, s, p) or None."""
    card = new_card()
    e, rec = setup(image, card)
    T.long_press(e, 'MEM')
    T.check('%s: logging stopped' % label, wait(e, lambda: T.rd(e, A_LOGGING) == 0 and idle(e), 30.0))
    name = file_name(e)
    size, data = read_file(card, name)
    fsz = T.rd(e, A_FILE_SIZE, 4) + size_add
    p = fsz & 0x1FF
    s = fsz - p
    T.check('%s: file found, p %d > 0' % (label, p), data is not None and p > 0)
    if data is None or p == 0:
        finish(e)
        del e
        drop_card(card)
        return None
    uc = e.m.uc
    uc.mem_write(A_FILE_SIZE, fsz.to_bytes(4, 'little'))
    uc.mem_write(A_PENDING, (7).to_bytes(4, 'little'))
    uc.mem_write(SYM['log_prefix_dirty'], b'\x01')
    uc.mem_write(SYM['log_prefix_cnt'], p.to_bytes(2, 'little'))
    uc.mem_write(SYM['log_prefix_sec'], s.to_bytes(4, 'little'))
    uc.mem_write(SYM['log_prefix_good'], data[s:s + p].ljust(p, b'\x00'))
    uc.mem_write(SYM['log_prefix_vsn'], vol_serial(e).to_bytes(4, 'little'))
    st = Rec.state(uc)
    T.check('%s: set: log_pending 7, log_prefix_dirty 1, copy (s %d, p %d), serial %08X'
            % (label, s, p, st['vsn']), (st['pending'], st['dirty'], st['cnt'], st['sec']) == (7, 1, p, s))
    return e, rec, card, name, size, data, s, p


def restart(e, rec, label):
    """MEM long (log_start); returns the number of the first session of the new run once it is done."""
    s0 = rec.session
    T.long_press(e, 'MEM')
    e.advance(0.5)
    T.check('%s: logging started again' % label, T.rd(e, A_LOGGING) == 1)
    T.check('%s: first session of the new run done' % label,
            wait(e, lambda: rec.sessions_after(s0) != [] and idle(e), 30.0))
    return s0 + 1


def check_select(rec, session, label, pending=True):
    """At the log_select_file entry of `session`: log_prefix_dirty and log_prefix_cnt 0, and with `pending` (a new run:
    log_start cleared it) log_pending 0; after log_force_new_file the rows stay pending for the new file."""
    st = rec.entries('log_select_file', session)
    got = (st[0]['pending'] if pending else 0, st[0]['dirty'], st[0]['cnt']) if st else None
    T.check('%s: at log_select_file %slog_prefix_dirty, log_prefix_cnt = 0'
            % (label, 'log_pending, ' if pending else ''), got == (0, 0, 0), repr(got))


def check_new_file(e, card, old, label):
    new = file_name(e)
    _, data = read_file(card, new)
    T.check('%s: a new file %s (old %s) that starts with START' % (label, new, old),
            new != old and data is not None and data.startswith(b'START,'))


def case10(image):
    print('C10 log_start with log_pending 7 and a valid copy (log_prefix_dirty 1): one repair 0, file unchanged')
    r = stopped_with_copy(image, 'C10')
    if r is None:
        return
    e, rec, card, name, size, data, s, p = r
    s1 = restart(e, rec, 'C10')
    ent = rec.entries('log_repair_prefix', s1)
    T.check('C10: one log_repair_prefix in the first session, log_pending 0 at its entry, result 0, log_error_code 0',
            len(ent) == 1 and ent[0]['pending'] == 0 and [(x, y) for x, y, _ in repairs(rec, s1)] == [(0, 0)],
            repr(repairs(rec, s1)))
    size2, data2 = read_file(card, name)
    T.check('C10: the old file unchanged (size %r, bytes)' % size2, size2 == size and data2 == data)
    check_select(rec, s1, 'C10')
    check_new_file(e, card, name, 'C10')
    finish(e)
    del e
    drop_card(card)


def case16(image):
    print('C16 the file named by the copy is shorter than s + p: no write, SdE09')
    r = stopped_with_copy(image, 'C16', size_add=1024)
    if r is None:
        return
    e, rec, card, name, size, data, s, p = r
    T.check('C16: the file (%d bytes) is shorter than s + p = %d' % (size, s + p), size < s + p)
    s1 = restart(e, rec, 'C16')
    T.check('C16: one log_repair_prefix, result 9, log_error_code 9, ui_refresh_request 1',
            rec.count('log_repair_prefix', s1) == 1 and repairs(rec, s1) == [(9, 9, 1)], repr(repairs(rec, s1)))
    T.check('C16: no open for writing in that session', rec.count('log_open_and_seek', s1) == 0)
    size2, data2 = read_file(card, name)
    T.check('C16: the old file unchanged (size %r, bytes)' % size2, size2 == size and data2 == data)
    check_select(rec, s1, 'C16')
    check_new_file(e, card, name, 'C16')
    finish(e)
    del e
    drop_card(card)


# ---------------------------------------------------------------------- V1i-1f cases (design.md "V1i-1f revised")
def phase1_fault(image, label, at_force):
    """Write fault at off = p // 2 < p of the prefix sector n on every write from the rows flush on: 20 failed sessions
    (each rolled back on the copy's (s, p)), log_force_new_file, at whose entry at_force(e, info) runs; the next session
    takes the new-file branch.  Returns (e, rec, card, info) with info: name, s, p, n, off, orig (file bytes [s, s + p)
    before the fault), forced (session of log_force_new_file), rep (session of log_repair_prefix), reads1 (card reads of
    n from the log_repair_prefix entry to its log_open_and_seek), writes_rep (writes of n from the log_repair_prefix
    entry to the log_select_file entry), vsn (card serial at the force); None when n or p is unusable."""
    card = new_card()
    e, rec = setup(image, card)
    name, size0, p, s, n = prefix_sector(e, card)
    off = p // 2
    T.check('%s: LBA of the prefix sector found, p %d, fault offset %d inside the prefix' % (label, p, off),
            n is not None and 0 <= off < p, 'n %r' % n)
    if n is None or not 0 <= off < p:
        finish(e)
        del e
        drop_card(card)
        return None
    _, before = read_file(card, name)
    info = {'name': name, 's': s, 'p': p, 'n': n, 'off': off, 'orig': before[s:s + p]}
    e.sdcard.write_faults[n] = (None, off)

    def on_force(uc, st):
        if 'forced' not in info:
            info.update(forced=rec.session, force_state=st, vsn=vol_serial(e))
            at_force(e, info)

    def on_repair(uc, st):
        if 'rep' not in info:
            info.update(rep=rec.session, reads0=e.sdcard.lba_reads.get(n, 0), writes0=e.sdcard.lba_writes.get(n, 0))

    def on_open(uc, st):
        if 'rep' in info and rec.session == info['rep'] and 'reads1' not in info:
            info['reads1'] = e.sdcard.lba_reads.get(n, 0) - info['reads0']

    def on_select(uc, st):
        if 'rep' in info and 'writes_rep' not in info:
            info['writes_rep'] = e.sdcard.lba_writes.get(n, 0) - info['writes0']
    rec.on['log_force_new_file'].append(on_force)
    rec.on['log_repair_prefix'].append(on_repair)
    rec.on['log_open_and_seek'].append(on_open)
    rec.on['log_select_file'].append(on_select)
    T.check('%s: new file forced after 20 failed sessions' % label, wait(e, lambda: 'forced' in info, 200.0))
    T.check('%s: phase 2 done' % label, wait(e, lambda: idle(e), 60.0))
    if 'forced' in info:
        f = info['forced']
        st = info['force_state']
        T.check('%s: 20 sessions with result 8 before the force' % label,
                [r for ss, r in rec.sessions_after(f - 20) if ss <= f] == [8] * 20, repr(rec.sessions_after(f - 20)[:3]))
        T.check('%s: at log_force_new_file log_prefix_dirty 1, copy (s %d, p %d) = the bytes before the fault, '
                'log_prefix_vsn = the card serial %08X' % (label, s, p, info['vsn']),
                (st['dirty'], st['sec'], st['cnt'], st['vsn']) == (1, s, p, info['vsn']) and st['good'] == info['orig'])
        T.check('%s: log_repair_prefix once, in the session after the force' % label,
                info.get('rep') == f + 1 and rec.count('log_repair_prefix', f + 1) == 1, repr(info.get('rep')))
        check_select(rec, f + 1, label, pending=False)
    return e, rec, card, info


def case14(image):
    print('C14 fault inside the prefix through phase 1, cleared at log_force_new_file: the repair writes the copy')
    r = phase1_fault(image, 'C14', lambda e, info: e.sdcard.write_faults.clear())
    if r is None:
        return
    e, rec, card, info = r
    if 'forced' in info:
        f, s, p = info['forced'], info['s'], info['p']
        T.check('C14: repair result 0, log_error_code 0', [(x, y) for x, y, _ in repairs(rec, f + 1)] == [(0, 0)],
                repr(repairs(rec, f + 1)))
        T.check('C14: no card read of LBA n before the repair\'s write (%r)' % info.get('reads1'), info.get('reads1') == 0)
        _, data = read_file(card, info['name'])
        T.check('C14: old file bytes [s, s + p) equal to those before the fault', data is not None and
                data[s:s + p] == info['orig'])
        check_new_file(e, card, info['name'], 'C14')
        T.check('C14: log_error_code 0 at the end', T.rd(e, A_ERR) == 0)
    finish(e)
    del e
    drop_card(card)


def case14b(image):
    print('C14b fault kept through the repair: the repair fails, SdE09, the new file is written')
    r = phase1_fault(image, 'C14b', lambda e, info: None)
    if r is None:
        return
    e, rec, card, info = r
    e.sdcard.write_faults.clear()
    if 'forced' in info:
        f = info['forced']
        T.check('C14b: repair result 9, log_error_code 9, ui_refresh_request 1', repairs(rec, f + 1) == [(9, 9, 1)],
                repr(repairs(rec, f + 1)))
        check_new_file(e, card, info['name'], 'C14b')
        T.check('C14b: log_error_code 9 at the end', T.rd(e, A_ERR) == 9)
    finish(e)
    del e
    drop_card(card)


def case17(image):
    print('C17 another volume serial between the rollback and the repair: no write, SdE09')

    def at_force(e, info):
        e.sdcard.write_faults.clear()
        set_vol_serial(e, info['vsn'] ^ 0xFFFFFFFF)
    r = phase1_fault(image, 'C17', at_force)
    if r is None:
        return
    e, rec, card, info = r
    if 'forced' in info:
        f, s, p, off = info['forced'], info['s'], info['p'], info['off']
        T.check('C17: repair result 9, log_error_code 9, ui_refresh_request 1', repairs(rec, f + 1) == [(9, 9, 1)],
                repr(repairs(rec, f + 1)))
        T.check('C17: no open and no write of LBA n by the repair', 'reads1' not in info and info.get('writes_rep') == 0,
                repr((info.get('reads1'), info.get('writes_rep'))))
        _, data = read_file(card, info['name'])
        T.check('C17: the old file still holds byte s + %d as the fault left it' % off,
                data is not None and len(data) > s + off and data[s + off] != info['orig'][off])
        check_new_file(e, card, info['name'], 'C17')
    finish(e)
    del e
    drop_card(card)


def closing_fault(image, label, clear_at_repair):
    """Closing (MEM long): write fault at p // 2 < p of the MIN / MAX sector n on every write from closing try 1 on (armed
    at its log_write_minmax_rows): 20 failed tries, then log_repair_prefix at the give-up; with clear_at_repair the
    fault is removed at its entry.  Returns (e, rec, card, info) or None."""
    card = new_card()
    e, rec = setup(image, card)
    T.check('%s: rows flush done' % label, wait_rows(e, 60))
    info = {}
    snaps = []

    def at_prefix(uc, st):
        if 'press' in info and 'k' not in info:
            snaps.append(read_file(card, file_name(e))[1])

    def at_minmax(uc, st):
        if 'press' not in info or 'n' in info:
            return
        name = file_name(e)
        fs, size = st['flush_start'], st['file_size']
        p = size - fs
        n = lba_of(card, name, fs)
        info.update(n=n, p=p, s=fs, name=name, session=rec.session)
        if n is not None and p > 0 and snaps and snaps[-1] is not None:
            info.update(k=True, off=p // 2, before=snaps[-1])
            e.sdcard.write_faults[n] = (None, p // 2)

    def at_repair(uc, st):
        if 'rep' not in info:
            info.update(rep=rec.session, rep_state=st)
            if clear_at_repair:
                e.sdcard.write_faults.clear()
    rec.on['log_read_prefix'].append(at_prefix)
    rec.on['log_write_minmax_rows'].append(at_minmax)
    rec.on['log_repair_prefix'].append(at_repair)
    info['press'] = True
    T.long_press(e, 'MEM')
    T.check('%s: closing session done' % label, wait(e, lambda: T.rd(e, A_LOGGING) == 0 and idle(e), 120.0))
    T.check('%s: fault armed in the MIN / MAX sector (n %r, p %r)' % (label, info.get('n'), info.get('p')), 'k' in info)
    if 'k' not in info:
        finish(e)
        del e
        drop_card(card)
        return None
    cs = info['session']
    rv = rec.result('log_verify_rounds', cs)
    T.check('%s: 20 closing tries rolled back (8)' % label, rv[-20:] == [8] * 20 and rec.count('log_write_minmax_rows', cs)
            == 20, 'rounds %r' % rv)
    T.check('%s: log_repair_prefix once at the give-up, log_prefix_dirty 1 at its entry' % label,
            info.get('rep') == cs and rec.count('log_repair_prefix', cs) == 1 and info['rep_state']['dirty'] == 1)
    return e, rec, card, info


def case15(image):
    print('C15 closing fault on all 20 tries, cleared at the repair: the repair writes the copy')
    r = closing_fault(image, 'C15', True)
    if r is None:
        return
    e, rec, card, info = r
    cs, s, p = info['session'], info['s'], info['p']
    T.check('C15: repair result 0, log_error_code 0', [(x, y) for x, y, _ in repairs(rec, cs)] == [(0, 0)],
            repr(repairs(rec, cs)))
    _, data = read_file(card, info['name'])
    T.check('C15: file bytes [s, s + p) equal to those before try 1', data is not None and
            data[s:s + p] == info['before'][s:s + p])
    T.check('C15: log_prefix_dirty 0', T.rd(e, SYM['log_prefix_dirty']) == 0)
    T.check('C15: log_error_code 0', T.rd(e, A_ERR) == 0)
    finish(e)
    del e
    drop_card(card)


def case15b(image):
    print('C15b closing fault kept through the repair: SdE09, the flag stays; the next run\'s first session repairs')
    r = closing_fault(image, 'C15b', False)
    if r is None:
        return
    e, rec, card, info = r
    cs, s, p = info['session'], info['s'], info['p']
    T.check('C15b: repair result 9, log_error_code 9, ui_refresh_request 1', repairs(rec, cs) == [(9, 9, 1)],
            repr(repairs(rec, cs)))
    T.check('C15b: log_prefix_dirty 1 after the closing session', T.rd(e, SYM['log_prefix_dirty']) == 1)
    e.sdcard.write_faults.clear()
    s1 = restart(e, rec, 'C15b')
    T.check('C15b: the first session of the next run: one log_repair_prefix, result 0',
            rec.count('log_repair_prefix', s1) == 1 and [x for x, _, _ in repairs(rec, s1)] == [0],
            repr(repairs(rec, s1)))
    _, data = read_file(card, info['name'])
    T.check('C15b: file bytes [s, s + p) equal to those before try 1', data is not None and
            data[s:s + p] == info['before'][s:s + p])
    check_select(rec, s1, 'C15b')
    check_new_file(e, card, info['name'], 'C15b')
    finish(e)
    del e
    drop_card(card)


def case11(image):
    print('C11 p > 255: rows flushes until log_file_size AND 0x1FF > 255, then case 9 with off = p - 1')
    card = new_card()
    e, rec = setup(image, card)
    k = 0
    while (T.rd(e, A_FILE_SIZE, 4) & 0x1FF) <= 255 and k < 8:
        k += 1
        if not wait_rows(e, 60 * k):
            break
    p = T.rd(e, A_FILE_SIZE, 4) & 0x1FF
    T.check('C11: p = %d > 255 after %d rows flushes' % (p, k), p > 255)
    if p > 255:
        prefix_fault(e, rec, card, 1, lambda q: q - 1, 'C11')
    finish(e)
    del e
    drop_card(card)


def case12(image):
    print('C12 read fault on read 2 of log_read_prefix: result 5 without an open, the next session writes the rows')
    card = new_card()
    e, rec = setup(image, card)
    name, size0, p, s, n = prefix_sector(e, card)
    T.check('LBA of the prefix sector found', n is not None and p > 3, 'n %r p %d' % (n, p))
    if n is None or p <= 3:
        del e
        drop_card(card)
        return
    s0 = rec.session
    info = {}

    def at_prefix(uc, st):
        if rec.session == s0 + 1 and 'opens' not in info:
            info['opens'] = 0

    def at_f_open(uc, address, size, user):
        if 'opens' in info and 'k' not in info:
            info['opens'] += 1
            if info['opens'] == 2:                      # the f_open of read 2
                info['k'] = e.sdcard.lba_reads.get(n, 0) + 1
                e.sdcard.read_faults[n] = ({info['k']}, 3)
    rec.on['log_read_prefix'].append(at_prefix)
    e.m.uc.hook_add(UC_HOOK_CODE, at_f_open, None, SYM['fat_f_open'], SYM['fat_f_open'])
    T.check('rows written', wait_rows(e, 60))
    res = rec.sessions_after(s0)
    T.check('the fault was armed at read 2 and met once',
            'k' in info and e.sdcard.fault_hits == [('read', n, info['k'])], repr(e.sdcard.fault_hits))
    T.check('first session 5, second 0', res[:2] == [(s0 + 1, 5), (s0 + 2, 0)], repr(res))
    T.check('first session: log_read_prefix ran, no open, no write', rec.count('log_read_prefix', s0 + 1) == 1 and
            rec.count('log_open_and_seek', s0 + 1) == 0 and rec.count('log_write_prefix', s0 + 1) == 0)
    vs = rec.entries('log_verify_file', s0 + 2)
    if vs:
        data = check_file(e, card, name, vs[0], 'C12')
        if data is not None:
            check_rows(data.decode('latin1'), 'C12')
    finish(e)
    del e
    drop_card(card)


def case13(image):
    print('C13 read fault inside log_verify_file: one rewrite round, two read backs, result 0')
    card = new_card()
    e, rec = setup(image, card)
    name, size0, p, s, n = prefix_sector(e, card)
    off = p + 5
    T.check('LBA of the prefix sector found, offset %d in it' % off, n is not None and off < 512, 'n %r' % n)
    if n is None or off >= 512:
        del e
        drop_card(card)
        return
    s0 = rec.session
    info = {}

    def at_verify(uc, st):
        if rec.session == s0 + 1 and 'k' not in info:
            info['k'] = e.sdcard.lba_reads.get(n, 0) + 1
            e.sdcard.read_faults[n] = ({info['k']}, off)
    rec.on['log_verify_file'].append(at_verify)
    T.check('rows flush done', wait_rows(e, 60))
    T.check('the fault was met once', 'k' in info and e.sdcard.fault_hits == [('read', n, info['k'])],
            repr(e.sdcard.fault_hits))
    T.check('one session, result 0', rec.sessions_after(s0) == [(s0 + 1, 0)], repr(rec.sessions_after(s0)))
    T.check('one rewrite round, two read backs, log_verify_rounds 0',
            rec.count('log_rewrite_flush', s0 + 1) == 1 and rec.count('log_verify_file', s0 + 1) == 2 and
            rec.result('log_verify_rounds', s0 + 1) == [0])
    vs = rec.entries('log_verify_file', s0 + 1)
    if vs:
        data = check_file(e, card, name, vs[-1], 'C13')
        if data is not None:
            check_rows(data.decode('latin1'), 'C13')
    finish(e)
    del e
    drop_card(card)


CASES = {'1': case1, '2': case2, '3': case3, '4': case4, '5': case5, '6': case6, '7': case7, '8': case8, '9': case9,
         '9b': case9b, '9c': case9c, '10': case10, '11': case11, '12': case12, '13': case13, '14': case14,
         '14b': case14b, '15': case15, '15b': case15b, '16': case16, '17': case17, '18': case18}


def main(argv):
    argv = list(argv)
    names = list(CASES)
    if argv and argv[0] == '--cases':
        names = argv[1].split(',')
        argv = argv[2:]
        unknown = [n for n in names if n not in CASES]
        if unknown:
            raise SystemExit('unknown case(s) %s; cases: %s' % (', '.join(unknown), ', '.join(CASES)))
    image = argv[0] if argv else os.path.join(T.ROOT, 'firmware', 'build', 'EEVBlog.bin')
    mp = os.path.join(os.path.dirname(os.path.abspath(image)), '121gw.map')
    for n in NAMES:
        a = T.symbol(mp, n)
        SYM[n] = a if n in DATA else a & ~1                 # Thumb bit off for code; RAM addresses as they are
    if not (0 < SYM['log_write_session'] - SYM['log_write_step'] < 0x200 and
            0 < SYM['log_set_file_time'] - SYM['log_session_once'] < 0x800):
        raise SystemExit('files.s layout: log_write_step / log_write_session or log_session_once / log_set_file_time not '
                         'consecutive in %s' % mp)
    for n in names:
        CASES[n](image)
    print('RESULT', ('FAIL: ' + ', '.join(T.fails)) if T.fails else 'ALL PASS', flush=True)
    return 1 if T.fails else 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))

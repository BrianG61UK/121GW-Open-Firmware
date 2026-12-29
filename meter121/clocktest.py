"""The clock test (METER view, "Clock test"; firmware F-1.55 or newer, IMP-77, firmware rtc/clktest.s): the meter times
its clock chip (NJU6350) against its own crystal-trimmed run clock, checks its registers, and the program counts the
chip's seconds against the computer's clock at the same time.  This module holds the protocol and the verdict; app.py
runs it, report-style text goes into 121GW-clocktest-<date>_<time>.txt for a GitHub issue.

Meter API (card.Client.request):
  T_CLKTEST 0x1D, payload 1 byte: 0 start (a start while one runs starts it again), 1 stop.  Status 0 started, 3 not now
            (logging), 0x22 a wrong payload.
  T_CLKRESULT 0x1E: status 0x20 no test since power-on; 0x26 running, field = steps counted so far; 0 ended, field = the
            test's version, data = the result (decode()).
"""
import struct

T_CLKTEST, T_CLKRESULT = 0x1D, 0x1E
ST_DONE, ST_NOTNOW, ST_ARG, ST_NONE, ST_BUSY = 0, 3, 0x22, 0x20, 0x26
START, STOP = b'\x00', b'\x01'
MIN_VERSION = (1, 5, 5)                    # firmware F-1.55
HEAD = 30                                  # result bytes before the intervals
STEPS = 60                                 # seconds the meter times (CT_STEPS)
RESULT_MAX = HEAD + 2 * STEPS              # 150 bytes
TIM_PSC1 = 261                             # MSI cycles per TIM2 count (sys/main.s TIM2 PSC 260)
NORMAL_PCT = 3.0                           # "normal" within 3 %: the trimmed MSI's drift over temperature (IMP-46)
BUSY_TICKS = 50                            # a main loop gap above 0.5 s (ticks of 10.02 ms): run the test again
APP_LIMIT_S = 200.0                        # the meter ends after 150 s at most; the program waits this long
POLL_S = 1.0                               # the program asks for the result once a second
REASONS = {0: 'completed (60 seconds timed)',
           1: 'no new second for 5 s: the clock chip stopped or runs more than 5 times slow',
           2: 'time limit of 150 s reached',
           3: 'stopped by the program',
           4: 'interrupted: the meter switched its run clock (card access or logging)',
           5: 'interrupted: the clock was set during the test',
           6: 'interrupted: the meter went to sleep'}
REG_NAMES = ('year', 'month', 'date', 'day of week', 'hour', 'minute', 'second')


def decode(data):
    """The result bytes of an ended test (firmware rtc/clktest.s header) as a dict; ValueError when too short."""
    if len(data) < HEAD:
        raise ValueError('clock test result of %d bytes (at least %d)' % (len(data), HEAD))
    n = data[2]
    if len(data) < HEAD + 2 * n:
        raise ValueError('clock test result of %d bytes for %d steps' % (len(data), n))
    r = {'version': data[0], 'reason': data[1], 'n': n, 'wrong': data[3], 'long': data[4], 'mismatch': data[5],
         'invalid': data[6], 'dc': data[7], 'regs': list(data[8:15]), 'ck_status': data[15]}
    r['hz'], r['total'] = struct.unpack_from('<II', data, 16)
    r['max_ms'], r['min_ms'], r['max_gap'] = struct.unpack_from('<HHH', data, 24)
    r['intervals'] = list(struct.unpack_from('<%dH' % n, data, HEAD))
    return r


def seconds_per_step(r):
    """Run-clock seconds per chip second (1.0 = right), or None without a timed step."""
    if not r['n'] or not r['hz']:
        return None
    return r['total'] * TIM_PSC1 / r['hz'] / r['n']


def app_rate(samples):
    """Chip seconds per computer second from the program's own samples [(computer time, steps counted)], or None.
    Uses the first and the last change of the count (the count is 0 until the meter's second edge, so the first sample
    is not a change), so the error is at most one poll on each end."""
    ch, last = [], samples[0][1] if samples else None
    for s in samples[1:]:
        if s[1] != last:
            ch.append(s)
            last = s[1]
    if len(ch) < 2 or ch[-1][0] <= ch[0][0]:
        return None
    return (ch[-1][1] - ch[0][1]) / (ch[-1][0] - ch[0][0])


def verdict(r):
    """(short verdict, list of findings) for a decoded result."""
    found = []
    busy = r['max_gap'] > BUSY_TICKS
    if r['reason'] in (3, 4, 5, 6):
        return 'not finished: ' + REASONS[r['reason']] + ' - run the test again', found
    if busy:
        found.append('the meter was busy for %.1f s during the test, so seconds can have passed unseen: run the test '
                     'again with the meter left alone' % (r['max_gap'] * 0.01002))
    k = seconds_per_step(r)
    if busy and not (r['reason'] == 1 and not r['n']):
        head = 'no verdict: the meter was busy during the test - run the test again'
    elif r['reason'] == 1 and not r['n']:
        head = 'FAULT: the clock chip did not count (stopped, or more than 5 times slow)'
    elif k is None:
        head = 'no second was timed'
    else:
        pct = (k - 1.0) * 100.0
        if abs(pct) <= NORMAL_PCT:
            head = 'normal: %.4f s per chip second (%+.2f %%, within the %.0f %% the meter can tell)' % (k, pct, NORMAL_PCT)
        else:
            head = 'FAULT: the clock chip runs %s (%.3f s per chip second)' % (_how_far(k), k)
        if r['reason'] == 1:
            head += '; then it stopped counting'
    if r['wrong'] and not busy:
        found.append('the clock chip skipped or repeated a second %d time(s)' % r['wrong'])
    if r['mismatch']:
        found.append('%d register(s) read differently twice in a row (faulty readings)' % r['mismatch'])
    if r['invalid']:
        found.append('%d register(s) held a value outside its range (faulty readings)' % r['invalid'])
    if r['dc']:
        found.append('the clock chip has flagged a low supply since its last power-up or clock setting (its backup '
                     'cell CR1220 or the supply was low)')
    return head, found


def _how_far(k):
    """'4.0 times slow', '3.5 % fast' and the like for k run-clock seconds per chip second."""
    if k >= 1.5:
        return '%.1f times slow' % k
    if k <= 1 / 1.5:
        return '%.1f times fast' % (1 / k)
    return '%.1f %% %s' % (abs(k - 1.0) * 100.0, 'slow' if k > 1 else 'fast')


def _reg_text(r):
    out = []
    for name, v in zip(REG_NAMES, r['regs']):
        out.append('%s %02X' % (name, v))
    return ', '.join(out)


def log_lines(r, samples, ck_names=None):
    """The clock test's part of the log file as lines."""
    out = []
    w = out.append
    head, found = verdict(r)
    w('verdict      %s' % head)
    for f in found:
        w('             %s' % f)
    w('end          %s' % REASONS.get(r['reason'], 'reason %d' % r['reason']))
    w('steps        %d timed, %d not the next second, %d longer than 1.5 s' % (r['n'], r['wrong'], r['long']))
    k = seconds_per_step(r)
    w('meter        %s' % ('%.5f run-clock seconds per chip second' % k if k else '-'))
    a = app_rate(samples)
    w('program      %s' % ('%.3f chip seconds per computer second (counted by the program, about 1 s of '
                           'uncertainty over the run)' % a if a else '-'))
    w('run clock    %d Hz used (%s)' % (r['hz'], (ck_names or {}).get(r['ck_status'], 'status %d' % r['ck_status'])))
    w('intervals    shortest %d ms, longest %d ms; largest meter busy gap %d ms' %
      (r['min_ms'], r['max_ms'], round(r['max_gap'] * 10.02)))
    w('registers    %s (BCD as read at the start); %d read twice differently, %d out of range; low-supply flag %d' %
      (_reg_text(r), r['mismatch'], r['invalid'], r['dc']))
    for i in range(0, len(r['intervals']), 10):
        w('ms %2d..%2d    %s' % (i + 1, min(i + 10, len(r['intervals'])),
                                ' '.join('%5d' % v for v in r['intervals'][i:i + 10])))
    return out

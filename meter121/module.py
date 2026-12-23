"""Our firmware of the BLE112 module (ble-module): its state and settings characteristics, the meter's answers for
the module (key codes 0xB3, 0xBC, 0xBD; STATUS 120 and 125 of page Ld) and the checks of a module firmware file.

The meter side is firmware F-1.51 built with BLE_BAUD_PROBE = 1 (ble/blewrite.s bb_speed, ble/commands.s 0xBD); the
release build answers no 0xBD, and the program then offers neither a speed change nor a firmware install.
"""
import struct

OWN_SETTINGS = 'a1210003-5f2e-4b0a-9d61-7c3a86e2f410'   # power, speed, name (ble-module src/att.c H_SETTINGS)

FOLLOW_CODE = 0xBD                      # key code: does this meter follow the module's settings and write its firmware
BDUMP_CODE = 0xB3                       # key code: the module's flash to 0:BLE112.BIN (the backup)
BFULL_CODE = 0xBC                       # key code: pages 0..62 of the module from 0:BLEF.BIN
FOLLOW_MIN = (1, 5, 1)                  # the first meter firmware that knows 0xBD (older ones take it as a remote key)
KIND_MODULE = 2                         # page Ld START kind: 0:BLEF.BIN (BLE_BAUD_PROBE = 1 only; not the update
                                        # mode's KIND_BOOTLOADER, which has the same number on another link state)
BACKUP_NAME = 'BLE112.BIN'
IMAGE_NAME = 'BLEF.BIN'
STATUS_BD = 120                         # low byte the read-out result, high byte the run counter (bd_runs)
STATUS_BW = 125                         # low byte the write result, high byte the pages (bw_page)
BD_DONE = 1
BW_DONE = (32, 34)                      # written and read back equal; already equal
FLASH = 0x20000
P62, P63 = 0x1F000, 0x1F800
REC, SLOTS = 36, 56
MARK = bytes([0x5A, 0xA5, 0xC3, 0x3C])
NAME_MAX = 18
POWER_AUTO = 0xFF
SPEEDS = (19200, 115200)                # the settings byte is the index
ATT_ERRORS = {0x0D: 'the settings have a wrong length', 0x80: 'a value is out of its range'}

ERRORS = ('waits that ran out', 'radio program restarts', 'radio task errors', 'radio errors', 'impossible frames',
          'wrong control frames', 'wrong L2CAP frames', 'framing errors from the meter', 'bytes lost: buffer full',
          'bytes from the meter with no phone', 'bytes for the meter dropped after 5 s', 'failed settings writes')
# Bluetooth Core error codes (Vol 1 Part F) as the module reports the end of the last link (ble-module src/link.c)
END_REASONS = {0: 'none yet', 0x08: 'connection timeout', 0x13: 'ended by the phone or computer',
               0x16: 'ended by the module', 0x1F: 'radio fault', 0x28: 'instant passed', 0x3E: 'never connected'}
BD_TEXT = {0: 'never run', 1: 'backup written', 2: 'not a CC2540', 3: 'debug locked', 4: 'card error',
           5: 'no answer from the module (are its debug wires fitted?)', 6: 'refused (Bluetooth off or page Ld shown)',
           7: 'unknown flash size', 8: 'refused: a write marker (BLEF.RUN or BLEW.RUN) is on the card'}
BW_TEXT = {1: 'done', 2: 'not a CC2540', 3: 'debug locked', 4: 'card error', 5: 'no answer', 6: 'refused',
           14: 'battery too low', 19: 'erase failed', 20: 'erase stopped', 21: 'write failed', 22: 'write stopped',
           24: 'read back differs', 25: 'not read back', 26: 'flash busy', 27: 'BLE112.BIN missing or wrong on the card',
           29: 'page 63 of the file is not that of this module', 30: 'a page read back differs',
           31: 'BLEF.BIN missing or not 131072 bytes', 32: 'written and read back equal', 34: 'already equal',
           35: 'the module is locked', 36: 'page 63 refused', 37: 'both write markers on the card', 38: 'address check'}
STOPPED_AFTER_ERASE = set(range(19, 26)) | {30}
RECOVERY = ('The write stopped after the module was erased, so its Bluetooth stays off.  The meter repeats the write '
            'only when it starts from a reset: take the batteries out and put them back.  BLEF.BIN, BLEF.RUN and '
            'BLE112.BIN must stay on the card (no BLEW.RUN).  If the module does not come back with the written image, '
            'copy your backup onto the card with a card reader as BLEF.BIN, keep BLE112.BIN and BLEF.RUN there, and '
            'take the batteries out and in again.')
NOT_RUN = 'the meter did not run the step, or it restarted in between; read the module page again'


class ModuleError(ValueError):                    # the page server reports ValueError to the page
    pass


def crc16(data):
    """CRC-16 (poly 0x1021, init 0xFFFF), as ble-module src/flash.c and tools/mkimage.py."""
    crc = 0xFFFF
    for b in data:
        crc ^= b << 8
        for _ in range(8):
            crc = (crc << 1 ^ 0x1021 if crc & 0x8000 else crc << 1) & 0xFFFF
    return crc


def parse_state(raw):
    """The state characteristic (ble-module src/att.c load_state, format 2) as a dict; ModuleError when it is not that."""
    b = bytes(raw or b'')
    if len(b) < 8 or b[0] != 2 or len(b) < 8 + 2 * b[7] + 6:
        raise ModuleError('the module state is not format 2 (%d bytes)' % len(b))
    n = b[7]
    counts = list(struct.unpack_from('<%dH' % n, b, 8))
    version = b[8 + 2 * n:8 + 2 * n + 6].decode('ascii', 'replace')
    rssi = None if b[4] == 0x80 else b[4] - 103
    return {'reset': b[1], 'end': b[2], 'end_text': END_REASONS.get(b[2], 'code 0x%02X' % b[2]), 'power': b[3],
            'rssi': rssi, 'uart_fault': b[5], 'speed': SPEEDS[b[6]] if b[6] < len(SPEEDS) else None,
            'counters': [{'name': ERRORS[i] if i < len(ERRORS) else 'counter %d' % i, 'count': c}
                         for i, c in enumerate(counts)], 'version': version}


def check_name(name):
    """The name as bytes: 1 to NAME_MAX printable ASCII characters; ModuleError otherwise."""
    if not isinstance(name, str) or not 1 <= len(name) <= NAME_MAX or any(not 0x20 <= ord(c) < 0x7F for c in name):
        raise ModuleError('the name must be 1 to %d printable ASCII characters' % NAME_MAX)
    return name.encode('ascii')


def encode_settings(power, speed, name):
    """The bytes written to OWN_SETTINGS: power (0..15, or 'auto'), speed index, name."""
    if power == 'auto':
        p = POWER_AUTO
    elif isinstance(power, int) and not isinstance(power, bool) and 0 <= power <= 15:
        p = power
    else:
        raise ModuleError('the transmit power must be 0 to 15 or auto')
    if speed not in SPEEDS:
        raise ModuleError('the speed must be 19200 or 115200')
    return bytes([p, SPEEDS.index(speed)]) + check_name(name)


def decode_settings(raw):
    b = bytes(raw or b'')
    if len(b) < 3 or not 1 <= len(b) - 2 <= NAME_MAX or b[1] >= len(SPEEDS) or not (b[0] <= 15 or b[0] == POWER_AUTO):
        raise ModuleError('the module settings are not readable (%d bytes)' % len(b))
    return {'power': 'auto' if b[0] == POWER_AUTO else b[0], 'speed': SPEEDS[b[1]],
            'name': b[2:].decode('ascii', 'replace')}


def record_good(rec):
    """1 + speed index of a good settings record (ble-module src/flash.c record_good), 0 when it is not good."""
    if len(rec) != REC or rec[0] != 24 or rec[1] != 1 or rec[32:36] != MARK:
        return 0
    if crc16(rec[:28]) != rec[28] | rec[29] << 8:
        return 0
    if not (rec[4] <= 15 or rec[4] == POWER_AUTO) or rec[5] > 1 or not 1 <= rec[6] <= NAME_MAX:
        return 0
    return rec[5] + 1


def is_our_image(data):
    """An image of our module firmware: the mark of the first record and a good settings record in page 62."""
    if len(data) != FLASH or data[P62 + 32:P62 + 36] != MARK:
        return False
    return any(record_good(data[P62 + k * REC:P62 + (k + 1) * REC]) for k in range(SLOTS))


def install_check(data, backup):
    """(kind, bytes to send) when the meter is to write `data` over the module whose fresh read-out is `backup`:
    kind 'image' for our firmware, 'restore' for a backup of this module; ModuleError with the reason otherwise.  The
    meter writes pages 0..62 only and refuses a file whose page 63 is not the module's (blewrite.s bwf_core, result
    29).  Page 63 holds the module's own address and lock bits: an image of ours made by tools/mkimage.py leaves it
    0xFF, so the backup's page 63 is put into the bytes sent; any other file must hold this module's page 63 already
    (a backup of its original or of an earlier firmware)."""
    data, backup = bytes(data), bytes(backup)
    if len(data) != FLASH:
        raise ModuleError('the file has %d bytes; a module firmware file has %d' % (len(data), FLASH))
    if len(backup) != FLASH:
        raise ModuleError('the backup of this module has %d bytes, not %d' % (len(backup), FLASH))
    ours = is_our_image(data)
    if ours and data[P63:] == b'\xFF' * (FLASH - P63):
        return 'image', data[:P63] + backup[P63:]
    if data[P63:] != backup[P63:]:
        raise ModuleError('page 63 of the file is not that of this module (its address and lock bits): the meter '
                          'would refuse it')
    return ('image' if ours else 'restore'), data


def status_parts(value):
    """(run counter, result) of a STATUS 120 / 125 value."""
    return (value >> 8) & 0xFF, value & 0xFF


def ran(before, after):
    """True when the run counter of STATUS 120 moved on by exactly one."""
    return status_parts(after)[0] == (status_parts(before)[0] + 1) & 0xFF

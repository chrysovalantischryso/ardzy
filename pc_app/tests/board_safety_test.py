"""The board's safety fixes, checked on this PC (no board needed; nothing is sent to a board):
  web service   reading registers only with POST and only a few at a time; a browser that reached the board by
                another web site's name is refused (DNS rebinding); every request gets an answer, also when
                something unexpected goes wrong
  data logger   a log cut off by a power cut still lists, and every other log with it
  ardzy-config  no line breaks or other control characters in a setting; addresses checked
  ardzy         no register access in the FPGA's address windows while it has no design; the pin-control
                registers are marked as gone before the FPGA is reprogrammed; a deleted project's FPGA image goes too
  hwapi         the S9's table of free MIO pins is not used on another board (EBAZ4205)
  real_board    the real-board tests ask first, and put the radio settings back after a run that was stopped
    python tests/board_safety_test.py"""
import http.client, importlib, importlib.machinery, importlib.util, io, json, os, socket, sys, tempfile, threading, \
    types
from contextlib import redirect_stderr, redirect_stdout

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.normpath(os.path.join(HERE, '..', '..'))
WEB = os.path.join(ROOT, 'board', 'opt', 'ardzy', 'web')
LIB = os.path.join(ROOT, 'board', 'usr', 'lib', 'python3', 'dist-packages')
ok = fail = 0


def check(name, cond, extra=''):
    global ok, fail
    ok, fail = (ok + 1, fail) if cond else (ok, fail + 1)
    print('%s %s %s' % ('ok  ' if cond else 'FAIL', name, '' if cond else extra), flush=True)


def load_script(name, path):
    """A board script without .py (ardzy, ardzy-config) as a module."""
    loader = importlib.machinery.SourceFileLoader(name, path)
    spec = importlib.util.spec_from_loader(name, loader)
    mod = importlib.util.module_from_spec(spec)
    loader.exec_module(mod)
    return mod


def exits(fn, *a):
    """The message of the SystemExit fn raises (or what it printed to stderr before it), or None."""
    err = io.StringIO()
    try:
        with redirect_stdout(io.StringIO()), redirect_stderr(err):
            fn(*a)
    except SystemExit as e:
        return e.code if isinstance(e.code, str) else err.getvalue() or str(e.code)
    return None


# ================================================================== web service (hardware modules are stand-ins)
sys.path.insert(0, LIB)
sys.path.insert(0, WEB)
for name in ('hwapi', 'iotools', 'sysinfo', 'datalog', 'ila'):
    sys.modules[name] = types.ModuleType(name)
import ardzyweb  # noqa: E402

calls = []
ardzyweb.ardzy = lambda *a: (calls.append(a), {'ok': True, 'out': ' '.join(a)})[1]
ardzyweb.PROJ = tempfile.mkdtemp(prefix='proj_')
ardzyweb.HW_POST['/api/test/zero'] = lambda q: 1 / 0
srv = ardzyweb.Server4(('127.0.0.1', 0), ardzyweb.Handler)
PORT = srv.server_address[1]
threading.Thread(target=srv.serve_forever, daemon=True).start()
ardzyweb.traceback.print_exc = lambda *a, **k: None   # (the board logs them; here they are expected)
BROWSER = {'User-Agent': 'Mozilla/5.0 (Windows NT 10.0) Chrome/131', 'Sec-Fetch-Site': 'same-origin',
           'Sec-Fetch-Mode': 'cors'}
ME = socket.gethostname().lower()


def req(method, path, headers=None):
    c = http.client.HTTPConnection('127.0.0.1', PORT, timeout=5)
    try:
        c.putrequest(method, path, skip_host=True)
        h = dict({'Host': '127.0.0.1:%d' % PORT}, **(headers or {}))
        for k, v in h.items():
            c.putheader(k, v)
        c.endheaders()
        r = c.getresponse()
        data = r.read()
    except (ConnectionError, http.client.HTTPException, socket.timeout) as e:
        return 'DROPPED', type(e).__name__
    try:
        data = json.loads(data)
    except ValueError:
        data = data.decode(errors='replace')
    return r.status, data


st, body = req('GET', '/api/peek?a=0x43c00000&n=1')
check('peek by GET is refused (an <img> on any web page could send it)', st == 405 and not calls, (st, body))
st, body = req('POST', '/api/peek?a=0xF8000530&n=4')
check('peek by POST reads', st == 200 and calls[-1:] == [('peek', '0xF8000530', '4')], (st, calls))
for n in ('0', '257', 'abc', '-1'):
    st, body = req('POST', '/api/peek?a=0xF8000000&n=' + n)
    check('peek n=%s refused' % n, st == 400, (st, body))

st, body = req('POST', '/api/stop', dict(BROWSER, Host='evil.example', Origin='http://evil.example'))
check('DNS rebinding: a site whose name points at the board is refused', st == 403 and 'evil.example' in body['out'],
      (st, body))
st, body = req('GET', '/', dict(BROWSER, Host='ardzy.evil.example'))
check('... also for the page itself, with a short message in HTML', st == 403 and '.local' in body, (st, body))
st, body = req('GET', '/api/term/read', dict(BROWSER, Host='evil.example'))
check('... and for reads (the terminal)', st == 403, (st, body))
for host in ('127.0.0.1:%d' % PORT, '[fe80::1]:80', ME, ME + '.local', ME.upper() + '.LOCAL:80', 'localhost'):
    calls.clear()
    st, body = req('POST', '/api/stop', dict(BROWSER, Host=host))
    check('a browser that came by an own name passes: %s' % host, st == 200 and calls == [('stop',)], (st, body))
st, body = req('POST', '/api/stop', {'Host': 'some.other.name'})
check('the app (no browser headers) passes by any name', st == 200, (st, body))

st, body = req('POST', '/api/test/zero')
check('a hardware call that fails oddly answers with its message', st == 200 and body['ok'] is False and
      'ZeroDivisionError' in body['out'], (st, body))
ardzyweb.status = lambda: {}['missing']
st, body = req('GET', '/api/status')
check('any other error still gets an answer (not a dropped connection)', st == 500 and 'KeyError' in body['out'],
      (st, body))
st, body = req('GET', '/api/bench/download?mb=abc')
check('speed test with mb=abc answers 400', st == 400, (st, body))

# ================================================================== data logger (the real module)
del sys.modules['datalog']
import datalog  # noqa: E402

datalog.LOG_DIR = tempfile.mkdtemp(prefix='logs_')
open(os.path.join(datalog.LOG_DIR, 'good.jsonl'), 'w').write('{"t": 1}\n{"t": 2}\n')
open(os.path.join(datalog.LOG_DIR, 'cut.jsonl'), 'w').write('{"t": 10, "a": 1}\n{"t": 11, "a": 2}\n{"t": 12, "a"')
try:
    got = {x['name']: x for x in datalog.logs()}
except Exception as e:
    got = {'error': str(e)}
check('a log cut off by a power cut does not hide the others', set(got) == {'good', 'cut'}, got)
check('... and shows its first and last good time', got.get('cut', {}).get('start') == 10 and
      got.get('cut', {}).get('end') == 11, got.get('cut'))
csv = datalog.to_csv('cut')
check('its CSV skips the damaged line', csv.count('\n') == 3 and ',a' in csv.splitlines()[0], repr(csv))
check('a cut-off log is noticed before more is written to it', not datalog.ends_with_newline(
    os.path.join(datalog.LOG_DIR, 'cut.jsonl')) and datalog.ends_with_newline(os.path.join(datalog.LOG_DIR, 'good.jsonl')))

# ================================================================== ardzy-config
cfg = load_script('ardzy_config', os.path.join(ROOT, 'board', 'usr', 'local', 'sbin', 'ardzy-config'))
good = {'hostname': 'ardzy', 'network': 'Static', 'address': '192.168.1.50/24', 'gateway': '192.168.1.1',
        'dns': '1.1.1.1, 8.8.8.8', 'timezone': 'Europe/Athens', 'ssh': 'off', 'at_boot': 'pin-control',
        'password': 'pa ss:word'}
for k, v in good.items():
    check('setting %s = %r accepted' % (k, v), cfg.problem(k, v) is None, cfg.problem(k, v))
check('an address without its prefix is accepted as before', cfg.problem('address', '192.168.1.50') is None)
for k, v in (('address', '10.0.0.5/24\nDNS=6.6.6.6'), ('dns', '1.1.1.1\n[Network]'), ('password', 'x\nroot2:y'),
             ('timezone', 'UTC\npassword = x'), ('address', '192.168.1.500/24'), ('gateway', 'router'),
             ('network', 'dhcp'), ('ssh', 'maybe'), ('at_boot', '../x'), ('hostname', 'bad_name')):
    check('setting %s = %r refused' % (k, v), cfg.problem(k, v) is not None)
t = cfg.network_text({'network': 'static', 'address': '10.0.0.5/24', 'gateway': 'x', 'dns': '1.1.1.1 bad'})
check('network file: only good values go in', 'Address=10.0.0.5/24' in t and 'DNS=1.1.1.1' in t and
      'Gateway' not in t and 'bad' not in t, t)
with redirect_stdout(io.StringIO()):
    t = cfg.network_text({'network': 'static', 'address': 'garbage'})
check('network file: a bad address in ardzy.txt gives DHCP (the board stays reachable)', 'DHCP=yes' in t, t)
tmp = tempfile.mkdtemp(prefix='cfg_')
cfg.CONF, cfg.STATE = os.path.join(tmp, 'ardzy.txt'), tmp
cfg.write_conf(dict(cfg.DEFAULTS))
before = open(cfg.CONF).read()
sys.argv = ['ardzy-config', 'set', 'hostname=fine', 'dns=1.1.1.1\nhostname = evil']
msg = exits(cfg.main)
check('"set" with a line break stops before anything is written', msg and msg.startswith('dns:') and
      open(cfg.CONF).read() == before, msg)

# ================================================================== the ardzy command
ardzy = load_script('ardzy_cli', os.path.join(ROOT, 'board', 'usr', 'local', 'bin', 'ardzy'))
tmp = tempfile.mkdtemp(prefix='ardzy_')
ardzy.STATE, ardzy.PROJ, ardzy.FW_DIR = os.path.join(tmp, 'state'), os.path.join(tmp, 'proj'), os.path.join(tmp, 'fw')
ardzy.FPGA = os.path.join(tmp, 'fpga0')
for d in (ardzy.STATE, ardzy.PROJ, ardzy.FW_DIR, ardzy.FPGA):
    os.makedirs(d)
ardzy.os.sync = lambda: None                         # (not on Windows)
msg = exits(ardzy.check_address, 0x43C00000)
check('no register access in the FPGA window while it has no design', msg and 'no design' in msg, msg)
check('... the second window too', exits(ardzy.check_address, 0x83C00000) is not None)
check('... nor a range that runs into it', exits(ardzy.check_address, 0x3FFFFFF0, 8) is not None)
check('the chip\'s own registers stay readable', exits(ardzy.check_address, 0xF8000530) is None)
check('an address past 32 bits is refused', exits(ardzy.check_address, 0xFFFFFFFC, 2) is not None)
open(os.path.join(ardzy.FPGA, 'state'), 'w').write('operating\n')
check('with a design in the FPGA its window is open', exits(ardzy.check_address, 0x43C00000) is None)
check('a bad number gives a message', 'not a number' in (exits(ardzy.cmd_peek, ['0xZZ']) or ''))
check('peek count is limited', exits(ardzy.cmd_peek, ['0xF8000000', '99999']) is not None)

ardzy.time.sleep = lambda s: None
ardzy.write_state('fpga_design', 'ardzy_io')
ardzy.write_state('current', 'ardzy_io')
ardzy.fpga_change_starts()
check('before reprogramming, the pin-control registers are marked as gone',
      ardzy.read(os.path.join(ardzy.STATE, 'fpga_design')) == 'none')
# hwapi.io_ready() goes by fpga_design, and only without that file by "current": "none" must win
del sys.modules['hwapi']
hwapi = importlib.import_module('hwapi')
real_read = hwapi.read
hwapi.read = lambda p, d='': ('operating' if p.endswith('fpga0/state') else
                              real_read(p.replace(hwapi.STATE, ardzy.STATE), d))
check('... and the I/O view, the logger and the web service see that', hwapi.io_ready() is False)
ardzy.write_state('fpga_design', 'ardzy_io')
check('(with the pin-control design in, they do read)', hwapi.io_ready() is True)
hwapi.read = real_read

os.makedirs(os.path.join(ardzy.PROJ, 'old'))
open(os.path.join(ardzy.FW_DIR, 'old.bin'), 'wb').write(b'x' * 100)
exits(ardzy.cmd_delete, ['old'])
check("a deleted project's FPGA image is removed too", not os.path.exists(os.path.join(ardzy.FW_DIR, 'old.bin')))

# ================================================================== hwapi on another board
check('S9: its free MIO pins as before', 32 in hwapi.MIO_OUT_OK and 51 in hwapi.MIO_IN_OK)
import ardzy_board  # noqa: E402

ardzy_board._cache.update(id='ebaz4205', profile=json.load(open(os.path.join(ROOT, 'boards', 'ebaz4205',
                                                                          'board.json'))))
del sys.modules['hwapi']
hwapi = importlib.import_module('hwapi')
check('EBAZ4205: no MIO pin is offered as an output (MIO 32 is its button S3)',
      not hwapi.MIO_OUT_OK and not hwapi.MIO_IN_OK)
check('EBAZ4205: its buttons are named', hwapi.MIO_FUNC.get(20, ('',))[0] == 'Button S2' and
      hwapi.MIO_FUNC.get(32, ('',))[0] == 'Button S3', hwapi.MIO_FUNC)
try:
    hwapi.mio_set('32', '1')
    msg = None
except ValueError as e:
    msg = str(e)
check('EBAZ4205: changing an MIO pin is refused with a reason', msg and 'only on the Antminer S9' in msg, msg)

# ================================================================== real_board (the real-board tests' guard)
import real_board  # noqa: E402

real_board.BACKUP_DIR = tempfile.mkdtemp(prefix='keep_')
stdin = sys.stdin
sys.stdin = io.StringIO('')                          # no one to answer (CI, a script)
sys.argv = ['radio_service_test.py']
check('a real-board test with no one to answer and no board named stops',
      'not started' in (exits(real_board.confirm, 'ardzy.local', False, 'transmits') or ''))
check('... and runs when the board is named', exits(real_board.confirm, 'ardzy.local', True, 'transmits') is None)
sys.argv = ['radio_service_test.py', '--yes']
check('... or with --yes', exits(real_board.confirm, 'ardzy.local', False, 'transmits') is None)
sys.stdin = stdin

board = {'radio.json': b'{"station": "mine"}'}
put = lambda d: board.__setitem__('radio.json', d)     # noqa: E731
k1 = real_board.KeepFile(lambda: board.get('radio.json'), put, 'ardzy.local', 'p', 'radio.json')
board['radio.json'] = b'{"on": true, "test": 1}'      # the test changes it, then is killed (no restore)
with redirect_stdout(io.StringIO()) as said:
    k2 = real_board.KeepFile(lambda: board.get('radio.json'), put, 'ardzy.local', 'p', 'radio.json')
check('the next run puts back the settings a killed run left', board['radio.json'] == b'{"station": "mine"}' and
      k2.data == b'{"station": "mine"}' and 'back on the board' in said.getvalue(), board)
board['radio.json'] = b'changed again'
k2.restore()
check('... and at its end the settings are back and the copy is gone', board['radio.json'] == b'{"station": "mine"}'
      and not os.listdir(real_board.BACKUP_DIR))
k1.data = k2.data = None                             # (nothing more to put back when this test ends)

print('RESULT: %d of %d ok' % (ok, ok + fail))
sys.exit(1 if fail else 0)

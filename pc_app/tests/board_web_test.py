"""The board's web service (board/opt/ardzy/web/ardzyweb.py) on this PC, no board needed: the hardware modules are
stand-ins and the projects go to a temporary folder. Checks what keeps it safe: requests from other web sites are
refused, the terminal is opened and typed into only with POST, bad body sizes get an answer (no hang), and uploaded
zips are unpacked only inside the project and only when they are not too big.
    python tests/board_web_test.py"""
import http.client, io, json, os, socket, sys, tempfile, threading, types, zipfile

WEB = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', '..', 'board', 'opt', 'ardzy', 'web')
for name in ('hwapi', 'iotools', 'sysinfo', 'datalog', 'ila'):
    sys.modules[name] = types.ModuleType(name)


class FakeTerms:
    def http(self, method, path, q, body):
        return {'act': path.rsplit('/', 1)[-1], 'method': method, 'body': body.decode()}


sys.path.insert(0, WEB)
import ardzyweb  # noqa: E402

ardzyweb.TERMS = FakeTerms()
ardzyweb.PROJ = tempfile.mkdtemp(prefix='proj_')
srv = ardzyweb.Server4(('127.0.0.1', 0), ardzyweb.Handler)
PORT = srv.server_address[1]
threading.Thread(target=srv.serve_forever, daemon=True).start()
ok = fail = 0


def check(name, cond, extra=''):
    global ok, fail
    ok, fail = (ok + 1, fail) if cond else (ok, fail + 1)
    print('%s %s %s' % ('ok  ' if cond else 'FAIL', name, '' if cond else extra))


def req(method, path, body=None, headers=None):
    c = http.client.HTTPConnection('127.0.0.1', PORT, timeout=5)
    c.request(method, path, body=body, headers=headers or {})
    r = c.getresponse()
    data = r.read()
    try:
        data = json.loads(data)
    except ValueError:
        pass
    return r.status, data


def raw(lines):
    """A request with headers exactly as given (bad Content-Length values)."""
    s = socket.create_connection(('127.0.0.1', PORT), timeout=5)
    s.sendall(('\r\n'.join(lines) + '\r\n\r\n').encode())
    out = b''
    while True:
        try:
            b = s.recv(65536)
        except socket.timeout:
            return 'TIMEOUT'
        if not b:
            break
        out += b
    s.close()
    return out.split(b'\r\n', 1)[0].decode()


HOST = '127.0.0.1:%d' % PORT
# --- cross-site refusal
s, d = req('POST', '/api/term/open')
check('the app (no Origin) can open a terminal', s == 200 and d.get('act') == 'open', (s, d))
s, d = req('POST', '/api/term/open', headers={'Origin': 'http://evil.example'})
check('a page from another site is refused (403)', s == 403 and 'another web site' in d.get('out', ''), (s, d))
s, d = req('POST', '/api/term/open', headers={'Origin': 'null'})
check('Origin: null (sandboxed page / file) is refused', s == 403, (s, d))
s, d = req('POST', '/api/term/open', headers={'Origin': 'http://' + HOST})
check("the board's own page (same origin) passes", s == 200, (s, d))
s, d = req('POST', '/api/term/open', headers={'Origin': 'http://' + HOST.upper()})
check('same origin, other letter case, passes', s == 200, (s, d))
s, d = req('PUT', '/api/upload?p=x&f=a.txt', body=b'hi', headers={'Origin': 'https://evil.example'})
check('a cross-site upload is refused and writes nothing', s == 403 and not os.path.exists(os.path.join(ardzyweb.PROJ, 'x')), (s, d))
s, d = req('GET', '/api/file?p=x&f=y', headers={'Origin': 'http://evil.example'})
check('a cross-site GET with Origin is refused', s == 403, (s, d))
# --- terminal: only read/list as GET
s, d = req('GET', '/api/term/write?id=1&text=reboot')
check('GET /api/term/write is refused (405), nothing typed', s == 405, (s, d))
s, d = req('GET', '/api/term/open')
check('GET /api/term/open is refused (405)', s == 405, (s, d))
s, d = req('GET', '/api/term/read?id=1')
check('GET /api/term/read still works', s == 200 and d.get('act') == 'read', (s, d))
s, d = req('GET', '/api/term/list')
check('GET /api/term/list still works', s == 200 and d.get('act') == 'list', (s, d))
s, d = req('POST', '/api/term/write?id=1', body=b'ls\n')
check('POST /api/term/write passes the typed text', s == 200 and d.get('body') == 'ls\n', (s, d))
# --- body sizes
r = raw(['PUT /api/upload?p=x&f=a.txt HTTP/1.0', 'Content-Length: -5'])
check('negative Content-Length: 400, no hang', r.startswith('HTTP/1.0 400'), r)
r = raw(['PUT /api/upload?p=x&f=a.txt HTTP/1.0', 'Content-Length: abc'])
check('non-number Content-Length: 400, no dropped connection', r.startswith('HTTP/1.0 400'), r)
r = raw(['POST /api/config HTTP/1.0', 'Content-Length: -1'])
check('config with negative Content-Length: 400, no hang', r.startswith('HTTP/1.0 400'), r)
s, d = req('POST', '/api/config', body=b'[1, 2]')
check('config with a JSON list: a clear 400, not a dropped connection', s == 400 and 'object' in d.get('out', ''), (s, d))
r = raw(['PUT /api/bench/upload HTTP/1.0', 'Content-Length: zz'])
check('speed test upload with a bad length answers', r.startswith('HTTP/1.0 200'), r)
# --- uploads
s, d = req('PUT', '/api/upload?p=sk&f=main.py', body=b'print(1)\n')
check('a plain file upload works', s == 200 and d['ok'] and open(os.path.join(ardzyweb.PROJ, 'sk', 'main.py')).read() == 'print(1)\n', (s, d))
buf = io.BytesIO()
with zipfile.ZipFile(buf, 'w', zipfile.ZIP_DEFLATED) as z:
    z.writestr('sketch.ino', 'void setup(){}')
    z.writestr('libraries/TinyGPS++/TinyGPS++.h', '//')
    z.writestr('../escape.txt', 'no')
    z.writestr('a/../../escape2.txt', 'no')
s, d = req('PUT', '/api/upload?p=sk2&f=project.zip', body=buf.getvalue())
base = os.path.join(ardzyweb.PROJ, 'sk2')
check('a sketch zip unpacks with its library folders', s == 200 and d['ok'] and
      os.path.exists(os.path.join(base, 'libraries', 'TinyGPS++', 'TinyGPS++.h')), (s, d))
check('zip entries with .. are skipped', not os.path.exists(os.path.join(ardzyweb.PROJ, 'escape.txt')) and
      not os.path.exists(os.path.join(os.path.dirname(ardzyweb.PROJ), 'escape2.txt')) and '2 files' in d.get('out', ''), d)
s, d = req('PUT', '/api/upload?p=sk3&f=project.zip', body=b'PK not really a zip')
check('a broken zip gets a clear message (not a dropped connection)', s == 200 and not d['ok'] and 'not a usable zip' in d['out'], (s, d))
ardzyweb.ZIP_UNPACKED_MAX = 1000
buf = io.BytesIO()
with zipfile.ZipFile(buf, 'w', zipfile.ZIP_DEFLATED) as z:
    z.writestr('small.txt', 'x')
    z.writestr('big.bin', b'\0' * 5000)
s, d = req('PUT', '/api/upload?p=sk4&f=project.zip', body=buf.getvalue())
check('a zip that unpacks too big is refused, nothing written', s == 200 and not d['ok'] and 'unpack' in d['out'] and
      not os.path.exists(os.path.join(ardzyweb.PROJ, 'sk4', 'small.txt')), (s, d))
s, d = req('PUT', '/api/upload?p=..&f=x.txt', body=b'x')
check('project name ".." still refused', s == 400, (s, d))
print('\n%d ok, %d failed' % (ok, fail))
sys.exit(1 if fail else 0)

"""Starts the packed Ardzy.exe on Windows and uses it, without a board: its window, an FPGA build, Stop build.

    python .github/setup/test_packed_app.py pc_app/dist/Ardzy screen.png"""
import hashlib, json, os, re, shutil, subprocess, sys, tempfile, time, urllib.request

SRC, SHOT = os.path.abspath(sys.argv[1]), sys.argv[2]
VERSION = re.search(r"^APP_VERSION = '([^']+)'", open('pc_app/ardzy_app.py', encoding='utf-8').read(), re.M).group(1)
ok = fail = 0


def check(name, cond, extra=''):
    global ok, fail
    ok, fail = (ok + 1, fail) if cond else (ok, fail + 1)
    print('  %s %s' % ('ok   ' if cond else 'FAIL ', name), extra, flush=True)


def tools():
    out = subprocess.run(['tasklist'], capture_output=True, text=True, errors='replace').stdout.lower()
    return [n for n in ('yosys.exe', 'yosys-abc.exe', 'nextpnr') if n in out]


class App:
    def __init__(self, folder, port, *args):
        self.base, self.token, self.n = 'http://127.0.0.1:%d' % port, '', 0
        self.home = tempfile.mkdtemp(prefix='ardzy_set_')
        env = dict(os.environ, APPDATA=self.home, LOCALAPPDATA=self.home, ARDZY_PORT=str(port))
        self.p = subprocess.Popen([os.path.join(folder, 'Ardzy.exe')] + list(args), env=env,
                                  stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        self.html = ''
        for _ in range(120):
            try:
                self.html = self.get('/')
                break
            except OSError:
                time.sleep(0.5)
        self.token = (re.search(r'ARDZY_TOKEN = "(\w+)"', self.html) or [0, ''])[1]

    def get(self, path, data=None):
        r = urllib.request.Request(self.base + path, data=None if data is None else json.dumps(data).encode(),
                                   headers={'X-Ardzy-Token': self.token})
        s = urllib.request.urlopen(r, timeout=30).read().decode()
        return json.loads(s) if path.startswith('/api') else s

    def wait(self, limit):
        """Waits for the end of the job; returns the console lines."""
        lines, end = [], time.time() + limit
        while time.time() < end:
            e = self.get('/api/events?since=%d' % self.n)
            for x in e['events']:
                self.n = max(self.n, x.get('n', x.get('i', x.get('id', self.n))))
                lines.append(str(x.get('text', x)))
            if not e['busy']:
                break
            time.sleep(0.1)
        return lines

    def close(self):
        self.p.kill()
        self.p.wait()
        time.sleep(1)


def use(folder, port):
    print('folder: %s' % ascii(folder), flush=True)
    a = App(folder, port, '--serve')
    try:
        check('it starts as %s' % VERSION, '<title>Ardzy %s ' % VERSION in a.html and a.get('/api/app')['version'] == VERSION)
        ws = a.get('/api/app')['settings']['workspace']
        bit = os.path.join(ws, 'blink', 'blink.bit')
        check('the example projects are there', os.path.exists(os.path.join(ws, 'blink', 'top.v')), ascii(ws))
        a.wait(5)
        t = time.time()
        r = a.get('/api/build', {'project': 'blink'})
        time.sleep(0.5)
        lines = a.wait(300)
        done = [x for x in lines if 'FPGA build done' in x]
        check('Build FPGA makes blink.bit (%.0f s)' % (time.time() - t), r['ok'] and done and os.path.getmtime(bit) > t, '' if done else ascii(lines[-6:]))
        before = hashlib.sha256(open(bit, 'rb').read()).hexdigest()
        print('       blink.bit %s' % before[:16])
        a.get('/api/build', {'project': 'blink'})
        t = time.time()
        while 'nextpnr' not in tools() and time.time() - t < 120:
            time.sleep(0.1)
        seen = tools()
        r, t = a.get('/api/build/stop', {}), time.time()
        a.wait(30)
        t = time.time() - t
        time.sleep(1)
        check('Stop build ends it (%.1f s) and leaves no tool running' % t, r['ok'] and 'nextpnr' in seen and not tools() and t < 5, (seen, tools()))
        check('the last good .bit stays', hashlib.sha256(open(bit, 'rb').read()).hexdigest() == before)
        a.get('/api/build', {'project': 'blink'})
        t = time.time()
        while not tools() and time.time() - t < 60:
            time.sleep(0.1)
        seen = tools()
        a.close()
        check('closing Ardzy during a build ends the tools too', seen and not tools(), (seen, tools()))
    finally:
        a.close()


def window():
    from PIL import ImageGrab
    a = App(SRC, 8761)
    try:
        title = ''
        for _ in range(60):
            out = subprocess.run(['powershell', '-NoProfile', '-Command',
                                  '(Get-Process Ardzy -ErrorAction SilentlyContinue).MainWindowTitle'], capture_output=True, text=True).stdout
            title = ' '.join(out.split())
            if title:
                break
            time.sleep(0.5)
        time.sleep(12)
        ImageGrab.grab().save(SHOT)
        check('its window opens and stays', title.startswith('Ardzy %s' % VERSION) and a.p.poll() is None, ascii(title))
    finally:
        a.close()


use(SRC, 8762)
other = os.path.join(tempfile.mkdtemp(prefix='ardzy_'), 'Zo\u00eb \u00dcnal', 'Ardzy')
shutil.copytree(SRC, other)
use(other, 8763)
window()
print('%d ok, %d failed' % (ok, fail))
sys.exit(1 if fail else 0)

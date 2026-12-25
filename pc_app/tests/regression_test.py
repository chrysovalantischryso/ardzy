"""Bugs that were found and fixed once, so they do not come back. No board needed: the PC app, the installer, the
simulator and the board's own scripts run with stand-ins in a temporary folder.
    python tests/regression_test.py"""
import glob, http.client, importlib.machinery, importlib.util, json, os, re, shutil, subprocess, sys, tempfile, threading
import time, types, zipfile

HERE = os.path.dirname(os.path.abspath(__file__))
APP = os.path.normpath(os.path.join(HERE, '..'))
REPO = os.path.dirname(APP)
BASE = tempfile.mkdtemp(prefix='ardzy_regr_')
for k in ('APPDATA', 'LOCALAPPDATA', 'HOME', 'USERPROFILE'):         # (never this PC's own Ardzy settings)
    os.environ[k] = os.path.join(BASE, 'home')
os.makedirs(os.path.join(BASE, 'home'))
sys.dont_write_bytecode = True
sys.path[:0] = [APP, os.path.join(APP, 'installer'), os.path.join(REPO, 'arduino'),
                os.path.join(REPO, 'board', 'usr', 'lib', 'python3', 'dist-packages')]

ok = fail = 0


def check(name, cond, extra=''):
    global ok, fail
    ok, fail = (ok + 1, fail) if cond else (ok, fail + 1)
    print('%s %s %s' % ('ok  ' if cond else 'FAIL', name, '' if cond else ascii(extra)), flush=True)


def write(path, text):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, 'w', encoding='utf-8', newline='\n') as f:
        f.write(text)
    return path


def read(path):
    with open(path, encoding='utf-8') as f:
        return f.read()


def error(fn, *a, **k):
    """The error fn raises, or None."""
    try:
        fn(*a, **k)
    except (Exception, SystemExit) as e:
        return e


def finishes(fn, seconds=5):
    t = threading.Thread(target=fn, daemon=True)
    t.start()
    t.join(seconds)
    return not t.is_alive()


def script(name, path):
    """A program of the board (without .py) as a module."""
    loader = importlib.machinery.SourceFileLoader(name, os.path.join(REPO, *path.split('/')))
    m = importlib.util.module_from_spec(importlib.util.spec_from_loader(name, loader))
    loader.exec_module(m)
    return m


def test_versions():
    import versions
    ws = os.path.join(BASE, 'ws')
    p = os.path.join(ws, 'demo')
    main = write(os.path.join(p, 'main.py'), 'number 0\n')
    st = versions.Store(ws, 'demo', p)
    first = st.save('first', auto=True)['id']
    for i in range(1, versions.KEEP_AUTO):
        write(main, 'number %d\n' % i)
        st.save('v', auto=True)
    write(main, 'newest work\n')
    write(os.path.join(p, 'extra.txt'), 'only now\n')
    e = error(st.restore, first)
    check('versions: going back to the oldest automatic version', e is None and read(main) == 'number 0\n', e)
    check('versions: the version gone back to is still there', any(v['id'] == first for v in st.load()))
    check('versions: the work before going back is saved', error(st.restore, st.load()[-1]['id']) is None
          and read(main) == 'newest work\n' and read(os.path.join(p, 'extra.txt')) == 'only now\n')
    old = st.load()[0]
    os.remove(st._obj(old['files']['main.py']))
    e = error(st.restore, old['id'])
    check('versions: a damaged version changes nothing', isinstance(e, ValueError) and read(main) == 'newest work\n'
          and sorted(os.listdir(p)) == ['extra.txt', 'main.py'], (e, os.listdir(p)))


def test_installer():
    import setup_app as s
    f = os.path.join(BASE, 'Programs', 'Ardzy')
    write(os.path.join(f, s.MARKER), '{}')
    write(os.path.join(f, 'Ardzy.exe'), 'old app')
    payload, s.PAYLOAD = s.PAYLOAD, os.path.join(BASE, 'payload.zip')
    with zipfile.ZipFile(s.PAYLOAD, 'w') as z:
        z.writestr('Ardzy.exe', 'new app')
    held, tries, real = [True], [], os.rename

    def rename(a, b):
        if a.endswith('.setup-new'):
            tries.append(a)
            if held[0] or len(tries) < 3:
                raise PermissionError(13, 'Access is denied', a)
        return real(a, b)
    names = ('app_running', 'make_shortcut', 'register', 'start_menu_link', 'desktop_link')
    before = {n: getattr(s, n) for n in names}
    s.app_running = lambda *a, **k: False
    s.make_shortcut = s.register = lambda *a, **k: None
    s.start_menu_link = s.desktop_link = lambda: os.path.join(BASE, 'no.lnk')
    patient = getattr(s, 'rename_patiently', None)
    if patient:
        patient.__defaults__ = (1,)
    os.rename = rename
    try:
        e = error(s.install, f, False, False)
        check('installer: the last step fails: the older app is put back', e is not None
              and os.path.isfile(os.path.join(f, 'Ardzy.exe')) and read(os.path.join(f, 'Ardzy.exe')) == 'old app',
              (e, os.listdir(os.path.dirname(f))))
        check('installer: nothing left next to it', os.listdir(os.path.dirname(f)) == ['Ardzy'], os.listdir(os.path.dirname(f)))
        held[0] = False
        tries.clear()
        e = error(s.install, f, False, False)
        check('installer: files held for a moment: tried again', e is None and read(os.path.join(f, 'Ardzy.exe')) == 'new app', e)
    finally:
        os.rename, s.PAYLOAD = real, payload
        for n, v in before.items():
            setattr(s, n, v)


def test_card_settings():
    import sdflash
    c = script('ardzy_config', 'board/usr/local/sbin/ardzy-config')
    c.CONF = os.path.join(BASE, 'ardzy.txt')
    for pw in ('My#Pass1', '#secret', 'a=b # c', 'κωδικός'):
        write(c.CONF, sdflash.settings_text({'hostname': 'bench', 'password': pw, 'network': 'auto'}))
        v = c.read_conf()
        check('card settings: password %s' % ascii(pw), v['password'] == pw and v['hostname'] == 'bench', v)
    write(c.CONF, '# hostname = wrong\n#password = wrong\nhostname = lab   # my board\nssh=off\n')
    v = c.read_conf()
    check('card settings: comments still work', (v['hostname'], v['password'], v['ssh']) == ('lab', '', 'off'), v)
    c.write_conf(dict(c.DEFAULTS, password='x#y'))
    check("card settings: the board's own file reads back", c.read_conf() == dict(c.DEFAULTS, password='x#y'), c.read_conf())
    check('card settings: spaces around a password are refused', c.problem('password', ' x') and not c.problem('password', 'x y'))
    why = getattr(sdflash, 'settings_problem', lambda s: None)
    check('card settings: the app refuses # (older images cut it)', '#' in (why({'password': 'My#Pass1'}) or ''))
    check('card settings: a normal password is fine', why({'password': 'Pa55 word'}) is None and why({}) is None)


def test_card_job():
    import ctypes, sdflash
    tmp = os.path.join(BASE, 'job')
    img, out = write(os.path.join(tmp, 'card.img'), 'image 1\n' * 1024), os.path.join(tmp, 'card.out')
    jp, prog = os.path.join(tmp, 'ardzy_flash_1_job.json'), os.path.join(tmp, 'ardzy_flash_1.json')
    job = json.dumps({'image': img, 'progress': prog, 'test_target': out, 'settings': {'password': 'S3cret-pw'}})
    for name in ('ardzy_app.py', 'sdflash.py'):      # the real writer, into a plain file instead of a card
        write(jp, job)
        r = subprocess.run([sys.executable, os.path.join(APP, name), '--flash', jp], capture_output=True, text=True, timeout=60)
        done = os.path.isfile(prog) and json.loads(read(prog)).get('phase') == 'done' and read(out) == read(img)
        left = [f for f in os.listdir(tmp) if 'S3cret-pw' in read(os.path.join(tmp, f))]
        check('card writer (%s): writes, and leaves no file with the password' % name, done and not left, (left, r.stderr[-300:]))
        for f in (prog, out):
            if os.path.exists(f):
                os.remove(f)
    windll = getattr(ctypes, 'windll', None)
    ctypes.windll = types.SimpleNamespace(shell32=types.SimpleNamespace(ShellExecuteW=lambda *a: 5))      # (5: access denied)
    try:
        write(jp, job)
        e = error(sdflash.start, jp)
        check('card writer: administrator permission refused: no file is left', isinstance(e, RuntimeError) and not os.path.exists(jp), e)
        ctypes.windll.shell32.ShellExecuteW = lambda *a: 42
        write(jp, job)
        check('card writer: started: its job is still there for it', error(sdflash.start, jp) is None and os.path.exists(jp))
    finally:
        if windll:
            ctypes.windll = windll
        else:
            del ctypes.windll
    write(jp, '{half')
    check('card writer: a damaged job goes away too', error(sdflash.read_job, jp) is not None and not os.path.exists(jp))
    old, other = write(os.path.join(tmp, 'ardzy_flash_0_job.json'), job), write(os.path.join(tmp, 'my_job.json'), '{}')
    write(jp, job)
    for p in (old, other):
        os.utime(p, (time.time() - 7200,) * 2)
    sdflash.clean_jobs(tmp)
    check('card writer: the app cleans up old job files, nothing else', not os.path.exists(old) and os.path.exists(jp)
          and os.path.exists(other), os.listdir(tmp))


def test_app(a):
    # the console
    ev, seen, got = a.Events(), 0, 0
    for i in range(12000):
        ev.add('out', str(i))
        if i % 7 == 0:
            new = ev.since(seen)
            got, seen = got + len(new), new[-1]['id'] if new else seen
    got += len(ev.since(seen))
    check('console: every line reaches the window', got == 12000, got)
    # one job at a time
    gate, b, res = threading.Event(), threading.Barrier(8), []

    def start():
        b.wait()
        res.append(a.run_job('test', gate.wait)['ok'])
    ts = [threading.Thread(target=start) for _ in range(8)]
    [t.start() for t in ts]
    [t.join() for t in ts]
    check('jobs: 8 clicks at the same moment start one job', res.count(True) == 1, res)
    gate.set()
    t0 = time.time()
    while a.events.busy and time.time() - t0 < 5:
        time.sleep(.02)
    check('jobs: the next one can start after it', a.run_job('test 2', lambda: True)['ok'])
    # a board update with packages that failed
    f = write(os.path.join(BASE, 'x-update.tar.gz'), 'x')
    call, host = a.board.call, a.board.host
    a.board.host = '127.0.0.1'
    try:
        for name, answer, want in (
                ('packages failed, board 0.3.1', {'ok': True, 'out': 'packages: 2 installed (with problems: dpkg: error)'}, False),
                ('packages failed, newer board', {'ok': False, 'out': 'packages: 2 installed (with problems: dpkg: error)'}, False),
                ('all well', {'ok': True, 'out': 'packages: 2 installed\nREBOOT_NEEDED=0'}, True)):
            a.board.call = lambda m, p, **k: dict(answer) if m == 'PUT' else {'ok': True}
            n = a.events.since(0)[-1]['id']
            r = a.system_update(f)
            said = any(e['text'].startswith('Update installed') for e in a.events.since(n))
            check('update: ' + name, bool(r) is want and bool(a.RESULTS['update']['ok']) is want and said is want, (r, said))
    finally:
        a.board.call, a.board.host = call, host


def test_settings(a):
    for name, text in (('a list', '[1, 2]'), ('half a file', '{"workspace": "C:'), ('nothing', ''), ('null', 'null')):
        write(a.SETTINGS_FILE, text)
        e = error(a.Settings)
        check('settings.json holds %s: the app starts' % name, e is None and a.Settings()['fpga_tool'] == 'builtin', e)
    write(a.SETTINGS_FILE, '{"workspace": 5, "manual_hosts": ["x.local"], "last_board": {"host": "h", "port": 80}}')
    s = a.Settings()
    check('settings.json: a wrong value is left out, the others stay', s['workspace'] == a.DEFAULTS['workspace']
          and s['manual_hosts'] == ['x.local'] and s['last_board'] == {'host': 'h', 'port': 80}, dict(s))
    # the board's password (serial link)
    write(a.SETTINGS_FILE, '{"serial_password": "S3cret-pw", "fpga_tool": "vivado"}')
    s = a.Settings()
    check('cable password: an old plain one is taken over and leaves the file', 'S3cret-pw' not in read(a.SETTINGS_FILE)
          and getattr(s, 'get_password', lambda: None)() == 'S3cret-pw' and a.Settings()['fpga_tool'] == 'vivado')
    kept = getattr(a.Settings(), 'get_password', lambda: 'no')()
    check('cable password: after a restart ' + ('Windows gives it back' if os.name == 'nt' else 'the app asks again'),
          kept == ('S3cret-pw' if os.name == 'nt' else None), kept)


def test_engine(a):
    srv = a.Server(('127.0.0.1', 0), a.Handler)
    port = srv.server_address[1]
    srv.handle_error = lambda *x: None
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    a.settings['serial_password'] = a.settings['serial_password_protected'] = 'S3cret-pw'

    def req(method, path, body=None, host=None, token=a.TOKEN, length=None):
        c = http.client.HTTPConnection('127.0.0.1', port, timeout=10)
        h = {'X-Ardzy-Token': token, 'Host': host or '127.0.0.1:%d' % port}
        if length:
            h['Content-Length'] = length
        try:
            c.request(method, path, body, h)
            r = c.getresponse()
            return r.status, r.read().decode('utf-8', 'replace')
        except (OSError, http.client.HTTPException) as e:
            return 0, type(e).__name__
        finally:
            c.close()
    page = req('GET', '/')
    check('engine: its own window gets the page', page[0] == 200 and a.TOKEN in page[1], page[0])
    check('engine: localhost too', req('GET', '/', host='localhost:%d' % port)[0] == 200)
    for host in ('evil.example', 'evil.example:%d' % port, '127.0.0.1.evil.example:%d' % port):
        r = req('GET', '/', host=host)
        check('engine: no page and no token for %s' % host.split(':')[0], r[0] == 403 and a.TOKEN not in r[1], r[0])
    check('engine: no calls by another name, even with the token', req('GET', '/api/app', host='evil.example')[0] == 403)
    check('engine: no calls without the token', req('GET', '/api/app', token='x')[0] == 403)
    app = req('GET', '/api/app')
    check('engine: the settings go out without the password', app[0] == 200 and 'fpga_tool' in app[1]
          and 'S3cret-pw' not in app[1] and 'S3cret-pw' not in req('POST', '/api/settings', '{}')[1])
    for name, args in (('a missing value', ('/api/file/new', '{}')), ('text that is no JSON', ('/api/project/new', '{bad')),
                       ('a list', ('/api/project/new', '[1]')), ('a value of the wrong kind', ('/api/connect', '{"host": 5}'))):
        s, t = req('POST', *args)
        check('engine: %s gets an answer' % name, s == 200 and json.loads(t).get('ok') is False and json.loads(t).get('out'), (s, t))
    s, t = req('POST', '/api/project/new', '{}', length='x')
    check('engine: a bad length gets an answer', s == 200 and '"ok": false' in t, (s, t))
    srv.shutdown()
    srv.server_close()


def test_simulation():
    from fpga import sim
    p = os.path.join(BASE, 'endless')
    write(os.path.join(p, 'tb.v'), 'module tb; reg x = 0; initial while (1) x = ~x; endmodule\n')
    icarus, run, popen = sim.icarus, subprocess.run, subprocess.Popen
    code = ['']
    sim.icarus = lambda: BASE
    subprocess.run = lambda *a, **k: types.SimpleNamespace(returncode=0, stdout='', stderr='')
    subprocess.Popen = lambda cmd, **k: popen([sys.executable, '-c', code[0]], **dict(k, env=None))
    try:
        for name, code[0] in (('that prints nothing', 'import time; time.sleep(30)'),
                              ('that prints all the time', 'while True: print("x" * 50, flush=True)')):
            out, t0 = [], time.time()
            done = finishes(lambda: sim.run(p, 'tb.v', log=lambda s, k=None: out.append(s), timeout=1), 12)
            check('simulation %s is stopped' % name, done and time.time() - t0 < 10 and 'stopped after 1 s' in out[-1], out[-1:])
        out, code[0] = [], 'print("all good")'
        r = sim.run(p, 'tb.v', log=lambda s, k=None: out.append(s), timeout=60)
        check('simulation that ends by itself', r['ok'] and '  all good' in out and not any('stopped' in s for s in out), (r, out))
    finally:
        sim.icarus, subprocess.run, subprocess.Popen = icarus, run, popen


def test_prototypes():
    import build
    code = ('void setup() { Serial.println("see http://ardzy.local"); }\n'
            "void loop() { char c = '\"'; /* a \" here */ show(1); }\n"
            '// it\'s a comment with "one quote\n'
            'const char page[] = R"html(<a href="//x">{ "</a>)html";\n'
            'int show(int n) {\n  return n; // }\n}\nbool last(const char *s) { return s[0] == \'{\'; }\n')
    got = build.prototypes(code)[1]
    check('sketch builder: // and quotes inside strings and comments', got == [
        'void setup();', 'void loop();', 'int show(int n);', 'bool last(const char *s);'], got)
    b = build.blank(code)
    check('sketch builder: positions stay', len(b) == len(code) and b.count('\n') == code.count('\n'))


def test_projects():
    from fpga import flow
    bat = read(os.path.join(APP, 'build_exe.bat'))
    names = re.findall(r'\.\.\\projects\\(\w+);', bat)
    check('example projects found', {'blink', 'leds_python', 'ardzy_io'} <= set(names), names)
    for n in names:
        d = os.path.join(REPO, 'projects', n)
        tcl = read(os.path.join(d, 'build.tcl')) if os.path.isfile(os.path.join(d, 'build.tcl')) else ''
        gone = [f for f in re.findall(r'"\$here/([^"$]+\.(?:xdc|v))"', tcl) if not os.path.isfile(os.path.join(d, f)) or '..' in f]
        check('project %s: the files of build.tcl are in it' % n, not gone, gone)
        if glob.glob(os.path.join(d, '*.bit')):
            check('project %s: has Verilog and pins to build it again' % n, flow.project_sources(d) and glob.glob(os.path.join(d, '*.xdc')))


def test_blocks_pictures():
    js = read(os.path.join(APP, 'ui', 'blocks.js'))
    m = re.search(r"Blockly\.inject\([^;]*?media: '([^']+)'", js, re.S)
    d = os.path.join(APP, 'ui', *(m.group(1).split('/') if m else ['?']))
    check('Blocks: the pictures come with the app', m and all(os.path.isfile(os.path.join(d, f)) for f in (
        'sprites.png', 'handopen.cur', 'handclosed.cur', 'handdelete.cur', 'dropdown-arrow.svg', '1x1.gif')), m and m.group(1))


def test_board_update():
    u = script('ardzy_update', 'board/usr/local/sbin/ardzy-update')
    u.WORK = os.path.join(BASE, 'update')
    write(os.path.join(u.WORK, 'debs', 'x.deb'), 'x')
    u.unpack = lambda p: {'restart_web': False}
    u.install_boot = lambda: False
    u.install_modules = u.install_rootfs = u.log = lambda *a: None
    run, argv, sync, uid = subprocess.run, sys.argv, getattr(os, 'sync', None), getattr(os, 'geteuid', None)
    sys.argv = ['ardzy-update', 'x.tar.gz']
    os.sync, os.geteuid = lambda: None, lambda: 0
    try:
        for name, rc, want in (('fails when packages fail', 1, 3), ('is fine when they install', 0, None)):
            write(os.path.join(u.WORK, 'debs', 'x.deb'), 'x')
            subprocess.run = lambda cmd, **k: types.SimpleNamespace(returncode=rc if cmd[0] == 'dpkg' else 0, stdout='', stderr='dpkg: error')
            e = error(u.main)
            check('ardzy-update ' + name, (e.code if isinstance(e, SystemExit) else e) == want, e)
    finally:
        subprocess.run, sys.argv = run, argv
        for k, v in (('sync', sync), ('geteuid', uid)):
            if v:
                setattr(os, k, v)
            else:
                delattr(os, k)


def test_board_i2c():
    sys.path.insert(0, os.path.join(REPO, 'board', 'opt', 'ardzy', 'web'))
    import hwapi, iotools
    regs = {}

    class Mem:
        def __init__(self, base, size=0x1000):
            self.b = base

        def rd(self, off):
            return {0x43C00000: iotools.ID_V2, 0x41200008: 0xFFFFFFFF}.get(self.b + off, regs.get(self.b + off, 0))

        def wr(self, off, v):
            regs[self.b + off] = v & 0xFFFFFFFF
    hwapi.Mem = iotools.Mem = Mem
    hwapi.io_ready = iotools.io_ready = lambda: True
    iotools.set_func('i2c1_scl', 'pwm0')
    check('board: the I2C tools with an I2C pin that was PWM', finishes(lambda: iotools.i2c_lines(1)))
    check('board: pins can still be set after it', finishes(lambda: iotools.set_func('i2c2_scl', 'gpio')))


try:
    test_versions()
    test_installer()
    test_card_settings()
    test_card_job()
    test_simulation()
    test_prototypes()
    test_projects()
    test_blocks_pictures()
    test_board_update()
    test_board_i2c()
    import ardzy_app
    test_app(ardzy_app)
    test_settings(ardzy_app)
    test_engine(ardzy_app)
finally:
    shutil.rmtree(BASE, ignore_errors=True)
print('%d ok, %d failed' % (ok, fail))
sys.stdout.flush()
os._exit(1 if fail else 0)                       # (a thread that hangs must not keep the test open)

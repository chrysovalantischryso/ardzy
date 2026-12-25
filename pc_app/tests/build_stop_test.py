"""Stop button and time limit of an FPGA build. No board and no FPGA tools needed: Yosys, nextpnr and Vivado are small
Python programs here, but real processes, which start another process like the real ones do.
    python tests/build_stop_test.py"""
import json, os, shutil, subprocess, sys, tempfile, threading, time

HERE = os.path.dirname(os.path.abspath(__file__))
APP = os.path.normpath(os.path.join(HERE, '..'))
BASE = tempfile.mkdtemp(prefix='ardzy_stop_')
for k in ('APPDATA', 'LOCALAPPDATA', 'HOME', 'USERPROFILE'):         # (never this PC's own Ardzy settings)
    os.environ[k] = os.path.join(BASE, 'home')
os.makedirs(os.path.join(BASE, 'home'))
os.makedirs(os.path.join(BASE, 'tmp'))
tempfile.tempdir = os.path.join(BASE, 'tmp')
sys.dont_write_bytecode = True
sys.path.insert(0, APP)
import ardzy_app as app  # noqa: E402
flow, runtool = app.fpga_flow, app.fpga_run

ok = fail = 0


def check(name, cond, extra=''):
    global ok, fail
    ok, fail = (ok + 1, fail) if cond else (ok, fail + 1)
    print('%s %s %s' % ('ok  ' if cond else 'FAIL', name, '' if cond else ascii(extra)), flush=True)


def write(path, text):
    with open(path, 'w', encoding='utf-8') as f:
        f.write(text)
    return path


def read(path):
    with open(path, encoding='utf-8') as f:
        return f.read()


BEAT = os.path.join(BASE, 'beat')       # the child of a slow tool writes here as long as it lives
TOOL = write(os.path.join(BASE, 'fake_tool.py'), r'''
import json, os, subprocess, sys, time
name, args, beat = sys.argv[1], sys.argv[2:], os.environ['FAKE_BEAT']
if name == 'child':
    while True:
        with open(beat, 'a') as f:
            f.write('.')
        time.sleep(0.05)


def slow():
    print('slow now', flush=True)
    subprocess.Popen([sys.executable, __file__, 'child'])
    time.sleep(60)


plan = os.environ.get('FAKE_PLAN', '').split()        # (Windows has no empty variables)
if name == 'print':
    print('one\ntwo')
    sys.exit(int(args[0]))
if name in plan:
    slow()
if name == 'yosys':
    json.dump({'modules': {'top': {'attributes': {'top': '1'}, 'cells': {}, 'netnames': {}, 'ports': {
        'clk': {'direction': 'input', 'bits': [2]}, 'q': {'direction': 'output', 'bits': [3]}}}}}, open('design.json', 'w'))
if name == 'nextpnr-himbaechel':
    seed = args[args.index('--seed') + 1]
    if 'try' + seed in plan:
        slow()
    open('design_%s.fasm' % seed, 'w').close()
    with open('nextpnr.log', 'w') as f:
        f.write("Info: Max frequency for clock 'clk': 8%s.00 MHz (FAIL at 100.00 MHz)\n" % seed)
''')
os.environ.update(FAKE_BEAT=BEAT, FAKE_PLAN='', FAKE_PY=sys.executable, FAKE_TOOL=TOOL)


def fake(name, *args):
    return [sys.executable, TOOL, name] + list(args)


def beats():
    return os.path.getsize(BEAT) if os.path.exists(BEAT) else 0


def wait(cond, seconds=15):
    end = time.time() + seconds
    while time.time() < end:
        if cond():
            return True
        time.sleep(0.02)
    return False


def all_ended():
    """Did the tool's own child end too?"""
    n = beats()
    time.sleep(0.4)
    return n > 0 and beats() == n


def reset():
    if os.path.exists(BEAT):
        os.remove(BEAT)


def result(fn):
    """(what fn raised or None, seconds)"""
    t = time.time()
    try:
        fn()
        e = None
    except Exception as x:
        e = x
    return e, time.time() - t


def test_tool():
    os.environ['FAKE_PLAN'] = 'yosys'
    lines = []
    check('a tool that ends: its lines and exit code', runtool.Build().run(fake('print', '0'), lines.append) == 0
          and lines == ['one', 'two'] and runtool.Build().run(fake('print', '3'), lines.append) == 3, lines)
    reset()
    b = runtool.Build()
    threading.Thread(target=lambda: (wait(lambda: beats() > 2), b.stop()), daemon=True).start()
    e, s = result(lambda: b.run(fake('yosys'), lines.append))
    check('stop: the tool ends at once', isinstance(e, runtool.Stopped) and s < 20, (e, s))
    check('stop: what it started ends too', all_ended(), beats())
    reset()
    e, s = result(lambda: b.run(fake('yosys'), lines.append))
    check('stop: the next tool does not start', isinstance(e, runtool.Stopped) and not beats(), e)
    b = runtool.Build(minutes=3 / 60)
    e, s = result(lambda: b.run(fake('yosys'), lines.append))
    check('time limit: the tool ends by itself', isinstance(e, runtool.TimeUp) and 2.9 < s < 20, (e, s))
    check('time limit: what it started ends too', all_ended(), beats())
    reset()
    if os.name == 'nt':
        subprocess.run([sys.executable, '-c', 'import os, sys, threading, time; sys.path.insert(0, sys.argv[1]); import runtool\n'
                        'threading.Thread(target=lambda: runtool.Build().run(sys.argv[2:], print), daemon=True).start()\n'
                        'while not os.path.exists(os.environ["FAKE_BEAT"]): time.sleep(0.05)\n'
                        'os._exit(0)', os.path.join(APP, 'fpga')] + fake('yosys'), timeout=60)
        time.sleep(0.5)
        check('the app is closed during a build: the tools end too', all_ended(), beats())
        reset()

    def bad(line):
        raise ValueError(line)
    e, s = result(lambda: runtool.Build().run(fake('yosys'), bad))
    check('an error while reading a tool ends the tool', isinstance(e, ValueError) and s < 20, (e, s))


TOOLS = os.path.join(BASE, 'tools')
WS = os.path.join(BASE, 'projects')
PROJ = os.path.join(WS, 'demo')
BIT = os.path.join(PROJ, 'demo.bit')


class FakeBuild(runtool.Build):
    def run(self, cmd, line, **k):
        if os.path.basename(cmd[0]).startswith(('yosys', 'nextpnr')):
            cmd = fake(os.path.basename(cmd[0])[:-4], *cmd[1:])
        return super().run(cmd, line, **k)


def setup_flow():
    db = os.path.join(TOOLS, 'share', 'himbaechel', 'xilinx')
    os.makedirs(db)
    os.makedirs(PROJ)
    write(os.path.join(db, flow.CHIPDB), 'chip database')
    write(os.path.join(PROJ, 'top.v'), 'module top(input clk, output reg q); always @(posedge clk) q <= ~q; endmodule\n')
    write(os.path.join(PROJ, 'pins.xdc'), 'set_property -dict {PACKAGE_PIN K17 IOSTANDARD LVCMOS33} [get_ports {clk}]\n'
          'set_property -dict {PACKAGE_PIN M19 IOSTANDARD LVCMOS33} [get_ports {q}]\n')
    flow.tools_dir = lambda: TOOLS
    flow.fasm2bit.assemble = lambda db, part, fasm, bit, log: shutil.copy(write(fasm + '.txt', 'new bitstream'), bit)
    runtool.Build = FakeBuild
    app.settings['workspace'] = WS


def test_flow():
    log = []

    def build(plan, minutes=0, stop_at=None):
        reset()
        log.clear()
        write(BIT, 'old bitstream')
        os.environ['FAKE_PLAN'] = plan
        b = runtool.Build(minutes)
        if stop_at:
            threading.Thread(target=lambda: (wait(stop_at), b.stop()), daemon=True).start()
        return result(lambda: flow.build(PROJ, log=lambda s, c=None: log.append(s), run=b))
    for plan in ('yosys', 'try1', 'try2'):
        e, s = build(plan, stop_at=lambda: beats() > 2)
        check('build stopped (%s): the project keeps its .bit' % plan, isinstance(e, runtool.Stopped) and s < 30 and all_ended()
              and read(BIT) == 'old bitstream' and flow.build_report(PROJ) is None, (e, s, log[-3:]))
    e, s = build('try1', minutes=6 / 60)
    check('time is up in the first try: the project keeps its .bit', isinstance(e, runtool.TimeUp) and read(BIT) == 'old bitstream', (e, s, log[-3:]))
    e, s = build('try3', minutes=10 / 60)
    r = flow.build_report(PROJ) or {}
    check('time is up in the third try: the best one is used', e is None and read(BIT) == 'new bitstream' and r.get('seed') == 2
          and any('in try 3: no more tries' in x for x in log), (e, s, r.get('seed'), log[-5:]))
    e, s = build('')
    check('a build without a stop or limit works as before', e is None and read(BIT) == 'new bitstream'
          and (flow.build_report(PROJ) or {}).get('seed') == 5, (e, log[-3:]))
    b, keep = runtool.Build(), flow.fasm2bit.assemble
    write(BIT, 'old bitstream')
    flow.fasm2bit.assemble = lambda *a, **k: (keep(*a, **k), b.stop())
    e, s = result(lambda: flow.build(PROJ, log=lambda *a: None, run=b))
    flow.fasm2bit.assemble = keep
    check('stopped while the bitstream is written: the project keeps its .bit', isinstance(e, runtool.Stopped) and read(BIT) == 'old bitstream', e)


def test_app():
    call = app.Handler.api
    events = lambda: call(None, 'GET', '/api/events', {'since': '0'})             # noqa: E731
    states = lambda: [e['state'] for e in events()['events'] if e['kind'] == 'job']     # noqa: E731
    check('the time limit is on at first', app.settings['fpga_minutes'] == 60, app.settings['fpga_minutes'])
    for given, kept in ((90, 90), (-5, 0), (99999, 1440), (60, 60)):
        call(None, 'POST', '/api/settings', {'fpga_minutes': given})
        check('settings: a limit of %d is kept as %d' % (given, kept), json.loads(read(app.SETTINGS_FILE))['fpga_minutes'] == kept)
    check('nothing to stop', not call(None, 'POST', '/api/build/stop', {})['ok'] and not events()['can_stop'])

    def round_(name, expect, plan, stop=True):
        reset()
        write(BIT, 'old bitstream')
        os.environ['FAKE_PLAN'] = plan
        n = len(states())
        r = call(None, 'POST', '/api/build', {'project': 'demo'})
        began = wait(lambda: beats() > 2) and events()['can_stop']
        if stop:
            r2 = call(None, 'POST', '/api/build/stop', {})
        else:
            r2 = {'ok': True}
        wait(lambda: not events()['busy'])
        check(name, r['ok'] and began and r2['ok'] and wait(lambda: len(states()) == n + 2) and states()[-1] == expect
              and not events()['can_stop'] and all_ended() and read(BIT) == 'old bitstream',
              (r, began, r2, states(), [e['text'] for e in events()['events']][-4:]))
    round_('the app: Stop ends the build', 'stopped', 'yosys')
    round_('the app: and the next build can start and stop', 'stopped', 'try1')
    app.settings['fpga_minutes'] = 0.1
    round_('the app: the time limit ends the build', 'fail', 'try1', stop=False)
    app.settings['fpga_minutes'] = 60
    # Vivado: cmd starts vivado.bat, which starts the real program
    bat = os.path.join(BASE, 'vivado.bat')
    if os.name == 'nt':
        write(bat, '@echo off\n"%FAKE_PY%" "%FAKE_TOOL%" vivado %*\n')
    else:
        os.makedirs(os.path.join(BASE, 'bin'))
        write(bat, '#!/bin/sh\n"$FAKE_PY" "$FAKE_TOOL" vivado "$@"\n')
        write(os.path.join(BASE, 'bin', 'cmd'), '#!/bin/sh\nshift\n"$@"\n')
        for f in (bat, os.path.join(BASE, 'bin', 'cmd')):
            os.chmod(f, 0o755)
        os.environ['PATH'] = os.path.join(BASE, 'bin') + os.pathsep + os.environ['PATH']
    write(os.path.join(PROJ, 'build.tcl'), '# made by Vivado\n')
    app.settings.update(fpga_tool='vivado', vivado=bat)
    round_('the app: Stop ends Vivado too', 'stopped', 'vivado')


try:
    test_tool()
    setup_flow()
    test_flow()
    test_app()
finally:
    tempfile.tempdir = None
    shutil.rmtree(BASE, ignore_errors=True)
print('%d ok, %d failed' % (ok, fail))
sys.stdout.flush()
os._exit(1 if fail else 0)

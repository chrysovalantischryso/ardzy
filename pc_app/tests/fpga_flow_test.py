"""The FPGA build (pc_app/fpga/flow.py) on a Windows that is not in English, no board and no toolchain needed: Yosys,
nextpnr and the bitstream writer are stand-ins. Checks that nextpnr gets its chip database by name (issue 4: it does
not find its share folder when the path has Russian letters), gets its numbers with a decimal point, and that its log
is read right when Windows writes 104,25 for 104.25.
    python tests/fpga_flow_test.py"""
import json, os, re, shutil, sys, tempfile

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'fpga'))
import flow  # noqa: E402

ok = fail = 0


def check(name, cond, extra=''):
    global ok, fail
    ok, fail = (ok + 1, fail) if cond else (ok, fail + 1)
    print('%s %s %s' % ('ok  ' if cond else 'FAIL', name, '' if cond else ascii(extra)))


BASE = tempfile.mkdtemp(prefix='ardzy_flow_')
HOME = os.path.join(BASE, 'Пользователь')
TOOLS = os.path.join(HOME, 'tools', 'fpga')
DB = os.path.join(TOOLS, 'share', 'himbaechel', 'xilinx')
PROJ = os.path.join(HOME, 'demo')
for d in (DB, PROJ, os.path.join(HOME, 'tmp')):
    os.makedirs(d)
open(os.path.join(DB, flow.CHIPDB), 'wb').write(b'chip database')
open(os.path.join(PROJ, 'top.v'), 'w').write('module top(input clk, output reg q); always @(posedge clk) q <= ~q; endmodule\n')
open(os.path.join(PROJ, 'pins.xdc'), 'w').write(
    'set_property -dict {PACKAGE_PIN K17 IOSTANDARD LVCMOS33} [get_ports {clk}]\n'
    'set_property -dict {PACKAGE_PIN M19 IOSTANDARD LVCMOS33} [get_ports {q}]\n')
DESIGN = {'modules': {'top': {'attributes': {'top': '1'}, 'cells': {}, 'netnames': {}, 'ports': {
    'clk': {'direction': 'input', 'bits': [2]}, 'q': {'direction': 'output', 'bits': [3]}}}}}
LOG = """Info: Critical path report for clock 'clk' (posedge -> posedge):
Info:       type curr  total name
Info:   clk-to-q  0.46  0.46 Source q_LC.Q
Info:    routing  1.20  1.66 Net q (3,14) -> (3,15)
Info:                          Defined in:
Info:                               top.v:12.5-12.9
Info:      setup  0.04  1.70 Source q_LC.D
Info: 0.50 ns logic, 1.20 ns routing
Info: Max frequency for clock 'clk': 104.25 MHz (PASS at 100.00 MHz)
"""
seen = {}


def fake_run(run, cmd, cwd, log, prefix, keep=None):
    if 'nextpnr' in os.path.basename(cmd[0]):
        seen['cmd'], seen['db'] = cmd, open(os.path.join(cwd, flow.CHIPDB), 'rb').read()
        seen['design'] = json.load(open(os.path.join(cwd, 'design.json')))
        open(os.path.join(cwd, 'nextpnr.log'), 'w').write(seen['log'])
        open(os.path.join(cwd, 'design_1.fasm'), 'w').close()
    else:
        json.dump(DESIGN, open(os.path.join(cwd, 'design.json'), 'w'))


flow._run = fake_run
flow.tools_dir = lambda: TOOLS
flow.fasm2bit.assemble = lambda db, part, fasm, bit, log: open(bit, 'wb').close()
tempfile.tempdir = os.path.join(HOME, 'tmp')


def build(text):
    seen.clear()
    seen['log'] = text
    flow.build(PROJ, log=lambda *a: None)
    return flow.build_report(PROJ)


try:
    point = build(LOG)
    args = seen['cmd'][1:]
    db = args[args.index('--chipdb') + 1] if '--chipdb' in args else ''
    check('nextpnr is told where the chip database is', db == flow.CHIPDB, args)
    check('the chip database is in the work folder', seen['db'] == b'chip database')
    check('no folder name on the nextpnr command line', all(a.isascii() and HOME not in a for a in args), args)
    s = seen['design']['modules']['top'].get('settings', {})
    check('the settings have a decimal point', s.get('placerHeap/alpha') == '0.1' and s.get('placerHeap/beta') == '0.9', s)
    check('the clock goal is in the settings (Hz)', float(s.get('target_freq', 0)) == 100e6, s)
    check('the toolchain keeps its own database', open(os.path.join(DB, flow.CHIPDB), 'rb').read() == b'chip database')
    comma = build(re.sub(r'(\d)\.(\d\d)(?=\s)', r'\1,\2', LOG))
    check('the test log has decimal commas', '104,25 MHz' in seen['log'] and 'top.v:12.5-12.9' in seen['log'])
    check('clock speed', point['clocks'] == {'clk': {'fmax': 104.25, 'need': 100.0, 'pass': True}}, point['clocks'])
    check('clock speed with a decimal comma', comma['clocks'] == point['clocks'], comma['clocks'])
    check('slowest path', len(point['paths']) == 1 and point['paths'][0]['route_ns'] == 1.2, point['paths'])
    check('slowest path with a decimal comma', comma['paths'] == point['paths'], comma['paths'])
    check('a path in plain letters stays as it is', flow.plain_path(BASE) == BASE or not BASE.isascii())
finally:
    tempfile.tempdir = None
    shutil.rmtree(BASE, ignore_errors=True)
print('%d ok, %d failed' % (ok, fail))
sys.exit(1 if fail else 0)

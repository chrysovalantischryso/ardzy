"""Installs Ardzy 0.3.1 and then the new Setup over it: the projects and settings stay, the app is the new one.

    python .github/setup/test_upgrade.py OLD-Setup.exe NEW-Setup.exe"""
import json, os, subprocess, sys, tempfile

old, new = map(os.path.abspath, sys.argv[1:3])
folder = os.path.join(tempfile.mkdtemp(prefix='ardzy_up_'), 'Ardzy')
settings = os.path.join(os.environ['APPDATA'], 'Ardzy')
os.makedirs(settings, exist_ok=True)
mine = os.path.join(settings, 'settings.json')
open(mine, 'w').write('{"theme": "dark"}')
bad = 0
for setup in (old, new):
    r = subprocess.run([setup, '/S', '/DIR=' + folder], timeout=300)
    m = json.load(open(os.path.join(folder, 'ardzy-install.json')))
    print(os.path.basename(setup), '| exit', r.returncode, '| installed:', m['version'], m['stage'], flush=True)
    bad += r.returncode != 0 or m['version'] not in os.path.basename(setup)
kept = open(mine).read() == '{"theme": "dark"}'
print('settings kept:', kept, '| new app there:', os.path.exists(os.path.join(folder, 'Ardzy.exe')))
r = subprocess.run([os.path.join(folder, 'Ardzy-uninstall.exe'), '/S'], timeout=300)
print('uninstall exit', r.returncode)
sys.exit(1 if bad or not kept or r.returncode else 0)

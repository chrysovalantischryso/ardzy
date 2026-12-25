"""The Arduino core's tones and interrupts (arduino/core/wiring.cpp) on this PC, no board needed: compiled with the
PC's g++ against stand-in pins. Needs Linux (the core is written for it); anywhere else it is skipped.
    python tests/arduino_core_test.py"""
import os, shutil, subprocess, sys, tempfile

CORE = os.path.normpath(os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', '..', 'arduino', 'core'))
PINS = r'''
#include "ardzy_hw.h"
#include <stdio.h>
#include <stdlib.h>
namespace ardzy {                       // pins without a board: FPGA pins that remember what was written
static uint32_t c[0x4000], g[16];
static volatile bool lev[64];
static volatile int owner[8] = {-1, -1, -1, -1, -1, -1, -1, -1}, fn[64];
bool begin() { return true; }
bool ready() { return true; }
PinInfo pin(int p) { return {FPGA_IO, p, false}; }
volatile uint32_t *gpio() { return g; }
volatile uint32_t *ctl() { return c; }
volatile uint32_t *psgpio() { return g; }
void fpgaFunc(int i, int f) { fn[i] = f; }
int fpgaFuncOf(int i) { return fn[i]; }
void fpgaOutput(int, bool) {}
void fpgaWrite(int i, bool v) { lev[i] = v; }
bool fpgaRead(int s) { return lev[s]; }
uint64_t fpgaLive() { return 0; }
void psWrite(int, bool) {}
bool psRead(int) { return false; }
int pwmFor(int i, bool make) {
  for (int k = 0; k < 8; k++) if (owner[k] == i) return k;
  if (make) for (int k = 0; k < 8; k++) if (owner[k] < 0) { owner[k] = i; return k; }
  return -1;
}
void pwmRelease(int i) { for (int k = 0; k < 8; k++) if (owner[k] == i) owner[k] = -1; }
void pwmSet(int, double, double) {}
void pwmSetPulse(int, double, double) {}
double fclk() { return 100e6; }
void lock() {}
void unlock() {}
void fatal(const char *m) { puts(m); exit(1); }
}
'''
SKETCH = r'''
#include "Arduino.h"
#include "ardzy_hw.h"
#include <pthread.h>
#include <stdio.h>
#include <unistd.h>
void serialEvent() {}
void setup() {}
void loop() {}
static int bad = 0;
static void check(const char *name, bool good, long extra = 0) {
  printf("%s %s", good ? "ok  " : "FAIL", name);
  if (!good) { printf("  (%ld)", extra); bad = 1; }
  puts(""); fflush(stdout);
}
static bool on(int p) { return ardzy::fpgaFuncOf(p) != 0; }
static long lasts(int p, long most) { unsigned long t = millis(); while (on(p) && (long)(millis() - t) < most) delay(1); return millis() - t; }

static volatile int hits = 0, back = 0, again = 0, other = 0, steps = 0;
static void once() { hits++; detachInterrupt(5); back++; }                       // the usual "only once"
static void rearm() { again++; detachInterrupt(7); attachInterrupt(7, rearm, RISING); }
static void next2() { steps += 10; }
static void next1() { steps++; detachInterrupt(10); attachInterrupt(11, next2, RISING); }
static void param(void *p) { *(volatile int *)p += 1; }
static void pulse(int p) { ardzy::fpgaWrite(p, true); delay(20); ardzy::fpgaWrite(p, false); delay(20); }
static volatile bool done = false;
static void *mainpart(void *) { attachInterruptParam(6, param, RISING, (void *)&other); done = true; return nullptr; }

int main() {
  tone(8, 440, 100);
  long ms = lasts(8, 2000);
  check("a tone of 100 ms ends", ms >= 95 && ms < 400, ms);
  tone(8, 440, 300); delay(200); tone(8, 880, 300);
  ms = lasts(8, 2000);
  check("a second tone before the first ends plays its whole time", ms >= 290 && ms < 600, ms);
  tone(8, 440, 100); tone(8, 880); delay(300);
  check("a tone without an end is not cut by the one before", on(8));
  noTone(8);
  check("noTone()", !on(8));
  tone(8, 440, 100); noTone(8); tone(8, 880); delay(300);
  check("noTone() also forgets the end of its tone", on(8));
  noTone(8);
  tone(8, 440, 100); tone(9, 440, 400); delay(200);
  check("two pins: each has its own end", !on(8) && on(9));
  noTone(9);

  attachInterrupt(5, once, RISING); delay(20); pulse(5);
  check("detachInterrupt() inside the handler comes back", back == 1, hits);
  pthread_t t; pthread_create(&t, nullptr, mainpart, nullptr);
  for (int i = 0; i < 100 && !done; i++) delay(10);
  check("attachInterrupt() in the program after that", done);
  if (!done) _exit(1);                                                         // (it hangs: the rest would too)
  pulse(5); pulse(6); pulse(6);
  check("the first handler ran once, the other one at every pulse", hits == 1 && other == 2, hits * 100 + other);
  attachInterrupt(7, rearm, RISING); delay(20); pulse(7); pulse(7); pulse(7);
  check("a handler that attaches itself again", again == 3, again);
  attachInterrupt(10, next1, RISING); delay(20); pulse(10); pulse(11); pulse(10); pulse(11);
  check("a handler that hands over to another pin", steps == 21, steps);
  noInterrupts(); delay(5); pulse(6);
  check("noInterrupts()", other == 2, other);
  fflush(stdout); _exit(bad);
}
'''

if not sys.platform.startswith('linux') or not shutil.which('g++'):
    print('skipped: needs Linux with g++')
    sys.exit(0)
d = tempfile.mkdtemp(prefix='ardzy_core_')
try:
    for name, text in (('pins.cpp', PINS), ('sketch.cpp', SKETCH)):
        with open(os.path.join(d, name), 'w') as f:
            f.write(text)
    cmd = ['g++', '-O2', '-std=gnu++17', '-pthread', '-fno-exceptions', '-Wall', '-I' + CORE, '-I' + os.path.join(CORE, 'api'),
           '-idirafter', os.path.join(CORE, 'api', 'deprecated')]
    for n in ('Common.cpp', 'String.cpp', 'Print.cpp', 'Stream.cpp'):
        p = os.path.join(CORE, 'api', n)
        cmd += [p] if os.path.isfile(p) else []
    r = subprocess.run(cmd + [os.path.join(CORE, 'wiring.cpp'), os.path.join(CORE, 'Serial.cpp'), 'pins.cpp', 'sketch.cpp', '-o', 'test'],
                       cwd=d, capture_output=True, text=True)
    if r.returncode:
        print(r.stderr[-3000:])
        print('FAIL the core does not compile')
        sys.exit(1)
    try:
        code = subprocess.run([os.path.join(d, 'test')], timeout=60).returncode
    except subprocess.TimeoutExpired:
        print('FAIL the sketch hangs')
        code = 1
    print('all ok' if code == 0 else 'failed')
    sys.exit(1 if code else 0)
finally:
    shutil.rmtree(d, ignore_errors=True)

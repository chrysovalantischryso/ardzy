"""Shared by the tests that drive a REAL Ardzy board (its pins, the FPGA, the radio transmitter).

confirm(): such a test starts only when the board was named on the command line, or when you said yes. Started by
a script with no one to answer (CI, a loop over every test), it stops at once instead of driving whatever board
answers as ardzy.local.

KeepFile: a board file the test changes (the radio's radio.json) is copied to this PC first and put back at the end,
also after Ctrl+C or an error. A run that was killed leaves the copy behind; the next run puts it back first.
The copies are in tests/.board_backup (not part of the repository).
"""
import atexit
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
BACKUP_DIR = os.path.join(HERE, '.board_backup')


def args():
    """The command line without the --options."""
    return [a for a in sys.argv[1:] if not a.startswith('--')]


def confirm(board, named, what):
    """board: the address the test is going to use; named: True when it came from the command line;
    what: what the test does to the board, in a few words."""
    if named or '--yes' in sys.argv:
        return
    me = os.path.basename(sys.argv[0])
    if not (sys.stdin and sys.stdin.isatty()):
        sys.exit('%s drives a REAL board (%s): not started. Name the board on the command line (or add --yes) '
                 'to run it on %s.' % (me, what, board))
    try:                                   # (on Windows the empty device NUL counts as a terminal too)
        answer = input('%s is going to use the board at %s: %s.\nGo on? [y/N] ' % (me, board, what))
    except EOFError:
        answer = ''
    if answer.strip().lower() not in ('y', 'yes'):
        sys.exit('not started')


class KeepFile:
    def __init__(self, get, put, board, project, name):
        """get() gives the file's bytes (None when the board has no such file); put(data) writes it."""
        self.name, self.put = name, put
        self.path = os.path.join(BACKUP_DIR, re.sub(r'[^A-Za-z0-9_.-]', '_', '%s_%s_%s' % (board, project, name)))
        if os.path.exists(self.path):
            with open(self.path, 'rb') as f:
                self.data = f.read()
            put(self.data)
            print('A test run before this one was stopped halfway: your %s is back on the board.' % name, flush=True)
        else:
            self.data = get()
            if self.data is not None:
                os.makedirs(BACKUP_DIR, exist_ok=True)
                with open(self.path, 'wb') as f:
                    f.write(self.data)
        atexit.register(self.restore)

    def restore(self):
        """Put the file back (once) and drop the copy on this PC."""
        if self.data is None or not os.path.exists(self.path):
            return
        try:
            self.put(self.data)
        except Exception as e:
            print('Could not put your %s back (%s). A copy is in %s' % (self.name, e, self.path), flush=True)
            return
        os.remove(self.path)

    def forget(self):
        """The test stops before it changed anything: nothing to put back."""
        if os.path.exists(self.path):
            os.remove(self.path)

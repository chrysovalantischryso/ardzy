"""Runs the programs of an FPGA build (Yosys, nextpnr, Vivado) so that the build can be stopped: by the user, or by
its time limit. Everything a program started ends with it (Yosys starts ABC, vivado.bat starts Vivado and its runs)."""
import contextlib, ctypes, os, signal, subprocess, threading, time


class Stopped(Exception):
    """The user stopped the build."""


class TimeUp(Exception):
    """The build reached its time limit."""


class Build:
    """One build. stop() may be called from any thread, also between two programs."""

    def __init__(self, minutes=0):
        self.minutes = minutes                   # (0: no limit)
        self.ends = time.monotonic() + minutes * 60 if minutes > 0 else None
        self.lock, self.family, self.stopped = threading.Lock(), None, False

    def stop(self):
        self.stopped = True
        self._end()

    def no_limit(self):
        """What is left is short, or was decided because the time is up: only the user can stop it now."""
        self.ends = None

    def check(self):
        if self.stopped:
            raise Stopped('the build was stopped')
        if self.ends is not None and time.monotonic() >= self.ends:
            raise TimeUp('the time limit of %g minutes was reached' % self.minutes)

    def run(self, cmd, line, around=None, **popen):
        """Run a program to its end and give line() every line it prints. Returns its exit code."""
        self.check()
        with around or contextlib.nullcontext():
            p = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, errors='replace',
                                 creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0), start_new_session=os.name != 'nt', **popen)
        family, timer = Family(p), None
        with self.lock:
            self.family = family
        try:
            if self.stopped:                     # (stopped while the program was starting)
                family.end()
            if self.ends is not None:
                timer = threading.Timer(max(self.ends - time.monotonic(), 0) + 0.05, self._end)
                timer.daemon = True
                timer.start()
            for s in p.stdout:
                line(s.rstrip())
            code = p.wait()
        finally:
            if timer:
                timer.cancel()
            with self.lock:
                self.family = None
                family.close()
            p.stdout.close()
            p.wait()
        if self.stopped or code:                 # (a program that ended well just before the time limit counts)
            self.check()
        return code

    def _end(self):
        with self.lock:
            if self.family:
                self.family.end()


class Family:
    """A program and everything it starts: a job object on Windows, a process group elsewhere."""

    def __init__(self, p):
        self.p, self.job = p, None
        if os.name != 'nt':
            return
        k = self.k = ctypes.WinDLL('kernel32', use_last_error=True)
        k.CreateJobObjectW.restype = ctypes.c_void_p
        for f, args in ((k.CreateJobObjectW, (ctypes.c_void_p, ctypes.c_wchar_p)),
                        (k.SetInformationJobObject, (ctypes.c_void_p, ctypes.c_int, ctypes.c_void_p, ctypes.c_uint32)),
                        (k.AssignProcessToJobObject, (ctypes.c_void_p, ctypes.c_void_p)),
                        (k.TerminateJobObject, (ctypes.c_void_p, ctypes.c_uint)), (k.CloseHandle, (ctypes.c_void_p,))):
            f.argtypes = args
        job = k.CreateJobObjectW(None, None)
        if not job:
            return
        # (KILL_ON_JOB_CLOSE: the build also ends when the app is closed or crashes)
        limits = _Limits(LimitFlags=0x2000)
        k.SetInformationJobObject(job, 9, ctypes.byref(limits), ctypes.sizeof(limits))
        if k.AssignProcessToJobObject(job, int(p._handle)):
            self.job = job
        else:
            k.CloseHandle(job)

    def end(self):
        if self.job:
            self.k.TerminateJobObject(self.job, 1)
        elif os.name == 'nt':                    # (no job object: at least the programs that Windows still knows as its children)
            subprocess.run(['taskkill', '/F', '/T', '/PID', str(self.p.pid)], capture_output=True, creationflags=0x08000000)
            if self.p.poll() is None:
                self.p.kill()
        else:
            try:
                os.killpg(self.p.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass

    def close(self):
        """The program is done, or its reader failed: nothing of it stays."""
        if self.p.poll() is None and not self.job:
            self.end()
        if self.job:
            self.k.CloseHandle(self.job)
            self.job = None


class _Limits(ctypes.Structure):                 # JOBOBJECT_EXTENDED_LIMIT_INFORMATION
    _fields_ = [('PerProcessUserTimeLimit', ctypes.c_int64), ('PerJobUserTimeLimit', ctypes.c_int64), ('LimitFlags', ctypes.c_uint32),
                ('MinimumWorkingSetSize', ctypes.c_size_t), ('MaximumWorkingSetSize', ctypes.c_size_t),
                ('ActiveProcessLimit', ctypes.c_uint32), ('Affinity', ctypes.c_size_t), ('PriorityClass', ctypes.c_uint32),
                ('SchedulingClass', ctypes.c_uint32), ('IoInfo', ctypes.c_uint64 * 6), ('ProcessMemoryLimit', ctypes.c_size_t),
                ('JobMemoryLimit', ctypes.c_size_t), ('PeakProcessMemoryUsed', ctypes.c_size_t), ('PeakJobMemoryUsed', ctypes.c_size_t)]

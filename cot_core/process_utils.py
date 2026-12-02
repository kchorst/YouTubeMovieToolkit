"""Bounded, owned subprocess execution for media operations."""
from __future__ import annotations

import codecs
from collections import deque
import os
from queue import Empty, Full, Queue
import signal
import subprocess
import threading
import time
from typing import Optional

from cot_core.logging_utils import log_exception

PROBE_TIMEOUT = 30.0
RENDER_TIMEOUT = 12 * 60 * 60.0
RENDER_IDLE_TIMEOUT = 10 * 60.0
CAPTURE_LIMIT = 256 * 1024


class ProcessStopped(Exception):
    """The operator requested cancellation."""


class ProcessTimedOut(TimeoutError):
    """A child exceeded its active or no-progress budget."""


def _job_for_windows(proc):
    """Put media children in a kill-on-close Windows Job Object."""
    import ctypes
    from ctypes import wintypes

    class BasicLimits(ctypes.Structure):
        _fields_ = [
            ("PerProcessUserTimeLimit", ctypes.c_int64),
            ("PerJobUserTimeLimit", ctypes.c_int64),
            ("LimitFlags", wintypes.DWORD),
            ("MinimumWorkingSetSize", ctypes.c_size_t),
            ("MaximumWorkingSetSize", ctypes.c_size_t),
            ("ActiveProcessLimit", wintypes.DWORD),
            ("Affinity", ctypes.c_size_t),
            ("PriorityClass", wintypes.DWORD),
            ("SchedulingClass", wintypes.DWORD),
        ]

    class ExtendedLimits(ctypes.Structure):
        _fields_ = [
            ("BasicLimitInformation", BasicLimits),
            ("IoInfo", ctypes.c_uint64 * 6),
            ("ProcessMemoryLimit", ctypes.c_size_t),
            ("JobMemoryLimit", ctypes.c_size_t),
            ("PeakProcessMemoryUsed", ctypes.c_size_t),
            ("PeakJobMemoryUsed", ctypes.c_size_t),
        ]

    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.CreateJobObjectW.argtypes = (ctypes.c_void_p, wintypes.LPCWSTR)
    kernel.CreateJobObjectW.restype = wintypes.HANDLE
    kernel.SetInformationJobObject.argtypes = (wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD)
    kernel.AssignProcessToJobObject.argtypes = (wintypes.HANDLE, wintypes.HANDLE)
    kernel.CloseHandle.argtypes = (wintypes.HANDLE,)
    handle = kernel.CreateJobObjectW(None, None)
    if not handle:
        raise ctypes.WinError(ctypes.get_last_error())
    limits = ExtendedLimits()
    limits.BasicLimitInformation.LimitFlags = 0x00002000  # JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
    if not kernel.SetInformationJobObject(handle, 9, ctypes.byref(limits), ctypes.sizeof(limits)):
        error = ctypes.get_last_error()
        kernel.CloseHandle(handle)
        raise ctypes.WinError(error)
    if not kernel.AssignProcessToJobObject(handle, int(proc._handle)):
        error = ctypes.get_last_error()
        kernel.CloseHandle(handle)
        if proc.poll() is not None:
            return None
        raise ctypes.WinError(error)
    return lambda: kernel.CloseHandle(handle)


def terminate_process(proc: subprocess.Popen, *, log_path: Optional[str] = None, timeout_sec: float = 2.0) -> None:
    """Terminate and reap an owned direct child and any known descendants."""
    if proc.poll() is not None:
        return
    descendants = []
    if os.name == "nt":
        try:
            import psutil
            descendants = psutil.Process(proc.pid).children(recursive=True)
        except Exception as exc:
            log_exception(context="terminate_process:descendants", exc=exc, log_path=log_path)
    for child in reversed(descendants):
        try:
            child.terminate()
        except Exception as exc:
            log_exception(context="terminate_process:descendant", exc=exc, log_path=log_path)
    try:
        proc.terminate()
        proc.wait(timeout=timeout_sec)
    except subprocess.TimeoutExpired:
        proc.kill()
        proc.wait(timeout=timeout_sec)
    except OSError as exc:
        if proc.poll() is None:
            raise
        log_exception(context="terminate_process:terminate", exc=exc, log_path=log_path)
    for child in reversed(descendants):
        try:
            if child.is_running():
                child.kill()
                child.wait(timeout=timeout_sec)
        except Exception as exc:
            log_exception(context="terminate_process:reap descendant", exc=exc, log_path=log_path)


class _Capture:
    def __init__(self, stream, on_activity, sink=None):
        self.stream = stream
        self.chunks = deque()
        self.size = 0
        self.on_activity = on_activity
        self.sink = sink
        self.thread = threading.Thread(target=self._drain, daemon=True)

    def _drain(self):
        decoder = codecs.getincrementaldecoder("utf-8")(errors="replace") if self.sink else None
        try:
            while chunk := self.stream.read(8192):
                self.on_activity()
                self.chunks.append(chunk)
                self.size += len(chunk)
                while self.size > CAPTURE_LIMIT:
                    self.size -= len(self.chunks.popleft())
                if decoder:
                    self.sink(decoder.decode(chunk))
            if decoder:
                self.sink(decoder.decode(b"", final=True))
        except OSError:
            pass
        finally:
            self.stream.close()

    def tail(self):
        return b"".join(self.chunks)


_CLOSE_INPUT = object()


class MediaProcess:
    """Drain pipes concurrently and supervise input even when a child stops reading."""

    def __init__(self, command, *, stop_event=None, pause_event=None, accepts_input=False,
                 capture_stdout=True, stdout_sink=None, timeout_sec=RENDER_TIMEOUT, idle_sec=RENDER_IDLE_TIMEOUT,
                 **spawn_options):
        self.command = command
        self.stop_event = stop_event
        self.pause_event = pause_event
        self.accepts_input = accepts_input
        self.capture_stdout = capture_stdout or stdout_sink is not None
        self.stdout_sink = stdout_sink
        self.timeout_sec = timeout_sec
        self.idle_sec = idle_sec
        self.spawn_options = spawn_options
        self.proc = None
        self._close_job = None
        self._lease = None
        self._captures = []
        self._stdout = None
        self._stderr = None
        self._writer = None
        self._queue = Queue(maxsize=1)
        self._written = Queue(maxsize=1)
        self._started = self._activity = time.monotonic()

    def __enter__(self):
        self.check(wait_for_resume=True)
        options = dict(self.spawn_options)
        if os.name != "nt":
            options["start_new_session"] = True
        else:
            options.setdefault("creationflags", subprocess.CREATE_NO_WINDOW)
        self.proc = subprocess.Popen(
            self.command, stdin=subprocess.PIPE if self.accepts_input else subprocess.DEVNULL,
            stdout=subprocess.PIPE if self.capture_stdout else subprocess.DEVNULL,
            stderr=subprocess.PIPE, bufsize=0, **options
        )
        try:
            if os.name == "nt":
                self._close_job = _job_for_windows(self.proc)
                if self.proc.poll() is None:
                    from cot_core.orphan_utils import record_owned_process

                    try:
                        self._lease = record_owned_process(self.proc.pid)
                    except Exception:
                        if self._close_job is None and self.proc.poll() is None:
                            raise
            if self.proc.stdout is not None:
                self._stdout = _Capture(self.proc.stdout, self._touch, self.stdout_sink)
                self._captures.append(self._stdout)
            self._stderr = _Capture(self.proc.stderr, self._touch)
            self._captures.append(self._stderr)
            for capture in self._captures:
                capture.thread.start()
            if self.accepts_input:
                self._writer = threading.Thread(target=self._write_frames, daemon=True)
                self._writer.start()
        except BaseException:
            self._cleanup()
            raise
        return self

    def _touch(self):
        self._activity = time.monotonic()

    def check(self, *, wait_for_resume=False):
        if self.stop_event is not None and self.stop_event.is_set():
            raise ProcessStopped()
        if wait_for_resume and self.pause_event is not None and self.pause_event.is_set():
            paused_at = time.monotonic()
            while self.pause_event.is_set():
                if self.stop_event is None:
                    time.sleep(0.05)
                elif self.stop_event.wait(0.05):
                    raise ProcessStopped()
            self._started += time.monotonic() - paused_at
            self._touch()
        now = time.monotonic()
        if now - self._started > self.timeout_sec:
            raise ProcessTimedOut(f"{os.path.basename(self.command[0])} exceeded its {self.timeout_sec:g}s time limit.")
        if now - self._activity > self.idle_sec:
            raise ProcessTimedOut(f"{os.path.basename(self.command[0])} made no progress for {self.idle_sec:g}s.")

    def _write_frames(self):
        try:
            while True:
                frame = self._queue.get()
                if frame is _CLOSE_INPUT:
                    return
                data = memoryview(frame)
                while data:
                    consumed = self.proc.stdin.write(data)
                    if not consumed:
                        raise BrokenPipeError("Media process input closed")
                    self._touch()
                    data = data[consumed:]
                self._written.put(None)
        except OSError as exc:
            self._written.put(exc)
        finally:
            self.proc.stdin.close()

    def write(self, data):
        self.check(wait_for_resume=True)
        if self.proc.poll() is not None:
            raise BrokenPipeError("Media process closed before all frames were sent")
        self._queue.put_nowait(data)
        while True:
            self.check()
            try:
                error = self._written.get(timeout=0.05)
            except Empty:
                continue
            if error is not None:
                raise error
            return

    def finish(self):
        if self._writer is not None:
            self._queue.put_nowait(_CLOSE_INPUT)
        while self.proc.poll() is None:
            self.check()
            try:
                self.proc.wait(timeout=0.05)
            except subprocess.TimeoutExpired:
                continue
        for capture in self._captures:
            while capture.thread.is_alive():
                self.check()
                capture.thread.join(timeout=0.05)
        return subprocess.CompletedProcess(
            self.command, self.proc.returncode,
            self._stdout.tail().decode(errors="replace") if self._stdout else "",
            self.stderr_tail,
        )

    @property
    def stderr_tail(self):
        return self._stderr.tail().decode(errors="replace") if self._stderr else ""

    def _cleanup(self):
        if os.name == "nt":
            if self._close_job is not None:
                self._close_job()
            if self.proc.poll() is None:
                terminate_process(self.proc)
        else:
            # This group was created for this job only. Kill any descendants
            # retaining a pipe too, even after the original process exits.
            try:
                os.killpg(self.proc.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
        self.proc.wait(timeout=2)
        if self._lease is not None:
            self._lease.unlink(missing_ok=True)
        if self._writer is not None and self._writer.ident is not None:
            try:
                self._queue.put_nowait(_CLOSE_INPUT)
            except Full:
                pass
            self._writer.join(timeout=2)
        for capture in self._captures:
            if capture.thread.ident is not None:
                capture.thread.join(timeout=2)
        for stream in (self.proc.stdin, self.proc.stdout, self.proc.stderr):
            if stream is not None and not stream.closed:
                stream.close()

    def __exit__(self, exc_type, exc, traceback):
        try:
            self._cleanup()
        except (OSError, subprocess.TimeoutExpired) as cleanup_error:
            if exc is None:
                raise
            exc.add_note(f"Child cleanup also failed: {cleanup_error}")


def run_process(command, *, stop_event=None, pause_event=None, timeout_sec=RENDER_TIMEOUT,
                idle_sec=RENDER_IDLE_TIMEOUT, capture_stdout=True, stdout_sink=None, **spawn_options):
    """Run a non-frame job, preserving bounded stdout/stderr diagnostics."""
    with MediaProcess(command, stop_event=stop_event, pause_event=pause_event,
                      timeout_sec=timeout_sec, idle_sec=idle_sec,
                      capture_stdout=capture_stdout, stdout_sink=stdout_sink, **spawn_options) as process:
        return process.finish()

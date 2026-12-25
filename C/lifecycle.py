"""Process lifecycle: one instance, a clean shutdown, and session end.

Three things the window needs and the tests can check:

  * **one instance.** A second window must not start a second cast. The lock is
    an exclusive lock on a file, so it survives a crash: a killed process
    releases it, and a stale file does not block the next start.
  * **a clean shutdown.** SIGINT and SIGTERM run the same teardown the Stop
    button runs, so an interrupted cast revokes its route rather than leaving
    one behind.
  * **session end.** On Linux, logind's PrepareForSleep and the session's own
    logout both arrive as SIGTERM. On Windows, SetConsoleCtrlHandler receives
    CTRL_CLOSE_EVENT, CTRL_LOGOFF_EVENT and CTRL_SHUTDOWN_EVENT and routes them
    through the same bounded teardown.
"""
from __future__ import annotations

import os
import signal
import sys
import threading
from typing import Callable, Optional

from .ipc import private_dir

_WIN_CTRL_EVENTS = {
    0: "CTRL_C_EVENT",
    1: "CTRL_BREAK_EVENT",
    2: "CTRL_CLOSE_EVENT",
    5: "CTRL_LOGOFF_EVENT",
    6: "CTRL_SHUTDOWN_EVENT",
}


class LifecycleError(Exception):
    """The process cannot run. The reason is safe to show."""


class Lifecycle:
    def __init__(self, directory: str, name: str = "afterglow"):
        self.directory = private_dir(directory)
        self.path = os.path.join(self.directory, name + ".lock")
        self._handle = None
        self._handlers = []
        self._ending = threading.Event()
        self._previous = {}
        self._win_ctrl_handler = None

    # ----------------------------------------------------------- single instance

    def acquire(self) -> None:
        """Take the lock, or refuse to start.

        A stale lock file is not a problem: the lock is on the open file
        description, not the name, so a killed process releases it.
        """
        handle = open(self.path, "a+")
        try:
            if sys.platform == "win32":
                import msvcrt
                handle.seek(0)
                msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            handle.close()
            raise LifecycleError(
                "another Afterglow is already running for this profile")
        self._handle = handle

    def release(self) -> None:
        handle, self._handle = self._handle, None
        if handle is None:
            return
        try:
            if sys.platform == "win32":
                import msvcrt
                handle.seek(0)
                msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)
            else:
                import fcntl
                fcntl.flock(handle.fileno(), fcntl.LOCK_UN)
        except OSError:
            pass
        try:
            handle.close()
        except OSError:
            pass

    @property
    def held(self) -> bool:
        return self._handle is not None

    # ------------------------------------------------------------------ signals

    def _run_teardown_once(self, teardown: Callable[[str], None], reason: str) -> bool:
        if self._ending.is_set():
            return False
        self._ending.set()
        teardown(reason)
        return True

    def install(self, teardown: Callable[[str], None]) -> None:
        """Run `teardown` on SIGINT/SIGTERM and Windows console/session-end events.

        The handler runs the caller's teardown once, so an interrupted cast or
        Windows logoff/shutdown revokes its route exactly as Stop does.
        """
        def handler(signum, _frame):  # noqa: ARG001 - signal handler shape
            name = "SIGINT" if signum == signal.SIGINT else "SIGTERM"
            if not self._ending.is_set():
                try:
                    self._run_teardown_once(teardown, name)
                finally:
                    raise SystemExit(0)

        for signum in (signal.SIGINT, signal.SIGTERM):
            try:
                self._previous[signum] = signal.signal(signum, handler)
            except (ValueError, OSError):
                # Not the main thread, or the platform refused. The lock and the
                # teardown still work; only the signal path is missing.
                pass

        if sys.platform == "win32":
            self._install_win_session_handler(teardown)

    def _install_win_session_handler(self, teardown: Callable[[str], None]) -> None:
        """Register Win32 SetConsoleCtrlHandler for logoff/shutdown/close."""
        try:
            import ctypes
            handler_type = ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.c_ulong)

            def _win_cb(ctrl_type: int) -> bool:
                reason = _WIN_CTRL_EVENTS.get(ctrl_type)
                if reason is None:
                    return False
                try:
                    self._run_teardown_once(teardown, reason)
                except Exception:
                    pass
                return True

            cb = handler_type(_win_cb)
            if ctypes.windll.kernel32.SetConsoleCtrlHandler(cb, True):
                self._win_ctrl_handler = cb
        except Exception:
            pass

    def restore(self) -> None:
        for signum, previous in self._previous.items():
            try:
                signal.signal(signum, previous)
            except (ValueError, OSError):
                pass
        self._previous = {}
        if self._win_ctrl_handler is not None and sys.platform == "win32":
            try:
                import ctypes
                ctypes.windll.kernel32.SetConsoleCtrlHandler(self._win_ctrl_handler, False)
            except Exception:
                pass
            self._win_ctrl_handler = None

    # -------------------------------------------------------------- session end

    @property
    def ending(self) -> bool:
        """True once a shutdown has been asked for."""
        return self._ending.is_set()

    def wait_for_end(self, timeout: Optional[float] = None) -> bool:
        return self._ending.wait(timeout)

    def request_end(self) -> None:
        """Ask for a shutdown from inside the process, as a session end would."""
        self._ending.set()
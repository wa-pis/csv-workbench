"""Local macOS lifecycle evidence, independent of Qt and document contents."""

import atexit
import faulthandler
import json
import os
import platform
import re
import shutil
import sys
import tempfile
import threading
import time
import traceback
from datetime import UTC, datetime
from pathlib import Path

from csv_workbench import __version__

HISTORY_RUNS = 10
MAX_EXCEPTIONS = 20


def _private_file(path, mode):
    descriptor = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    try:
        return os.fdopen(descriptor, mode, **({'encoding': 'utf-8'} if mode == 'w' else {}))
    except BaseException:
        os.close(descriptor)
        raise


def _process_alive(pid):
    if pid == os.getpid():
        return True
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except (PermissionError, OverflowError):
        return True
    return True


def _prune_history(root):
    inactive = []
    for path in root.iterdir():
        match = re.fullmatch(r'run-([1-9][0-9]{0,9})-[a-zA-Z0-9_-]+', path.name)
        if match and not path.is_symlink() and path.is_dir():
            try:
                if not _process_alive(int(match[1])):
                    inactive.append((path.stat().st_mtime_ns, path))
            except OSError:
                continue
    for _, path in sorted(inactive, reverse=True)[HISTORY_RUNS:]:
        try:
            shutil.rmtree(path)
        except OSError:
            pass


class AppDiagnostics:
    def __init__(self, root, mode='normal'):
        metadata = {
            'ppid': os.getppid(), 'version': __version__, 'mode': mode,
            'executable': sys.executable, 'entrypoint': str(Path(sys.argv[0]).resolve()),
            'frozen': bool(getattr(sys, 'frozen', False)), 'python': platform.python_version(),
            'arch': platform.machine(),
        }
        root = Path(root)
        root.mkdir(parents=True, exist_ok=True, mode=0o700)
        self.run_dir = Path(tempfile.mkdtemp(prefix=f'run-{os.getpid()}-', dir=root))
        self.events_path = self.run_dir / 'events.jsonl'
        self.fault_path = self.run_dir / 'native-fault.log'
        self._events = self._fault = None
        try:
            self._events = _private_file(self.events_path, 'w')
            self._fault = _private_file(self.fault_path, 'wb')
        except BaseException:
            for stream in (self._events, self._fault):
                if stream is not None:
                    try:
                        stream.close()
                    except OSError:
                        pass
            shutil.rmtree(self.run_dir, ignore_errors=True)
            raise
        self._lock = threading.RLock()
        self._started = time.monotonic()
        self._closed = False
        self._exceptions = 0
        self._return_code = None
        self._write_failed = False
        self._previous_sys_hook = sys.excepthook
        self._previous_thread_hook = threading.excepthook
        self._owns_fault_handler = False
        preexisting = faulthandler.is_enabled()
        if not preexisting:
            try:
                faulthandler.enable(file=self._fault, all_threads=True)
                self._owns_fault_handler = True
            except (OSError, RuntimeError):
                pass
        self.record(
            'startup', **metadata, native_fault_capture=self._owns_fault_handler,
            faulthandler_preexisting=preexisting,
        )
        sys.excepthook = self._sys_exception
        threading.excepthook = self._thread_exception
        atexit.register(self._on_exit)
        try:
            _prune_history(root)
        except OSError:
            pass

    def record(self, event, **fields):
        with self._lock:
            if self._closed:
                return
            record = dict(utc=datetime.now(UTC).isoformat(), pid=os.getpid(),
                          elapsed_seconds=time.monotonic() - self._started,
                          event=event, **fields)
            try:
                self._events.write(json.dumps(record, ensure_ascii=True) + '\n')
                self._events.flush()
            except (OSError, ValueError):
                self._write_failed = True

    def _exception(self, event, exception_type, tb):
        with self._lock:
            self._exceptions += 1
            if self._exceptions == MAX_EXCEPTIONS + 1:
                self.record('exception_limit_reached', limit=MAX_EXCEPTIONS)
            if self._exceptions > MAX_EXCEPTIONS:
                return
            # Frame summaries omit source lines, exception messages and local variables.
            stack = [{'filename': frame.filename[:1024], 'line': frame.lineno,
                      'function': frame.name[:128]}
                     for frame in traceback.extract_tb(tb, limit=-40)]
            self.record(event,
                        exception_type=f'{exception_type.__module__}.{exception_type.__name__}'[:256],
                        stack=stack)

    def _sys_exception(self, exception_type, exception, tb):
        try:
            self._exception('python_exception', exception_type, tb)
        except Exception:  # noqa: BLE001 - Diagnostics must not replace the application's error.
            self._write_failed = True
        finally:
            self._previous_sys_hook(exception_type, exception, tb)

    def _thread_exception(self, args):
        try:
            self._exception('thread_exception', args.exc_type, args.exc_traceback)
        except Exception:  # noqa: BLE001 - Diagnostics must not replace the thread's error.
            self._write_failed = True
        finally:
            self._previous_thread_hook(args)

    def main_returned(self, code):
        self._return_code = code
        self.record('main_returned', return_code=code)

    def _on_exit(self):
        self.record('process_exit', phase='atexit', return_code=self._return_code,
                    python_exceptions=self._exceptions, write_failed=self._write_failed)
        # Keep the native descriptor alive through interpreter and Qt finalization.

    def close(self):
        """Test teardown; close nested instances in reverse creation order."""
        with self._lock:
            if self._closed:
                return
            atexit.unregister(self._on_exit)
            if sys.excepthook == self._sys_exception:
                sys.excepthook = self._previous_sys_hook
            if threading.excepthook == self._thread_exception:
                threading.excepthook = self._previous_thread_hook
            if self._owns_fault_handler:
                faulthandler.disable()
            self._closed = True
            for stream in (self._events, self._fault):
                try:
                    stream.close()
                except OSError:
                    pass


def start_diagnostics(mode='normal'):
    if sys.platform != 'darwin':
        return None
    try:
        return AppDiagnostics(Path.home() / 'Library' / 'Logs' / 'CSV Workbench', mode)
    except (OSError, RuntimeError):
        return None

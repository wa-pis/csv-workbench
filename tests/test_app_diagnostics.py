"""Lifecycle evidence stays useful without logging document contents or requiring Qt."""

import faulthandler
import json
import os
import signal
import stat
import subprocess
import sys
import threading
import time
from datetime import datetime

import pytest

from csv_workbench import __version__, app_diagnostics, main


def read_events(path):
    if not path.exists():
        return []
    return [json.loads(line) for line in path.read_text().splitlines(keepends=True)
            if line.endswith('\n')]


@pytest.fixture
def diagnostics(tmp_path):
    instances = []

    def create(**kwargs):
        instance = app_diagnostics.AppDiagnostics(tmp_path / 'logs', **kwargs)
        instances.append(instance)
        return instance

    yield create
    for instance in reversed(instances):
        instance.close()


def captured_exception(depth=0):
    def raise_error(remaining):
        private_local = 'private cell value and SQL text'
        if remaining:
            return raise_error(remaining - 1)
        raise RuntimeError(private_local)

    try:
        raise_error(depth)
    except RuntimeError as error:
        return type(error), error, error.__traceback__


def test_startup_is_private_and_files_are_restricted(diagnostics, monkeypatch, tmp_path):
    entrypoint = tmp_path / 'launcher'
    monkeypatch.setattr(sys, 'argv', [str(entrypoint), 'private-document.csv', 'secret SQL'])
    monkeypatch.setattr(sys, 'frozen', True, raising=False)
    diag = diagnostics(mode='accessibility-smoke')

    startup, = read_events(diag.events_path)
    assert startup['event'] == 'startup'
    assert datetime.fromisoformat(startup['utc']).utcoffset().total_seconds() == 0
    assert startup['pid'] == os.getpid()
    assert startup['ppid'] == os.getppid()
    assert startup['version'] == __version__
    assert startup['executable'] == sys.executable
    assert startup['entrypoint'] == str(entrypoint.resolve())
    assert startup['frozen'] is True
    assert startup['python'] and startup['arch']
    assert startup['mode'] == 'accessibility-smoke'
    assert startup['elapsed_seconds'] >= 0
    assert diag.run_dir.name.startswith(f'run-{os.getpid()}-')
    assert diag.events_path.parent == diag.fault_path.parent == diag.run_dir
    contents = diag.events_path.read_text() + diag.fault_path.read_text()
    assert 'private-document.csv' not in contents
    assert 'secret SQL' not in contents
    assert 'argv' not in startup
    if os.name != 'nt':
        assert stat.S_IMODE(diag.events_path.stat().st_mode) == 0o600
        assert stat.S_IMODE(diag.fault_path.stat().st_mode) == 0o600


def test_exception_hooks_preserve_traceback_and_forward_without_values(diagnostics, monkeypatch):
    previous_sys, previous_thread = [], []
    monkeypatch.setattr(sys, 'excepthook', lambda *args: previous_sys.append(args))
    monkeypatch.setattr(threading, 'excepthook', previous_thread.append)
    diag = diagnostics()
    exception = captured_exception(depth=60)
    sys.excepthook(*exception)
    thread_args = threading.ExceptHookArgs((*exception, threading.current_thread()))
    threading.excepthook(thread_args)

    assert previous_sys == [exception]
    assert previous_thread == [thread_args]
    records = read_events(diag.events_path)[1:]
    assert [record['event'] for record in records] == ['python_exception', 'thread_exception']
    for record in records:
        assert record['exception_type'] == 'builtins.RuntimeError'
        assert len(record['stack']) == 40
        assert all(set(frame) == {'filename', 'line', 'function'} for frame in record['stack'])
        assert all(frame['line'] > 0 and frame['filename'] and frame['function']
                   for frame in record['stack'])
    assert 'private cell value and SQL text' not in diag.events_path.read_text()
    assert 'private_local' not in diag.events_path.read_text()


def test_exception_limit_is_shared_and_does_not_hide_shutdown(diagnostics, monkeypatch):
    forwarded = []
    monkeypatch.setattr(sys, 'excepthook', lambda *args: forwarded.append(args))
    monkeypatch.setattr(threading, 'excepthook', forwarded.append)
    diag = diagnostics()
    exception = captured_exception()
    args = threading.ExceptHookArgs((*exception, threading.current_thread()))
    for index in range(25):
        if index % 2:
            threading.excepthook(args)
        else:
            sys.excepthook(*exception)
    diag.main_returned(7)
    diag._on_exit()

    records = read_events(diag.events_path)
    assert len(forwarded) == 25
    assert sum(record['event'] in {'python_exception', 'thread_exception'}
               for record in records) == 20
    assert [record['limit'] for record in records
            if record['event'] == 'exception_limit_reached'] == [20]
    assert records[-2]['event'] == 'main_returned'
    assert records[-2]['return_code'] == 7
    assert records[-1]['event'] == 'process_exit'
    assert records[-1]['phase'] == 'atexit'
    assert records[-1]['return_code'] == 7
    assert records[-1]['python_exceptions'] == 25


def test_two_runs_use_distinct_files_and_explicit_close_restores_hooks(diagnostics):
    previous_sys, previous_thread = sys.excepthook, threading.excepthook
    first, second = diagnostics(), diagnostics()
    first.record('first_only')
    second.record('second_only')
    assert first.run_dir != second.run_dir
    assert [record['event'] for record in read_events(first.events_path)] == [
        'startup', 'first_only']
    assert [record['event'] for record in read_events(second.events_path)] == [
        'startup', 'second_only']

    second.close()
    first.close()
    first.close()
    first.record('after_close')
    assert sys.excepthook == previous_sys
    assert threading.excepthook == previous_thread
    assert [record['event'] for record in read_events(first.events_path)] == [
        'startup', 'first_only']


def test_close_preserves_hooks_installed_by_another_owner(diagnostics, monkeypatch):
    diag = diagnostics()
    sys_hook, thread_hook = lambda *args: None, lambda args: None
    monkeypatch.setattr(sys, 'excepthook', sys_hook)
    monkeypatch.setattr(threading, 'excepthook', thread_hook)
    diag.close()
    assert sys.excepthook is sys_hook
    assert threading.excepthook is thread_hook


@pytest.mark.parametrize('preexisting', [False, True])
def test_native_fault_handler_ownership(diagnostics, monkeypatch, preexisting):
    calls = []
    monkeypatch.setattr(faulthandler, 'is_enabled', lambda: preexisting)
    monkeypatch.setattr(faulthandler, 'enable', lambda **kwargs: calls.append(('enable', kwargs)))
    monkeypatch.setattr(faulthandler, 'disable', lambda: calls.append(('disable', {})))
    diag = diagnostics()
    startup, = read_events(diag.events_path)
    assert startup['faulthandler_preexisting'] is preexisting
    assert startup['native_fault_capture'] is not preexisting
    if not preexisting:
        assert calls == [('enable', {'file': diag._fault, 'all_threads': True})]
    diag.close()
    assert [call[0] for call in calls] == ([] if preexisting else ['enable', 'disable'])


def test_logging_write_failure_does_not_mask_exception_or_hook(diagnostics, monkeypatch):
    forwarded = []
    monkeypatch.setattr(sys, 'excepthook', lambda *args: forwarded.append(args))
    diag = diagnostics()

    def fail_write(_text):
        raise OSError('disk full')

    monkeypatch.setattr(diag._events, 'write', fail_write)
    exception = captured_exception()
    diag.record('cannot_write')
    sys.excepthook(*exception)
    diag.main_returned(0)
    diag._on_exit()
    assert forwarded == [exception]


def test_capture_failure_still_forwards_both_exception_hooks(diagnostics, monkeypatch):
    sys_calls, thread_calls = [], []
    previous_sys = lambda *args: sys_calls.append(args)
    previous_thread = thread_calls.append
    monkeypatch.setattr(sys, 'excepthook', previous_sys)
    monkeypatch.setattr(threading, 'excepthook', previous_thread)
    diag = diagnostics()

    def failed_capture(*args):
        raise RuntimeError('diagnostics metadata unavailable')

    monkeypatch.setattr(diag, '_exception', failed_capture)
    exception = captured_exception()
    args = threading.ExceptHookArgs((*exception, threading.current_thread()))
    sys.excepthook(*exception)
    threading.excepthook(args)
    assert sys_calls == [exception]
    assert thread_calls == [args]
    diag.close()
    assert sys.excepthook is previous_sys
    assert threading.excepthook is previous_thread


def test_start_diagnostics_uses_mac_log_directory_and_fails_open(monkeypatch, tmp_path):
    monkeypatch.setattr(app_diagnostics.sys, 'platform', 'darwin')
    monkeypatch.setattr(app_diagnostics.Path, 'home', lambda: tmp_path)
    calls = []

    def unavailable(root, mode):
        calls.append((root, mode))
        raise OSError('read-only filesystem')

    monkeypatch.setattr(app_diagnostics, 'AppDiagnostics', unavailable)
    assert app_diagnostics.start_diagnostics('smoke') is None
    assert calls == [(tmp_path / 'Library' / 'Logs' / 'CSV Workbench', 'smoke')]
    monkeypatch.setattr(app_diagnostics.sys, 'platform', 'linux')
    assert app_diagnostics.start_diagnostics() is None
    assert len(calls) == 1


def test_unwritable_log_root_leaves_exception_handlers_unchanged(monkeypatch, tmp_path):
    monkeypatch.setattr(app_diagnostics.sys, 'platform', 'darwin')
    monkeypatch.setattr(app_diagnostics.Path, 'home', lambda: tmp_path)
    (tmp_path / 'Library').write_text('a file prevents log-directory creation')
    previous_sys, previous_thread = sys.excepthook, threading.excepthook
    native_enabled = faulthandler.is_enabled()
    assert app_diagnostics.start_diagnostics() is None
    assert sys.excepthook is previous_sys
    assert threading.excepthook is previous_thread
    assert faulthandler.is_enabled() is native_enabled


@pytest.mark.parametrize('failure', ['first_fdopen', 'second_fdopen', 'second_open'])
def test_partial_log_setup_closes_descriptors_and_leaves_app_untouched(
        monkeypatch, tmp_path, failure):
    monkeypatch.setattr(app_diagnostics.sys, 'platform', 'darwin')
    monkeypatch.setattr(app_diagnostics.Path, 'home', lambda: tmp_path)
    real_open, real_fdopen = os.open, os.fdopen
    descriptors, streams = [], []

    def open_file(path, *args, **kwargs):
        if failure == 'second_open' and os.fspath(path).endswith('native-fault.log'):
            raise PermissionError('cannot create second log')
        return real_open(path, *args, **kwargs)

    def open_stream(descriptor, *args, **kwargs):
        descriptors.append(descriptor)
        if (failure == 'first_fdopen' and len(descriptors) == 1
                or failure == 'second_fdopen' and len(descriptors) == 2):
            raise OSError('cannot wrap log descriptor')
        stream = real_fdopen(descriptor, *args, **kwargs)
        streams.append(stream)
        return stream

    monkeypatch.setattr(app_diagnostics.os, 'open', open_file)
    monkeypatch.setattr(app_diagnostics.os, 'fdopen', open_stream)
    previous_sys, previous_thread = sys.excepthook, threading.excepthook
    native_enabled = faulthandler.is_enabled()
    assert app_diagnostics.start_diagnostics() is None
    assert sys.excepthook is previous_sys
    assert threading.excepthook is previous_thread
    assert faulthandler.is_enabled() is native_enabled
    assert descriptors
    assert all(stream.closed for stream in streams)
    for descriptor in descriptors:
        with pytest.raises(OSError):
            os.fstat(descriptor)
    assert not list((tmp_path / 'Library' / 'Logs' / 'CSV Workbench').glob('run-*'))


def test_retention_keeps_recent_inactive_and_all_live_runs(tmp_path, monkeypatch, diagnostics):
    root = tmp_path / 'logs'
    root.mkdir()
    old = []
    for index in range(3):
        path = root / f'run-{800001 + index}-old{index}'
        path.mkdir()
        (path / 'events.jsonl').write_text('interrupted JSON is not process evidence')
        os.utime(path, ns=(index + 1, index + 1))
        old.append(path)
    live = root / 'run-800004-live'
    protected = root / 'run-800005-protected'
    unrelated = root / 'unrelated-directory'
    for path in (live, protected, unrelated):
        path.mkdir()
    outside = tmp_path / 'outside'
    outside.mkdir()
    (outside / 'keep').write_text('keep')
    link = root / 'run-800006-link'
    if os.name != 'nt':
        link.symlink_to(outside, target_is_directory=True)

    def process_probe(pid, sig):
        assert sig == 0
        if pid in {os.getpid(), 800004}:
            return
        if pid == 800005:
            raise PermissionError
        raise ProcessLookupError

    monkeypatch.setattr(app_diagnostics, 'HISTORY_RUNS', 2)
    monkeypatch.setattr(app_diagnostics.os, 'kill', process_probe)
    diagnostics()
    assert not old[0].exists()
    assert all(path.exists() for path in (*old[1:], live, protected, unrelated))
    assert (outside / 'keep').read_text() == 'keep'
    if os.name != 'nt':
        assert link.is_symlink()


def test_retention_does_not_probe_own_pid_or_delete_malformed_pid_runs(
        tmp_path, monkeypatch, diagnostics):
    root = tmp_path / 'logs'
    root.mkdir()
    names = ('run-9999999999-overflow', 'run-999999999999999999999999-malformed', 'run-0-zero')
    for name in names:
        path = root / name
        path.mkdir()
        (path / 'keep').write_text('keep')
    probes = []

    def process_probe(pid, sig):
        assert sig == 0
        assert pid != os.getpid(), 'Never send os.kill to the current process on Windows'
        assert pid == 9999999999, 'Malformed names must not be interpreted as process IDs'
        probes.append(pid)
        raise OverflowError('PID does not fit the operating-system representation')

    monkeypatch.setattr(app_diagnostics, 'HISTORY_RUNS', 0)
    monkeypatch.setattr(app_diagnostics.os, 'kill', process_probe)
    diagnostics()
    assert probes == [9999999999]
    assert all((root / name / 'keep').read_text() == 'keep' for name in names)


@pytest.mark.parametrize('failure', [False, True])
def test_main_starts_diagnostics_before_run_and_preserves_outcome(monkeypatch, failure):
    calls = []

    class Diagnostics:
        def record(self, event, **fields):
            calls.append((event, fields))

        def main_returned(self, code):
            calls.append(('main_returned', code))

    diag = Diagnostics()

    def start(mode):
        calls.append(('start', mode))
        return diag

    def run(active):
        assert active is diag
        assert calls == [('start', 'normal')]
        calls.append(('run',))
        if failure:
            raise RuntimeError('private main exception')
        return 9

    monkeypatch.setattr(sys, 'argv', ['csv-workbench'])
    monkeypatch.setattr(main, 'start_diagnostics', start)
    monkeypatch.setattr(main, '_run', run)
    if failure:
        with pytest.raises(RuntimeError, match='private main exception'):
            main.main()
        assert calls[-1] == ('main_raised', {'exception_type': 'RuntimeError'})
    else:
        assert main.main() == 9
        assert calls[-1] == ('main_returned', 9)


CHILD_SETUP = '''
import os
import sys
import threading
import time
from pathlib import Path
from csv_workbench.app_diagnostics import AppDiagnostics
diag = AppDiagnostics(Path(sys.argv[1]))
'''


def child_environment():
    environment = dict(os.environ)
    environment.pop('PYTHONFAULTHANDLER', None)
    environment.pop('CSV_WORKBENCH_KEY_LOG', None)
    return environment


def test_importing_entrypoint_does_not_initialize_qt_or_csv_engine():
    result = subprocess.run(
        [sys.executable, '-c', '''
import sys
from csv_workbench import main
assert not any(name.startswith('PySide6') for name in sys.modules)
assert 'csv_workbench.ui' not in sys.modules
assert 'csv_workbench.core' not in sys.modules
'''], env=child_environment(), capture_output=True, text=True, timeout=20, check=False)
    assert result.returncode == 0, result.stdout + result.stderr


@pytest.mark.parametrize('mode', ['smoke', 'normal'])
def test_real_offscreen_application_records_qt_lifecycle_with_isolated_settings(tmp_path, mode):
    script = '''
import sys
from pathlib import Path
from csv_workbench import main
from csv_workbench.app_diagnostics import AppDiagnostics

profile = Path(sys.argv[1])
mode = sys.argv[2]
def start(active_mode):
    diagnostics = AppDiagnostics(profile / 'logs', active_mode)
    from PySide6.QtCore import QSettings, QTimer
    from csv_workbench import ui
    ui.QSettings = lambda *args: QSettings(str(profile / 'settings.ini'), QSettings.Format.IniFormat)
    ui.MainWindow.recovery_root = property(lambda self: profile / 'recovery')
    if mode == 'normal':
        original_show = ui.WorkspaceWindow.show
        def show(window):
            original_show(window)
            QTimer.singleShot(0, window.close)
        ui.WorkspaceWindow.show = show
    return diagnostics

main.start_diagnostics = start
sys.argv = ['csv-workbench', '--smoke-test'] if mode == 'smoke' else ['csv-workbench']
raise SystemExit(main.main())
'''
    result = subprocess.run(
        [sys.executable, '-c', script, str(tmp_path), mode],
        env={**child_environment(), 'QT_QPA_PLATFORM': 'offscreen'},
        capture_output=True, text=True, timeout=60, check=False)
    assert result.returncode == 0, result.stdout + result.stderr
    run_dir, = (tmp_path / 'logs').glob('run-*')
    records = read_events(run_dir / 'events.jsonl')
    events = [record['event'] for record in records]
    required = ['startup', 'qt_create_start', 'qt_create_end', 'window_shown']
    if mode == 'normal':
        required.append('about_to_quit')
    required.extend(('main_returned', 'process_exit'))
    assert [events.index(event) for event in required] == sorted(events.index(event)
                                                                for event in required)
    assert records[0]['mode'] == mode
    qt_start, = [record for record in records if record['event'] == 'qt_create_start']
    qt_end, = [record for record in records if record['event'] == 'qt_create_end']
    assert qt_start['pyside'] and qt_start['qt']
    assert qt_end['platform'] == 'offscreen'
    assert records[-2]['event'] == 'main_returned'
    assert records[-2]['return_code'] == 0
    assert records[-1]['event'] == 'process_exit'
    assert records[-1]['return_code'] == 0
    assert records[-1]['python_exceptions'] == 0
    assert (run_dir / 'native-fault.log').read_text() == ''


@pytest.mark.parametrize('body,event,returncode', [
    ("diag.main_returned(0)", None, 0),
    ("raise RuntimeError('private child cell value')", 'python_exception', 1),
    ("""
def worker():
    raise ValueError('private child cell value')
thread = threading.Thread(target=worker)
thread.start()
thread.join()
diag.main_returned(0)
""", 'thread_exception', 0),
])
def test_subprocess_exit_records_real_hooks(tmp_path, body, event, returncode):
    result = subprocess.run(
        [sys.executable, '-c', CHILD_SETUP + body, str(tmp_path)],
        env=child_environment(), capture_output=True, text=True, timeout=20, check=False)
    assert result.returncode == returncode, result.stdout + result.stderr
    run_dir, = tmp_path.glob('run-*')
    records = read_events(run_dir / 'events.jsonl')
    assert records[0]['event'] == 'startup'
    assert records[0]['native_fault_capture'] is True
    assert records[-1]['event'] == 'process_exit'
    assert records[-1]['phase'] == 'atexit'
    if event:
        assert sum(record['event'] == event for record in records) == 1
    else:
        assert [record['event'] for record in records] == [
            'startup', 'main_returned', 'process_exit']
    assert 'private child cell value' not in (run_dir / 'events.jsonl').read_text()
    assert 'private child cell value' not in (run_dir / 'native-fault.log').read_text()


@pytest.mark.skipif(os.name == 'nt', reason='POSIX abort and resource limits')
def test_fatal_child_retains_native_stack_without_claiming_clean_exit(tmp_path):
    body = '''
import resource
resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
def abort_in_child():
    os.abort()
abort_in_child()
'''
    result = subprocess.run(
        [sys.executable, '-c', CHILD_SETUP + body, str(tmp_path)],
        env=child_environment(), capture_output=True, text=True, timeout=20, check=False)
    assert result.returncode == -signal.SIGABRT
    run_dir, = tmp_path.glob('run-*')
    assert [record['event'] for record in read_events(run_dir / 'events.jsonl')] == ['startup']
    fault = (run_dir / 'native-fault.log').read_text()
    assert 'Fatal Python error: Aborted' in fault
    assert 'abort_in_child' in fault
    assert 'File "<string>"' in fault


def test_main_return_is_recorded_while_non_daemon_worker_still_runs(tmp_path):
    release = tmp_path / 'release-worker'
    body = '''
release = Path(sys.argv[2])
def worker():
    while not release.exists():
        time.sleep(0.01)
    diag.record('worker_finished')
threading.Thread(target=worker).start()
diag.main_returned(0)
'''
    child = subprocess.Popen(
        [sys.executable, '-c', CHILD_SETUP + body, str(tmp_path), str(release)],
        env=child_environment(), stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    try:
        deadline = time.monotonic() + 15
        while time.monotonic() < deadline:
            runs = list(tmp_path.glob('run-*'))
            records = read_events(runs[0] / 'events.jsonl') if runs else []
            if any(record['event'] == 'main_returned' for record in records):
                break
            assert child.poll() is None, child.communicate()
            time.sleep(0.01)
        else:
            pytest.fail('Child did not return from main while worker was waiting')
        assert child.poll() is None
        assert not any(record['event'] == 'process_exit' for record in records)
        release.touch()
        stdout, stderr = child.communicate(timeout=15)
        assert child.returncode == 0, stdout + stderr
        events = [record['event'] for record in read_events(runs[0] / 'events.jsonl')]
        assert events == ['startup', 'main_returned', 'worker_finished', 'process_exit']
    finally:
        release.touch()
        if child.poll() is None:
            child.kill()
            child.communicate()

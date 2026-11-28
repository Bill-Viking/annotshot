"""Probe Find's native boundary and settle waits; no speed threshold."""
import sys
import threading
import time

from PySide6.QtTest import QTest

from annotshot import recent
from annotshot.scene import LEGACY_FORMATS
import test_s54_stage5_find as stage5
from test_s54_stage5_find import capture, query, window


def _settle_with(wait):
    # Copy of stage5.settle: only the deadline and final wait are varied.
    def settle(qapp, pane=None):
        deadline = time.monotonic() + 300
        while True:
            qapp.processEvents()
            if pane is None or not pane.find_pending():
                qapp.processEvents()
                return
            if time.monotonic() >= deadline:
                raise TimeoutError('Find did not settle in 300 seconds')
            wait()
    return settle


def test_probe9_native(window, qapp, monkeypatch):
    expected = 0
    for i in range(100):
        kind = ('pair', 'editable', 'png')[i % 3]
        capture(window, i, [('callout', 'needle')], kind,
                format=LEGACY_FORMATS[0] if i % 2 else 'annotshot')
        expected += kind != 'png'
    pane, store = window.recent, window.recent_store
    pane.refresh()
    qwait_settle = _settle_with(lambda: QTest.qWait(5))
    monkeypatch.setattr(stage5, 'settle', qwait_settle)

    def fresh_query():
        # setText('needle') alone is a no-op after the first search. Clear
        # and settle OUTSIDE the measurement so every query emits textChanged
        # and schedules its own real worker, with the same literal needle.
        pane.find.clear()
        stage5.settle(qapp, pane)

    fresh_query()
    native = recent._windows_native() if sys.platform == 'win32' else None
    window_thread = threading.get_ident()
    per_thread = {}
    stats_lock = threading.Lock()

    def timed(method):
        def call(*args, **kwargs):
            ident = threading.get_ident()
            start = time.perf_counter()
            try:
                return method(*args, **kwargs)
            finally:
                elapsed = time.perf_counter() - start
                # Never hold this lock across a native call (ctypes releases
                # the GIL). Retain separate counters for every actual thread.
                with stats_lock:
                    counts = per_thread.setdefault(ident, [0, 0.0])
                    counts[0] += 1
                    counts[1] += elapsed
        return call

    # A: wrap only this one ordinary pane Find, including result delivery.
    with monkeypatch.context() as native_patch:
        if native is not None:
            for name in ('open', 'info', 'close', 'read_at', 'names'):
                native_patch.setattr(native, name, timed(getattr(native, name)))
        a = len(query(window, qapp, 'needle'))
    if native is None:
        print('NATIVE not on this system', flush=True)
    else:
        window_n, window_s = per_thread.get(window_thread, (0, 0.0))
        worker_n = sum(n for ident, (n, _) in per_thread.items()
                       if ident != window_thread)
        worker_s = sum(s for ident, (_, s) in per_thread.items()
                       if ident != window_thread)
        worker_ms = 1000 * worker_s / worker_n if worker_n else 0.0
        window_ms = 1000 * window_s / window_n if window_n else 0.0
        print(f'NATIVE worker n={worker_n} mean={worker_ms:.3f} ms | '
              f'window n={window_n} mean={window_ms:.3f} ms', flush=True)

    # B: synchronous on the test/window thread, with no native wrappers.
    start = time.perf_counter()
    direct, _skipped = store.find_annotations('needle', threading.Event())
    print(f'DIRECT 100: {time.perf_counter() - start:.3f} s', flush=True)
    b = len(direct)

    # C and D: same query and ordinary drawing; only the settle wait differs.
    monkeypatch.setattr(stage5, 'settle', _settle_with(lambda: time.sleep(0.005)))
    fresh_query()
    start = time.perf_counter()
    c = len(query(window, qapp, 'needle'))
    print(f'SETTLE-SLEEP: {time.perf_counter() - start:.3f} s', flush=True)

    monkeypatch.setattr(stage5, 'settle', qwait_settle)
    fresh_query()
    start = time.perf_counter()
    d = len(query(window, qapp, 'needle'))
    print(f'SETTLE-QWAIT: {time.perf_counter() - start:.3f} s', flush=True)

    assert a == b == c == d == expected

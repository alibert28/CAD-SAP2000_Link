"""Instrumentación opcional y aislada de las operaciones COM.

CAD_SAP_PROFILE_DIR=directorio habilita informes JSON por operación. Nunca
captura argumentos, rutas de proyecto, proxies COM ni datos del modelo.
La instrumentación no modifica la semántica de sincronización o de errores.
"""
from __future__ import annotations

from contextlib import contextmanager
from contextvars import ContextVar
from datetime import datetime, timezone
from functools import wraps
import json
import os
from pathlib import Path
from time import perf_counter_ns
from uuid import uuid4

_active = ContextVar('cad_sap_profile', default=None)


def _output_dir():
    value = os.environ.get('CAD_SAP_PROFILE_DIR', '').strip()
    return Path(value).expanduser() if value else None


def _save(profile):
    directory = _output_dir()
    if directory is None:
        return
    try:
        directory.mkdir(parents=True, exist_ok=True)
        destination = directory / ('cad_sap_' + uuid4().hex + '.json')
        # Exclusive creation prevents collision/overwrite. Diagnostic failures
        # must never turn a successful structural operation into a failure.
        with destination.open('x', encoding='utf-8') as fh:
            json.dump(profile, fh, ensure_ascii=False, indent=2)
    except OSError:
        pass


@contextmanager
def operation(name):
    """Collect one report per top-level operation, safe for concurrent STA threads."""
    if _output_dir() is None:
        yield
        return
    if _active.get() is not None:
        with phase(name):
            yield
        return
    profile = {'schema': 1, 'operation': name,
               'timestamp_utc': datetime.now(timezone.utc).isoformat(),
               'status': 'ok', 'stages': []}
    token = _active.set(profile)
    started = perf_counter_ns()
    try:
        try:
            yield
        except BaseException as exc:
            profile['status'] = 'error'
            profile['error_type'] = type(exc).__name__
            raise
    finally:
        profile['total_ms'] = round((perf_counter_ns() - started) / 1e6, 3)
        _active.reset(token)
        _save(profile)


@contextmanager
def phase(name):
    profile = _active.get()
    if profile is None:
        yield
        return
    started = perf_counter_ns()
    try:
        try:
            yield
        except BaseException as exc:
            status = 'error'
            error_type = type(exc).__name__
            raise
        else:
            status = 'ok'
            error_type = None
    finally:
        entry = {'stage': name,
                 'duration_ms': round((perf_counter_ns() - started) / 1e6, 3),
                 'status': status}
        if error_type is not None:
            entry['error_type'] = error_type
        profile['stages'].append(entry)


def measured(name):
    """Instrument an existing function without changing its signature/output."""
    def decorate(func):
        @wraps(func)
        def wrapper(*args, **kwargs):
            with phase(name):
                return func(*args, **kwargs)
        return wrapper
    return decorate


def profiled(name):
    """Create an opt-in report for a public synchronous entrypoint."""
    def decorate(func):
        @wraps(func)
        def wrapper(*args, **kwargs):
            with operation(name):
                return func(*args, **kwargs)
        return wrapper
    return decorate

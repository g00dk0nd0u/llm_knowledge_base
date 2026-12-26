"""Regression for atomic replacement/cleanup while a traceback keeps handles alive."""
from __future__ import annotations

import sqlite3
from pathlib import Path

import pytest

from tools.query_core import build, project_pdf_update
from tools.query_core.errors import QueryCoreError
from tools.query_core.fixtures import build_synthetic_fixture


@pytest.fixture
def tracked_connections(monkeypatch):
    opened = []
    real_connect = sqlite3.connect

    class TrackedConnection(sqlite3.Connection):
        closed = False
        def close(self):
            super().close()
            self.closed = True

    def connect(*args, **kwargs):
        connection = real_connect(*args, **kwargs, factory=TrackedConnection)
        opened.append(connection)
        return connection

    monkeypatch.setattr(sqlite3, "connect", connect)
    yield opened
    for connection in opened:
        if not connection.closed:
            connection.close()


def test_failed_build_releases_connection_and_preserves_previous_snapshot(
    tmp_path: Path, monkeypatch, tracked_connections
):
    output = tmp_path / "previous.sqlite"
    output.write_bytes(b"existing published bytes")
    def fail(*_):
        raise QueryCoreError("deliberate validation failure")
    monkeypatch.setattr(build, "_metadata", fail)
    with pytest.raises(QueryCoreError, match="deliberate validation failure") as exception:
        build.build_database({}, output)
    # Keep the traceback alive: refcounting/GC is not a valid release mechanism.
    assert exception.traceback
    assert tracked_connections and all(c.closed for c in tracked_connections)
    assert output.read_bytes() == b"existing published bytes"
    assert not list(tmp_path.glob(".previous.sqlite.*"))


def test_table_capability_read_closes_connection_before_replacement(tmp_path: Path, tracked_connections):
    _, database = build_synthetic_fixture(tmp_path)
    assert project_pdf_update._has_pdf_table_capability(database)
    assert tracked_connections and all(c.closed for c in tracked_connections)
    database.replace(tmp_path / "renamed.sqlite")

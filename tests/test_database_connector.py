"""Behavior tests for the ACPs-native read-only SQLite connector."""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path

import pytest

from acps_connector_database import (
    CAPABILITIES,
    CONNECTOR,
    ConnectorError,
    ConnectorInputError,
    ConnectorUnavailableError,
)

REPO_ROOT = Path(__file__).resolve().parents[1]
QUERY = "deerflow.database.query"
LIST_TABLES = "deerflow.database.list_tables"


@pytest.fixture
def db_path(tmp_path):
    path = tmp_path / "app.sqlite"
    conn = sqlite3.connect(path)
    conn.executescript(
        """
        CREATE TABLE users (id INTEGER PRIMARY KEY, name TEXT, email TEXT);
        INSERT INTO users (id, name, email) VALUES
            (1, 'Ada', 'ada@example.com'),
            (2, 'Grace', 'grace@example.com');
        CREATE TABLE audit_log (id INTEGER PRIMARY KEY, message TEXT);
        INSERT INTO audit_log (id, message) VALUES (1, 'boot');
        CREATE VIEW active_users AS SELECT id, name FROM users;
        """
    )
    conn.commit()
    conn.close()
    return path


@pytest.fixture
def database(monkeypatch, db_path):
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{db_path}")
    return db_path


def _rows_on_disk(db_path: Path):
    conn = sqlite3.connect(db_path)
    try:
        users = conn.execute("SELECT id, name FROM users ORDER BY id").fetchall()
        tables = conn.execute(
            "SELECT name FROM sqlite_master WHERE type = 'table' ORDER BY name"
        ).fetchall()
        return users, tables
    finally:
        conn.close()


def test_capabilities_match_the_manifest_contract():
    manifest = json.loads((REPO_ROOT / "acps-connector.json").read_text(encoding="utf-8"))
    assert manifest["connector_id"] == "deerflow.database"
    assert manifest["entrypoint"] == "acps_connector_database:CONNECTOR"
    assert manifest["capabilities"] == CAPABILITIES == CONNECTOR.capabilities()
    assert sorted(capability["id"] for capability in manifest["capabilities"]) == [
        LIST_TABLES,
        QUERY,
    ]
    for capability in manifest["capabilities"]:
        assert capability["id"].startswith("deerflow.database.")
        assert capability["input_schema"]["type"] == "object"
        assert len(capability["allowed_purposes"]) >= 2


def test_capabilities_returns_a_defensive_copy():
    first = CONNECTOR.capabilities()
    first[0]["allowed_purposes"].append("tampered")
    first[0]["input_schema"]["properties"].clear()
    assert CONNECTOR.capabilities() == CAPABILITIES


def test_select_returns_columns_and_rows(database):
    result = CONNECTOR.invoke(
        QUERY, {"sql": "SELECT id, name FROM users ORDER BY id"}
    )

    assert result == {
        "columns": ["id", "name"],
        "rows": [[1, "Ada"], [2, "Grace"]],
        "row_count": 2,
        "truncated": False,
    }


def test_trailing_semicolon_is_tolerated(database):
    result = CONNECTOR.invoke(QUERY, {"sql": "SELECT COUNT(*) AS n FROM users;"})

    assert result["rows"] == [[2]]
    assert result["columns"] == ["n"]


def test_parameters_are_bound_not_interpolated(database):
    result = CONNECTOR.invoke(
        QUERY, {"sql": "SELECT name FROM users WHERE id = ?", "params": [2]}
    )

    assert result == {
        "columns": ["name"],
        "rows": [["Grace"]],
        "row_count": 1,
        "truncated": False,
    }


def test_read_only_cte_select_is_allowed(database):
    result = CONNECTOR.invoke(
        QUERY,
        {"sql": "WITH counts AS (SELECT COUNT(*) AS n FROM users) SELECT n FROM counts"},
    )

    assert result["rows"] == [[2]]


def test_rows_are_capped_and_truncation_is_reported(database):
    result = CONNECTOR.invoke(
        QUERY, {"sql": "SELECT id, name FROM users ORDER BY id", "max_rows": 1}
    )

    assert result["columns"] == ["id", "name"]
    assert result["rows"] == [[1, "Ada"]]
    assert result["row_count"] == 1
    assert result["truncated"] is True


def test_safe_read_only_pragma_is_allowed(database):
    result = CONNECTOR.invoke(QUERY, {"sql": "PRAGMA table_info('users')"})

    assert result["columns"] == ["cid", "name", "type", "notnull", "dflt_value", "pk"]
    assert result["row_count"] == 3
    name_row = next(row for row in result["rows"] if row[1] == "name")
    assert name_row[2] == "TEXT"


def test_list_tables_reports_tables_and_views(database):
    result = CONNECTOR.invoke(LIST_TABLES, {})

    assert result == {
        "tables": [
            {"name": "audit_log", "type": "table"},
            {"name": "users", "type": "table"},
            {"name": "active_users", "type": "view"},
        ]
    }


def test_list_tables_rejects_unknown_fields(database):
    with pytest.raises(ConnectorInputError):
        CONNECTOR.invoke(LIST_TABLES, {"schema": "main"})


def test_blob_values_are_base64_encoded(database):
    result = CONNECTOR.invoke(QUERY, {"sql": "SELECT X'00FF' AS blob"})

    assert result["rows"] == [["base64:AP8="]]


@pytest.mark.parametrize(
    "sql",
    [
        "INSERT INTO users (id, name) VALUES (3, 'Mallory')",
        "UPDATE users SET name = 'Mallory'",
        "DELETE FROM users",
        "DROP TABLE users",
        "CREATE TABLE evil (id INTEGER)",
        "ALTER TABLE users ADD COLUMN x TEXT",
        "ATTACH DATABASE ':memory:' AS other",
        "DETACH DATABASE main",
        "VACUUM",
        "REINDEX",
        "EXPLAIN SELECT 1",
        "SELECT 1; DELETE FROM users",
        "SELECT 1; SELECT 2",
        "SELECT 1 -- trailing comment",
        "SELECT 1 /* block comment */",
        "PRAGMA writable_schema = ON",
        "PRAGMA journal_mode = WAL",
        "PRAGMA query_only = OFF",
        "WITH ghost AS (SELECT 1) DELETE FROM users",
        "WITH ghost AS (SELECT 1) INSERT INTO users (id, name) VALUES (99, 'x')",
        "SELECT load_extension('evil.so')",
    ],
)
def test_write_and_dangerous_statements_are_rejected(database, db_path, sql):
    with pytest.raises(ConnectorError):
        CONNECTOR.invoke(QUERY, {"sql": sql})

    users, tables = _rows_on_disk(db_path)
    assert users == [(1, "Ada"), (2, "Grace")]
    assert tables == [("audit_log",), ("users",)]


@pytest.mark.parametrize(
    "payload",
    [
        {},
        {"sql": 5},
        {"sql": ""},
        {"sql": "   "},
        {"sql": "SELECT 1", "params": "not a list"},
        {"sql": "SELECT 1", "params": [{"a": 1}]},
        {"sql": "SELECT 1", "params": [b"bytes"]},
        {"sql": "SELECT 1", "max_rows": 0},
        {"sql": "SELECT 1", "max_rows": 1001},
        {"sql": "SELECT 1", "max_rows": True},
        {"sql": "SELECT 1", "max_rows": "5"},
        {"sql": "SELECT 1", "extra": 1},
        "not a dict",
        None,
    ],
)
def test_invalid_payloads_are_rejected(database, payload):
    with pytest.raises(ConnectorInputError):
        CONNECTOR.invoke(QUERY, payload)


def test_oversized_sql_is_rejected(database):
    with pytest.raises(ConnectorInputError):
        CONNECTOR.invoke(QUERY, {"sql": "SELECT 1 " + " " * 10_000})


def test_missing_database_url_is_capability_unavailable(monkeypatch):
    monkeypatch.delenv("DATABASE_URL", raising=False)

    with pytest.raises(ConnectorUnavailableError) as excinfo:
        CONNECTOR.invoke(QUERY, {"sql": "SELECT 1"})

    assert excinfo.value.code == "CAPABILITY_UNAVAILABLE"
    assert str(excinfo.value).startswith("CAPABILITY_UNAVAILABLE:")


def test_empty_database_url_is_capability_unavailable(monkeypatch):
    monkeypatch.setenv("DATABASE_URL", "   ")

    with pytest.raises(ConnectorUnavailableError):
        CONNECTOR.invoke(QUERY, {"sql": "SELECT 1"})


def test_nonexistent_database_file_is_unavailable(monkeypatch, tmp_path):
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{tmp_path / 'missing.sqlite'}")

    with pytest.raises(ConnectorUnavailableError):
        CONNECTOR.invoke(QUERY, {"sql": "SELECT 1"})


@pytest.mark.parametrize(
    "dsn",
    [
        "postgresql://user:password@localhost/db",
        "mysql://user:password@localhost/db",
        ":memory:",
        "sqlite:///:memory:",
        "sqlite:///",
        "sqlite:///tmp/x.db?mode=rw",
    ],
)
def test_unsupported_or_unsafe_dsn_is_unavailable(monkeypatch, dsn):
    monkeypatch.setenv("DATABASE_URL", dsn)

    with pytest.raises(ConnectorUnavailableError):
        CONNECTOR.invoke(QUERY, {"sql": "SELECT 1"})


def test_plain_sqlite_file_path_is_supported(monkeypatch, db_path):
    monkeypatch.setenv("DATABASE_URL", str(db_path))

    result = CONNECTOR.invoke(QUERY, {"sql": "SELECT name FROM users WHERE id = 1"})

    assert result["rows"] == [["Ada"]]


def test_unknown_capability_is_rejected(database):
    with pytest.raises(ConnectorInputError):
        CONNECTOR.invoke("deerflow.database.not_a_capability", {})

"""ACPs-native connector: read-only SQL queries over a local SQLite database.

A native rewrite of DeerFlow's former ``database`` capability.  It uses the
Python standard library ``sqlite3`` module and exposes the ACPs connector
object ``CONNECTOR`` with ``capabilities()`` and ``invoke(capability_id,
payload)``.  It does not define a network service or any protocol server; the
shared runtime imports it in-process.

Configuration (read on every invoke, never accepted as payload fields):

* ``DATABASE_URL`` - ``sqlite:////absolute/path.db``, ``sqlite:///relative.db``
  or a plain local SQLite file path.  Only local SQLite files are supported;
  ``:memory:``, query strings and other database schemes are refused.

Read-only guarantees (defence in depth):

1. Only one statement is accepted; a trailing semicolon is tolerated, any
   other semicolon is refused.  SQL comments are refused.
2. Only ``SELECT``, ``WITH`` and an allowlist of read-only ``PRAGMA``
   statements (``table_info``, ``table_xinfo``, ``table_list``, ``index_list``,
   ``index_info``, ``index_xinfo``, ``foreign_key_list``, ``database_list``)
   pass the statement gate; all other keywords are refused.
3. The file is opened through SQLite's ``mode=ro`` URI and ``query_only`` is
   enabled, so the engine itself refuses writes.
4. A SQLite authorizer allows only SELECT/READ/FUNCTION/RECURSIVE actions and
   the allowlisted read-only PRAGMAs; everything else is denied.

Limitations: a semicolon or comment marker inside a string literal is also
refused.  Bind values with ``params`` instead of interpolating them.
"""

from __future__ import annotations

import base64
import copy
import math
import os
import re
import sqlite3
from pathlib import Path
from typing import Any

CONNECTOR_ID = "deerflow.database"
VERSION = "0.1.0"

QUERY = "deerflow.database.query"
LIST_TABLES = "deerflow.database.list_tables"
DEFAULT_MAX_ROWS = 100
MAX_ROWS = 1000
MAX_SQL_CHARS = 10_000
MAX_PARAMS = 100

_READ_ACTIONS = frozenset(
    {
        sqlite3.SQLITE_SELECT,
        sqlite3.SQLITE_READ,
        sqlite3.SQLITE_FUNCTION,
        getattr(sqlite3, "SQLITE_RECURSIVE", 33),
    }
)
_SAFE_PRAGMAS = frozenset(
    {
        "table_info",
        "table_xinfo",
        "table_list",
        "index_list",
        "index_info",
        "index_xinfo",
        "foreign_key_list",
        "database_list",
    }
)
_PRAGMA_RE = re.compile(
    r"(?is)^PRAGMA\s+(?:[a-z_][a-z0-9_]*\.)?([a-z_][a-z0-9_]*)\s*"
    r"(?:\(\s*([a-z0-9_'\"\.\- ]+?)\s*\))?\s*$"
)

CAPABILITIES: list[dict[str, Any]] = [
    {
        "id": QUERY,
        "title": "只读 SQL 查询",
        "description": (
            "对配置的本地 SQLite 数据库执行一条只读 SELECT / WITH ... SELECT / "
            "白名单 PRAGMA，返回 columns、rows、row_count 与 truncated。"
            "拒绝写入、多语句、注释、ATTACH 与非白名单 PRAGMA。"
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "sql": {
                    "type": "string",
                    "minLength": 1,
                    "maxLength": MAX_SQL_CHARS,
                    "description": "单条只读 SQL；使用 params 绑定值，不要拼接字面量",
                },
                "params": {
                    "type": "array",
                    "items": {"type": ["string", "number", "integer", "boolean", "null"]},
                    "maxItems": MAX_PARAMS,
                    "description": "按顺序绑定到 ? 占位符的参数",
                },
                "max_rows": {
                    "type": "integer",
                    "minimum": 1,
                    "maximum": MAX_ROWS,
                    "default": DEFAULT_MAX_ROWS,
                    "description": "最多返回的行数（1-1000），默认 100",
                },
            },
            "required": ["sql"],
            "additionalProperties": False,
        },
        "allowed_purposes": ["data.analytics.read", "ops.reporting"],
        "max_data_class": "sensitive_personal",
        "allow_raw_sensitive": False,
        "retention_days": 7,
    },
    {
        "id": LIST_TABLES,
        "title": "列出 SQLite 数据表",
        "description": "列出配置的 SQLite 数据库中的用户表与视图（名称与类型），不读取行数据。",
        "input_schema": {"type": "object", "properties": {}, "additionalProperties": False},
        "allowed_purposes": ["data.schema.inspect", "ops.reporting"],
        "max_data_class": "internal",
        "allow_raw_sensitive": False,
        "retention_days": 7,
    },
]


class ConnectorError(RuntimeError):
    """A query failed or was refused; the runtime records it and fails closed."""


class ConnectorInputError(ConnectorError, ValueError):
    """The payload or capability id violates the declared contract."""


class ConnectorUnavailableError(ConnectorError):
    """Required configuration/credential is missing; no query was run."""

    code = "CAPABILITY_UNAVAILABLE"

    def __init__(self, message: str) -> None:
        super().__init__(f"CAPABILITY_UNAVAILABLE: {message}")


def _require_object(payload: Any) -> dict[str, Any]:
    if not isinstance(payload, dict):
        raise ConnectorInputError("payload must be a JSON object")
    return payload


def _reject_unknown(payload: dict[str, Any], allowed: set[str] | frozenset[str]) -> None:
    unknown = sorted(set(payload) - set(allowed))
    if unknown:
        raise ConnectorInputError(f"unknown field(s): {', '.join(unknown)}")


def _database_path() -> Path:
    dsn = os.environ.get("DATABASE_URL", "").strip()
    if not dsn:
        raise ConnectorUnavailableError(
            "database connector is not configured: set DATABASE_URL to a sqlite:/// DSN or a SQLite file path"
        )
    if dsn.startswith("sqlite:///"):
        raw = dsn[len("sqlite:///"):]
        if not raw or "?" in raw or "#" in raw:
            raise ConnectorUnavailableError(
                "DATABASE_URL must name a local SQLite file without query parameters"
            )
        path = Path(raw)
    elif "://" in dsn:
        raise ConnectorUnavailableError(
            "DATABASE_URL must be a sqlite:/// DSN or a local SQLite file path"
        )
    else:
        if dsn == ":memory:" or "?" in dsn or "#" in dsn:
            raise ConnectorUnavailableError(
                "DATABASE_URL must name a local SQLite file without query parameters"
            )
        path = Path(dsn)
    path = path.expanduser()
    if not path.is_file():
        raise ConnectorUnavailableError("SQLite database file was not found")
    return path.resolve()


def _validate_sql(sql: Any) -> str:
    if not isinstance(sql, str):
        raise ConnectorInputError("sql must be a string")
    if not sql.strip():
        raise ConnectorInputError("sql must not be empty")
    if len(sql) > MAX_SQL_CHARS:
        raise ConnectorInputError(f"sql must be at most {MAX_SQL_CHARS} characters")
    text = sql.strip()
    if text.endswith(";"):
        text = text[:-1].rstrip()
    if ";" in text:
        raise ConnectorInputError("only one SQL statement is allowed")
    if "--" in text or "/*" in text or "*/" in text:
        raise ConnectorInputError("SQL comments are not allowed")
    match = re.match(r"(?i)^([a-z]+)\b", text)
    keyword = match.group(1).upper() if match else ""
    if keyword in ("SELECT", "WITH"):
        return text
    if keyword == "PRAGMA":
        pragma = _PRAGMA_RE.match(text)
        if pragma is None or pragma.group(1).lower() not in _SAFE_PRAGMAS:
            raise ConnectorInputError(
                "only read-only PRAGMA table_info/table_list/index_list/database_list statements are allowed"
            )
        return text
    raise ConnectorInputError(
        "only read-only SELECT, WITH ... SELECT or allowlisted PRAGMA statements are allowed"
    )


def _validate_params(raw: Any) -> list[Any]:
    if raw is None:
        return []
    if not isinstance(raw, list):
        raise ConnectorInputError("params must be an array")
    if len(raw) > MAX_PARAMS:
        raise ConnectorInputError(f"params must contain at most {MAX_PARAMS} values")
    values: list[Any] = []
    for value in raw:
        if value is None or isinstance(value, (bool, int, float, str)):
            values.append(value)
        else:
            raise ConnectorInputError(
                "params values must be string, number, boolean or null"
            )
    return values


def _max_rows(payload: dict[str, Any]) -> int:
    raw = payload.get("max_rows", DEFAULT_MAX_ROWS)
    if isinstance(raw, bool) or not isinstance(raw, int):
        raise ConnectorInputError(
            f"max_rows must be an integer between 1 and {MAX_ROWS}"
        )
    if not 1 <= raw <= MAX_ROWS:
        raise ConnectorInputError(
            f"max_rows must be an integer between 1 and {MAX_ROWS}"
        )
    return raw


def _authorizer(action, arg1, arg2, database, source):  # noqa: ANN001 - sqlite3 callback
    if action in _READ_ACTIONS:
        return sqlite3.SQLITE_OK
    if action == sqlite3.SQLITE_PRAGMA and isinstance(arg1, str) and arg1.lower() in _SAFE_PRAGMAS:
        return sqlite3.SQLITE_OK
    return sqlite3.SQLITE_DENY


def _cell(value: Any) -> Any:
    if isinstance(value, (bytes, bytearray, memoryview)):
        return "base64:" + base64.b64encode(bytes(value)).decode("ascii")
    if isinstance(value, float) and not math.isfinite(value):
        return None
    return value


def _run_query(sql: str, params: list[Any], max_rows: int) -> dict[str, Any]:
    path = _database_path()
    uri = f"{path.as_uri()}?mode=ro"
    try:
        connection = sqlite3.connect(uri, uri=True, timeout=5)
    except sqlite3.Error:
        raise ConnectorUnavailableError("SQLite database is unavailable") from None
    try:
        connection.execute("PRAGMA query_only = ON")
        connection.set_authorizer(_authorizer)
        try:
            cursor = connection.execute(sql, params)
            description = cursor.description
            if description is None:
                raise ConnectorError("SQLite returned no result set for the statement")
            columns = [str(entry[0]) for entry in description]
            fetched = cursor.fetchmany(max_rows + 1)
        except sqlite3.DatabaseError as exc:
            message = str(exc)
            if "not authorized" in message.lower():
                raise ConnectorError(
                    "SQL statement rejected: only read-only queries are allowed"
                ) from None
            raise ConnectorError(f"SQLite rejected the query: {message}") from None
    finally:
        connection.close()
    truncated = len(fetched) > max_rows
    rows = [[_cell(value) for value in row] for row in fetched[:max_rows]]
    return {
        "columns": columns,
        "rows": rows,
        "row_count": len(rows),
        "truncated": truncated,
    }


def _query(payload: Any) -> dict[str, Any]:
    body = _require_object(payload)
    _reject_unknown(body, {"sql", "params", "max_rows"})
    sql = _validate_sql(body.get("sql"))
    params = _validate_params(body.get("params"))
    max_rows = _max_rows(body)
    return _run_query(sql, params, max_rows)


_TABLE_QUERY = (
    "SELECT name, type FROM sqlite_master "
    "WHERE type IN ('table', 'view') AND name NOT LIKE 'sqlite_%' "
    "ORDER BY type, name"
)


def _list_tables(payload: Any) -> dict[str, Any]:
    body = _require_object(payload)
    _reject_unknown(body, set())
    result = _run_query(_TABLE_QUERY, [], MAX_ROWS)
    return {"tables": [{"name": row[0], "type": row[1]} for row in result["rows"]]}


class Connector:
    """The ACPs connector object referenced by the manifest entrypoint."""

    connector_id = CONNECTOR_ID
    version = VERSION

    def capabilities(self) -> list[dict[str, Any]]:
        """Return a defensive copy of the declared capabilities."""
        return copy.deepcopy(CAPABILITIES)

    def invoke(self, capability_id: str, payload: dict) -> dict[str, Any]:
        """Run one read-only database capability against SQLite."""
        if capability_id == QUERY:
            return _query(payload)
        if capability_id == LIST_TABLES:
            return _list_tables(payload)
        raise ConnectorInputError(f"unknown capability: {capability_id!r}")


CONNECTOR = Connector()

from contextlib import contextmanager
import os
import sqlite3
import ssl
from urllib.parse import parse_qs, unquote, urlparse

import config

try:
    import pg8000.dbapi as pg_dbapi
    IntegrityError: tuple[type[Exception], ...] = (
        sqlite3.IntegrityError,
        pg_dbapi.IntegrityError,
    )
except ImportError:
    pg_dbapi = None
    IntegrityError = (sqlite3.IntegrityError,)

SQLITE_SCHEMA_PATH = os.path.join(
    os.path.dirname(os.path.abspath(__file__)), "schema.sql"
)
PG_SCHEMA_PATH = os.path.join(
    os.path.dirname(os.path.abspath(__file__)), "schema_pg.sql"
)


class RowMapping:
    """sqlite3.Row-compatible mapping for PostgreSQL rows."""

    def __init__(self, columns: list[str], values: tuple):
        self._columns = columns
        self._values = values
        self._index = {col: idx for idx, col in enumerate(columns)}

    def keys(self) -> list[str]:
        return list(self._columns)

    def __getitem__(self, key):
        if isinstance(key, int):
            return self._values[key]
        return self._values[self._index[key]]

    def get(self, key: str, default=None):
        idx = self._index.get(key)
        return self._values[idx] if idx is not None else default

    def __contains__(self, key: str) -> bool:
        return key in self._index

    def __len__(self) -> int:
        return len(self._values)


class _PgCursorWrapper:
    def __init__(self, cursor):
        self._cursor = cursor
        self._columns = (
            [desc[0] for desc in cursor.description]
            if cursor.description
            else []
        )

    def fetchone(self):
        row = self._cursor.fetchone()
        if row is None:
            return None
        return RowMapping(self._columns, row)

    def fetchall(self):
        rows = self._cursor.fetchall()
        return [RowMapping(self._columns, r) for r in rows]


def translate_qmarks_to_pg(sql: str) -> str:
    """Translate SQLite '?' bind placeholders to '%s' outside single-quoted literals."""
    out: list[str] = []
    in_single_quote = False
    i = 0
    n = len(sql)
    while i < n:
        ch = sql[i]
        if ch == "'":
            out.append(ch)
            if in_single_quote and i + 1 < n and sql[i + 1] == "'":
                out.append("'")
                i += 2
                continue
            in_single_quote = not in_single_quote
        elif ch == "?" and not in_single_quote:
            out.append("%s")
        else:
            out.append(ch)
        i += 1
    return "".join(out)


def _split_sql_statements(script: str) -> list[str]:
    stmts: list[str] = []
    buf: list[str] = []
    in_single = False
    i = 0
    n = len(script)
    while i < n:
        ch = script[i]
        if ch == "'":
            buf.append(ch)
            if in_single and i + 1 < n and script[i + 1] == "'":
                buf.append("'")
                i += 2
                continue
            in_single = not in_single
        elif ch == ";" and not in_single:
            stmt = "".join(buf).strip()
            if stmt:
                stmts.append(stmt)
            buf = []
        else:
            buf.append(ch)
        i += 1
    tail = "".join(buf).strip()
    if tail:
        stmts.append(tail)
    return stmts


class DBConnection:
    """Unified SQLite / PostgreSQL connection wrapper."""

    def __init__(self, backend: str, raw_conn):
        self.backend = backend
        self._conn = raw_conn
        self._in_tx = False

    def _run_pg_cursor(self, pg_sql: str, params_tuple: tuple):
        cur = self._conn.cursor()
        if self._in_tx or not params_tuple:
            cur.execute(pg_sql, params_tuple)
            return cur
        # Pin one PgBouncer backend across pg8000's multi-SYNC Parse/Describe/Bind flow.
        tx_cur = self._conn.cursor()
        tx_cur.execute("BEGIN;")
        try:
            cur.execute(pg_sql, params_tuple)
            tx_cur.execute("COMMIT;")
        except Exception:
            try:
                tx_cur.execute("ROLLBACK;")
            except Exception:
                pass
            raise
        return cur

    def execute(self, sql: str, params=()):
        if self.backend == "sqlite":
            return self._conn.execute(sql, params)
        pg_sql = translate_qmarks_to_pg(sql)
        cur = self._run_pg_cursor(pg_sql, tuple(params))
        return _PgCursorWrapper(cur)

    def insert_returning_id(self, sql: str, params=()) -> int:
        if self.backend == "sqlite":
            cur = self._conn.execute(sql, params)
            return int(cur.lastrowid)
        base_sql = sql.strip().rstrip(";")
        pg_sql = translate_qmarks_to_pg(f"{base_sql} RETURNING id;")
        cur = self._run_pg_cursor(pg_sql, tuple(params))
        row = cur.fetchone()
        return int(row[0])

    def executescript(self, sql_text: str) -> None:
        if self.backend == "sqlite":
            self._conn.executescript(sql_text)
            return
        cur = self._conn.cursor()
        for stmt in _split_sql_statements(sql_text):
            cur.execute(stmt)
        self._conn.commit()

    def close(self) -> None:
        self._conn.close()


def _connect_postgres(database_url: str) -> DBConnection:
    if pg_dbapi is None:
        raise RuntimeError(
            "pg8000 package is required when DATABASE_URL is configured."
        )
    parsed = urlparse(database_url)
    if parsed.scheme not in ("postgres", "postgresql"):
        raise ValueError("DATABASE_URL must start with postgres:// or postgresql://")

    qs = parse_qs(parsed.query)
    sslmode = (qs.get("sslmode", [""])[0] or "").lower()
    host = parsed.hostname or "localhost"
    port = parsed.port or 5432
    user = unquote(parsed.username or "")
    password = unquote(parsed.password or "")
    database = parsed.path.lstrip("/")

    connect_kwargs: dict = {
        "user": user,
        "password": password,
        "host": host,
        "port": port,
        "database": database,
        "timeout": 10,
    }
    if sslmode == "require" or (
        sslmode != "disable" and host not in ("localhost", "127.0.0.1")
    ):
        connect_kwargs["ssl_context"] = ssl.create_default_context()

    raw = pg_dbapi.connect(**connect_kwargs)
    raw.autocommit = True
    return DBConnection("postgres", raw)


def get_connection(
    db_path: str | None = None,
    database_url: str | None = None,
    testing: bool = False,
) -> DBConnection:
    """Open a configured SQLite or PostgreSQL connection."""
    backend, target, _ = config.resolve_storage_target(
        db_path=db_path, database_url=database_url, testing=testing
    )
    if backend == "postgres":
        return _connect_postgres(target)

    if target != ":memory:":
        parent = os.path.dirname(os.path.abspath(target))
        if parent:
            os.makedirs(parent, exist_ok=True)
    raw = sqlite3.connect(target, timeout=10.0, isolation_level=None)
    raw.row_factory = sqlite3.Row
    raw.execute("PRAGMA foreign_keys = ON;")
    raw.execute("PRAGMA busy_timeout = 5000;")
    if target != ":memory:":
        raw.execute("PRAGMA journal_mode = WAL;")
        raw.execute("PRAGMA synchronous = NORMAL;")
    return DBConnection("sqlite", raw)


@contextmanager
def transaction(conn: DBConnection):
    """Execute a block inside an atomic serialized transaction."""
    if conn._in_tx:
        yield conn
        return

    conn._in_tx = True
    if conn.backend == "sqlite":
        conn._conn.execute("BEGIN IMMEDIATE;")
        try:
            yield conn
            conn._conn.execute("COMMIT;")
        except Exception:
            conn._conn.execute("ROLLBACK;")
            raise
        finally:
            conn._in_tx = False
    else:
        cur = conn._conn.cursor()
        cur.execute("BEGIN;")
        try:
            cur.execute("SELECT pg_advisory_xact_lock(2601040079);")
            yield conn
            cur.execute("COMMIT;")
        except Exception:
            try:
                cur.execute("ROLLBACK;")
            except Exception:
                pass
            raise
        finally:
            conn._in_tx = False


def init_db(
    db_path: str | None = None,
    database_url: str | None = None,
    testing: bool = False,
) -> None:
    """Create tables and indexes if they do not exist."""
    conn = get_connection(
        db_path=db_path, database_url=database_url, testing=testing
    )
    schema_path = PG_SCHEMA_PATH if conn.backend == "postgres" else SQLITE_SCHEMA_PATH
    try:
        with open(schema_path, "r", encoding="utf-8") as f:
            schema_sql = f.read()
        conn.executescript(schema_sql)
    finally:
        conn.close()


def ensure_initialized(
    db_path: str | None = None,
    database_url: str | None = None,
    allow_seed: bool = True,
    testing: bool = False,
) -> None:
    """Initialize schema and optionally seed demo data once under an atomic lock."""
    init_db(db_path=db_path, database_url=database_url, testing=testing)
    if not allow_seed:
        return
    conn = get_connection(
        db_path=db_path, database_url=database_url, testing=testing
    )
    try:
        with transaction(conn):
            row = conn.execute("SELECT COUNT(*) AS cnt FROM members;").fetchone()
            if int(row["cnt"]) == 0:
                from seed import seed_database
                seed_database(conn)
    finally:
        conn.close()

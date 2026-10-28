"""Local, READ-ONLY Postgres explorer: connect with a password, browse tables, run SQL, chart results.

Runs only on this PC (127.0.0.1). The password is kept in this process's memory only — never
written to disk, never sent anywhere except to the database. Every query runs in a read-only
transaction with a 30 s timeout, so nothing can be changed by mistake.

Start:  ./run.sh   then open http://127.0.0.1:8765  (needs the company VPN for the vibecraft database)
"""
import datetime as dt
import decimal
import json
import os
import threading
import time
import uuid

import psycopg2
import uvicorn
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse

HERE = os.path.dirname(os.path.abspath(__file__))
PORT = int(os.getenv("DBX_PORT", "8765"))
MAX_ROWS_CAP = 5000
STATEMENT_TIMEOUT_MS = 30000

app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
_lock = threading.Lock()
_conn_args = None          # connection settings incl. password (memory only)
_conn = None               # one live connection, reused; re-opened if it drops


@app.middleware("http")
async def _only_this_page(request: Request, call_next):
    # Other websites open in the browser must not be able to drive this API: every API call must
    # carry a custom header (a cross-site page can't send it without a CORS pre-flight, which we never allow).
    if request.url.path.startswith("/api/") and request.headers.get("x-dbx") != "1":
        return JSONResponse({"detail": "forbidden"}, status_code=403)
    return await call_next(request)


def _open():
    global _conn
    a = _conn_args
    _conn = psycopg2.connect(
        host=a["host"], port=a["port"], dbname=a["dbname"], user=a["user"], password=a["password"],
        sslmode=a["sslmode"], connect_timeout=10, application_name="dbexplorer-readonly",
        options=f"-c default_transaction_read_only=on -c statement_timeout={STATEMENT_TIMEOUT_MS}")
    _conn.autocommit = False
    return _conn


def _cursor_run(sql, params=None, max_rows=1000):
    """Run one statement read-only; returns (columns, rows, total_fetched_flag)."""
    global _conn
    if _conn_args is None:
        raise HTTPException(400, "Not connected")
    with _lock:
        for attempt in (1, 2):
            try:
                conn = _conn if (_conn is not None and not _conn.closed) else _open()
                with conn.cursor() as cur:
                    cur.execute(sql, params)
                    if cur.description is None:
                        conn.rollback()
                        return [], [], False
                    cols = [d[0] for d in cur.description]
                    rows = cur.fetchmany(max_rows + 1)
                conn.rollback()           # read-only: never commit anything
                return cols, rows[:max_rows], len(rows) > max_rows
            except (psycopg2.OperationalError, psycopg2.InterfaceError) as e:
                _conn = None              # dropped connection: reconnect once
                if attempt == 2:
                    raise HTTPException(502, f"Connection problem: {e}".strip())
            except psycopg2.Error as e:
                try:
                    _conn.rollback()
                except Exception:
                    _conn = None
                raise HTTPException(400, (e.pgerror or str(e)).strip())


def _cell(v):
    if v is None or isinstance(v, (bool, int, float, str)):
        return v
    if isinstance(v, decimal.Decimal):
        return float(v)
    if isinstance(v, (dt.datetime, dt.date, dt.time)):
        return v.isoformat()
    if isinstance(v, (bytes, memoryview)):
        b = bytes(v)
        return f"<{len(b)} bytes>"
    if isinstance(v, uuid.UUID):
        return str(v)
    if isinstance(v, (dict, list)):
        return json.dumps(v, default=str)
    return str(v)


@app.get("/")
def index():
    return FileResponse(os.path.join(HERE, "index.html"), headers={"Cache-Control": "no-store"})


def _args_from_url(url):
    from urllib.parse import urlparse, unquote, parse_qs
    u = urlparse(url.strip())
    if u.scheme not in ("postgres", "postgresql") or not u.hostname:
        raise HTTPException(400, "Paste a URL like postgresql://user:password@host:5432/dbname")
    return {"host": u.hostname, "port": u.port or 5432, "dbname": unquote(u.path.lstrip("/")),
            "user": unquote(u.username or ""), "password": unquote(u.password or ""),
            "sslmode": parse_qs(u.query).get("sslmode", ["require"])[0]}


def _args_from_body(b):
    """Login details from the login page: either a pasted URL or the manual fields."""
    if (b.get("url") or "").strip():
        return _args_from_url(b["url"])
    return {"host": (b.get("host") or "").strip(), "port": int(b.get("port") or 5432),
            "dbname": (b.get("dbname") or "").strip(), "user": (b.get("user") or "").strip(),
            "password": b.get("password") or "", "sslmode": b.get("sslmode") or "require"}


@app.post("/api/connect")
async def connect(request: Request):
    global _conn_args, _conn
    args = _args_from_body(await request.json())
    if not all((args["host"], args["dbname"], args["user"], args["password"])):
        raise HTTPException(400, "Host, database, user and password are required")
    with _lock:
        if _conn is not None:
            try: _conn.close()
            except Exception: pass
        _conn, _conn_args = None, args
        try:
            c = _open()
            with c.cursor() as cur:
                cur.execute("select current_user, current_database(), version()")
                who, db, ver = cur.fetchone()
            c.rollback()
        except psycopg2.Error as e:
            _conn_args, _conn = None, None
            raise HTTPException(400, f"Could not connect: {str(e).strip()}")
    return {"ok": True, "user": who, "database": db, "version": ver.split(",")[0]}


@app.post("/api/list-databases")
async def list_databases(request: Request):
    """For the login page's Database dropdown: log in briefly, list the databases, log out."""
    args = _args_from_body(await request.json())
    if not all((args["host"], args["user"], args["password"])):
        raise HTTPException(400, "Fill host, user and password first")
    try:
        c = psycopg2.connect(host=args["host"], port=args["port"], dbname=args["dbname"] or "postgres",
                             user=args["user"], password=args["password"], sslmode=args["sslmode"],
                             connect_timeout=10, application_name="dbexplorer-readonly")
    except psycopg2.Error as e:
        raise HTTPException(400, f"Could not connect: {str(e).strip()}")
    try:
        with c.cursor() as cur:
            cur.execute("""select datname, has_database_privilege(datname, 'CONNECT')
                           from pg_database where not datistemplate order by datname""")
            return [{"name": n, "can_connect": ok} for n, ok in cur.fetchall()]
    finally:
        c.close()


@app.get("/api/databases")
def databases():
    cols, rows, _ = _cursor_run("""
        select datname as name, has_database_privilege(datname, 'CONNECT') as can_connect
        from pg_database where not datistemplate order by datname""", max_rows=MAX_ROWS_CAP)
    return [dict(zip(cols, r)) for r in rows]


@app.post("/api/use-db")
async def use_db(request: Request):
    """Switch to another database on the same server with the same login; on failure stay where we are."""
    global _conn_args, _conn
    name = ((await request.json()).get("dbname") or "").strip()
    if _conn_args is None:
        raise HTTPException(400, "Not connected")
    if not name:
        raise HTTPException(400, "Pick a database")
    with _lock:
        old_args, old_conn = _conn_args, _conn
        _conn_args, _conn = {**old_args, "dbname": name}, None
        try:
            _open()
        except psycopg2.Error as e:
            _conn_args, _conn = old_args, old_conn
            raise HTTPException(400, f"Could not open {name}: {str(e).strip()}")
        if old_conn is not None:
            try: old_conn.close()
            except Exception: pass
    return {"ok": True, "user": _conn_args["user"], "database": name}


@app.post("/api/disconnect")
def disconnect():
    global _conn_args, _conn
    with _lock:
        if _conn is not None:
            try: _conn.close()
            except Exception: pass
        _conn_args, _conn = None, None
    return {"ok": True}


@app.get("/api/status")
def status():
    if _conn_args is None:
        return {"connected": False}
    a = _conn_args
    return {"connected": True, "host": a["host"], "dbname": a["dbname"], "user": a["user"]}


@app.get("/api/tables")
def tables():
    cols, rows, _ = _cursor_run("""
        select c.relname as name, c.relkind as kind,
               greatest(c.reltuples, 0)::bigint as approx_rows,
               pg_size_pretty(pg_total_relation_size(c.oid)) as size,
               has_table_privilege(c.oid, 'SELECT') as readable
        from pg_class c join pg_namespace n on n.oid = c.relnamespace
        where n.nspname = 'public' and c.relkind in ('r', 'v', 'm', 'p')
        order by c.relname""", max_rows=MAX_ROWS_CAP)
    return [dict(zip(cols, [_cell(v) for v in r])) for r in rows]


@app.get("/api/columns")
def columns(table: str):
    cols, rows, _ = _cursor_run("""
        select column_name, data_type, is_nullable
        from information_schema.columns
        where table_schema = 'public' and table_name = %s
        order by ordinal_position""", (table,), max_rows=MAX_ROWS_CAP)
    return [dict(zip(cols, r)) for r in rows]


@app.post("/api/query")
async def query(request: Request):
    b = await request.json()
    sql = (b.get("sql") or "").strip().rstrip(";").strip()
    if not sql:
        raise HTTPException(400, "Write a query first")
    max_rows = max(1, min(int(b.get("max_rows") or 1000), MAX_ROWS_CAP))
    t0 = time.perf_counter()
    cols, rows, truncated = _cursor_run(sql, max_rows=max_rows)
    ms = round((time.perf_counter() - t0) * 1000)
    return {"columns": cols, "rows": [[_cell(v) for v in r] for r in rows],
            "truncated": truncated, "ms": ms}


if __name__ == "__main__":
    print(f"\n  DB explorer (read-only) -> http://127.0.0.1:{PORT}\n  Ctrl+C to stop. The password is kept in memory only.\n")
    uvicorn.run(app, host="127.0.0.1", port=PORT, log_level="warning")

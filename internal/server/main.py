"""climatewiz internal API: browse, preview and query the raw data bucket. Runs on Cloud Run behind Firebase Hosting
(/api/internal/** on climatewiz.shoonyaai.com). Every request needs a Firebase ID token from a Google sign-in with a
verified @shoonyaai.com address: an email-link
sign-in (Firebase reports it as "password", verified by the link sent to the inbox) or a Google account on that address. The service account can only read the one bucket.

Local run (no sign-in, your own gcloud credentials):  INTERNAL_DEV=1 uvicorn main:app --port 8787
"""
import io, json, os, re, threading, time

import duckdb, gcsfs
from fastapi import FastAPI, Header, HTTPException, Query
from fastapi.responses import JSONResponse, StreamingResponse
from google.auth.transport import requests as grequests
from google.cloud import storage
from google.oauth2 import id_token
from pydantic import BaseModel

BUCKET = os.environ.get("BUCKET", "lift-ai-platform-climatewiz-data")
ROOT = os.environ.get("ROOT", "raw/")
PROJECT = os.environ.get("FIREBASE_PROJECT", "lift-ai-platform")
DOMAIN = os.environ.get("ALLOWED_DOMAIN", "shoonyaai.com")
DEV = os.environ.get("INTERNAL_DEV") == "1"
MAX_ROWS, PREVIEW_ROWS, QUERY_SECONDS, MAX_FILE = 2000, 200, 50, 100 << 20
TABULAR = {".parquet": "read_parquet", ".csv": "read_csv_auto", ".tsv": "read_csv_auto", ".jsonl": "read_json_auto", ".ndjson": "read_json_auto"}
TEXT = {".txt", ".log", ".md", ".html", ".htm", ".xml", ".json", ".geojson", ".py", ".yaml", ".yml"}
MEDIA = {".pdf": "application/pdf", ".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".gif": "image/gif", ".svg": "image/svg+xml"}

app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
gcs = storage.Client()
bucket = gcs.bucket(BUCKET)
fs = gcsfs.GCSFileSystem()
_req = grequests.Request()


def user(authorization: str | None) -> str:
    if DEV: return "dev@" + DOMAIN
    if not authorization or not authorization.startswith("Bearer "): raise HTTPException(401, "Sign in first")
    try: c = id_token.verify_firebase_token(authorization[7:], _req, audience=PROJECT)
    except Exception: raise HTTPException(401, "Your sign-in has expired: sign in again")
    email = (c.get("email") or "").lower()
    if not (c.get("email_verified") and email.endswith("@" + DOMAIN) and c.get("firebase", {}).get("sign_in_provider") in ("password", "google.com")):
        raise HTTPException(403, f"Only verified @{DOMAIN} addresses can use this page")
    return email


def key(path: str) -> str:
    """Object name for a path relative to raw/ (no escaping the root)."""
    p = (path or "").lstrip("/")
    if ".." in p.split("/"): raise HTTPException(400, "Bad path")
    return ROOT + p


def gs(path: str) -> str: return f"gs://{BUCKET}/{key(path)}"


def ext(path: str) -> str: m = re.search(r"\.[A-Za-z0-9]+$", path); return m.group(0).lower() if m else ""


def con():
    c = duckdb.connect(config={"autoinstall_known_extensions": False, "autoload_known_extensions": False, "threads": 2, "memory_limit": "1500MB"})
    c.register_filesystem(fs)
    # Only the raw/ folder of the bucket: no local files, no other buckets or URLs, and no way to turn this off.
    c.execute(f"SET allowed_directories = ['gs://{BUCKET}/{ROOT}']"); c.execute("SET enable_external_access = false")
    c.execute("SET lock_configuration = true")
    return c


def run(c, sql: str, limit: int):
    timer = threading.Timer(QUERY_SECONDS, c.interrupt); timer.start(); t = time.time()
    try:
        r = c.execute(sql); cols = [d[0] for d in r.description]; rows = r.fetchmany(limit + 1)
    except duckdb.InterruptException: raise HTTPException(408, f"The query ran past {QUERY_SECONDS} s: add filters or a LIMIT")
    except duckdb.Error as e: raise HTTPException(400, str(e).split("\n")[0][:600])
    finally: timer.cancel()
    more = len(rows) > limit
    return dict(columns=cols, rows=[[cell(v) for v in row] for row in rows[:limit]], truncated=more, seconds=round(time.time() - t, 2))


def cell(v):
    if v is None or isinstance(v, (bool, int, str)): return v
    if isinstance(v, float): return v if v == v and abs(v) != float("inf") else None
    if isinstance(v, (bytes, bytearray)): return f"<{len(v)} bytes>"
    if isinstance(v, (list, dict, tuple)): s = json.dumps(v, default=str); return s if len(s) < 400 else s[:400] + "…"
    return str(v)


@app.middleware("http")
async def no_store(request, call_next):
    r = await call_next(request); r.headers["Cache-Control"] = "private, no-store"; r.headers["X-Robots-Tag"] = "noindex"; return r


@app.get("/api/internal/me")
def me(authorization: str | None = Header(None)):
    return {"email": user(authorization), "bucket": f"gs://{BUCKET}/{ROOT}"}


@app.get("/api/internal/ls")
def ls(prefix: str = "", authorization: str | None = Header(None)):
    user(authorization)
    p = key(prefix); p = p if p.endswith("/") else p + "/"
    it = gcs.list_blobs(BUCKET, prefix=p, delimiter="/")
    files = [dict(name=b.name[len(p):], size=b.size, updated=b.updated.isoformat()) for b in it if b.name != p]
    dirs = sorted(d[len(p):] for d in it.prefixes)
    return {"prefix": p[len(ROOT):], "dirs": dirs, "files": files}


@app.get("/api/internal/preview")
def preview(path: str, authorization: str | None = Header(None)):
    user(authorization)
    b = bucket.get_blob(key(path))
    if not b: raise HTTPException(404, "No such file")
    e, info = ext(path), dict(path=path, gs=gs(path), size=b.size, updated=b.updated.isoformat(), type=b.content_type)
    if e in TABULAR:
        c, src = con(), f"{TABULAR[e]}('{gs(path)}')"
        info["reader"] = src
        info["schema"] = [[r[0], r[1]] for r in c.execute(f"DESCRIBE SELECT * FROM {src}").fetchall()]
        if e == ".parquet": info["rows_total"] = c.execute(f"SELECT sum(num_rows) FROM parquet_file_metadata('{gs(path)}')").fetchone()[0]
        info |= run(c, f"SELECT * FROM {src} LIMIT {PREVIEW_ROWS}", PREVIEW_ROWS); info["kind"] = "table"
    elif e in TEXT or (b.content_type or "").startswith("text/"):
        raw = b.download_as_bytes(end=min(b.size, 400_000) - 1) if b.size else b""
        txt = raw.decode("utf-8", "replace")
        if e in (".json", ".geojson") and b.size <= 400_000:
            try: txt = json.dumps(json.loads(txt), indent=1)[:400_000]
            except ValueError: pass
        info |= dict(kind="text", text=txt, truncated=b.size > 400_000)
    elif e in MEDIA: info["kind"] = "media"
    else: info["kind"] = "binary"
    return info


@app.get("/api/internal/file")
def file(path: str, authorization: str | None = Header(None)):
    user(authorization)
    b = bucket.get_blob(key(path))
    if not b: raise HTTPException(404, "No such file")
    if b.size > MAX_FILE: raise HTTPException(413, f"Files over {MAX_FILE >> 20} MB are not served here: use gcloud storage cp {gs(path)} .")
    name = path.rsplit("/", 1)[-1]
    return StreamingResponse(io.BytesIO(b.download_as_bytes()), media_type=MEDIA.get(ext(path), "application/octet-stream"),
                             headers={"Content-Disposition": f'inline; filename="{name}"'})


class Q(BaseModel):
    sql: str
    limit: int = 500


READ_ONLY = {duckdb.StatementType.SELECT, duckdb.StatementType.EXPLAIN}


@app.post("/api/internal/query")
def query(q: Q, authorization: str | None = Header(None)):
    who = user(authorization)
    sql = q.sql.strip().rstrip(";")
    # raw('us/x.parquet') is shorthand for the full gs:// path of a file in the bucket
    sql = re.sub(r"raw\(\s*'([^']+)'\s*\)", lambda m: f"'{gs(m.group(1))}'", sql)
    c = con()
    try: st = c.extract_statements(sql)
    except duckdb.Error as e: raise HTTPException(400, str(e).split("\n")[0][:600])
    if len(st) != 1 or st[0].type not in READ_ONLY: raise HTTPException(400, "One read-only statement at a time (SELECT, WITH, DESCRIBE, SUMMARIZE, EXPLAIN)")
    print(json.dumps({"who": who, "sql": sql[:2000]}), flush=True)          # audit trail in Cloud Run logs
    return run(c, sql, max(1, min(q.limit, MAX_ROWS)))


@app.exception_handler(HTTPException)
def err(_, e: HTTPException): return JSONResponse({"error": e.detail}, status_code=e.status_code, headers={"Cache-Control": "private, no-store"})

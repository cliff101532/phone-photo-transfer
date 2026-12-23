"""Local photo inbox. Original bytes are kept; thumbnails are separate."""
from __future__ import annotations

import asyncio
import hashlib
import io
import ipaddress
import json
import logging
import mimetypes
import os
from pathlib import Path
import secrets
import shutil
import sqlite3
import subprocess
import warnings
from contextlib import asynccontextmanager, contextmanager
from datetime import datetime
from urllib.parse import unquote
from uuid import UUID, uuid4

from fastapi import FastAPI, HTTPException, Request, Query
from pydantic import BaseModel, Field
from fastapi.responses import FileResponse, Response
from fastapi.staticfiles import StaticFiles
from PIL import Image, ImageOps
from pillow_heif import register_heif_opener
import qrcode
from imageio_ffmpeg import get_ffmpeg_exe
from starlette.concurrency import run_in_threadpool

import agent_runner

ROOT = Path(__file__).resolve().parent
DATA = Path(os.environ.get("PHOTO_INBOX_DATA", str(ROOT / "data"))).resolve()
INBOX = Path(os.environ.get("PHOTO_INBOX_DIR", str(ROOT / "收到的照片"))).resolve()
MAX_BYTES = 40 * 1024 * 1024
MAX_VIDEO_BYTES = 1024**3
VIDEO_TYPES = {".mp4": "video/mp4", ".mov": "video/quicktime"}
Image.MAX_IMAGE_PIXELS = 110_000_000
register_heif_opener()
mimetypes.add_type("application/vnd.android.package-archive", ".apk")
TASKS = DATA / "tasks"
SETTINGS_PATH = DATA / "agent-settings.json"
for folder in (DATA, DATA / "tmp", DATA / "thumbs", TASKS, INBOX):
    folder.mkdir(parents=True, exist_ok=True)
token_path = DATA / "pairing-token.txt"
if not token_path.exists():
    token_path.write_text(secrets.token_urlsafe(32), encoding="utf-8")
TOKEN = token_path.read_text(encoding="utf-8").strip()
DB = DATA / "photos.sqlite3"


@contextmanager
def connect():
    db = sqlite3.connect(DB, timeout=15)
    db.row_factory = sqlite3.Row
    try:
        with db:
            yield db
    finally:
        db.close()


with connect() as db:
    db.execute("""CREATE TABLE IF NOT EXISTS photos (
        id TEXT PRIMARY KEY, name TEXT NOT NULL, path TEXT NOT NULL,
        bytes INTEGER NOT NULL, width INTEGER NOT NULL, height INTEGER NOT NULL,
        sha256 TEXT NOT NULL, received TEXT NOT NULL)""")
    columns = {row['name'] for row in db.execute('PRAGMA table_info(photos)')}
    if 'media_type' not in columns:
        db.execute("ALTER TABLE photos ADD COLUMN media_type TEXT NOT NULL DEFAULT 'image'")
    if 'deleted' not in columns:
        db.execute('ALTER TABLE photos ADD COLUMN deleted INTEGER NOT NULL DEFAULT 0')
    # Phone → AI agent → Fusion tasks. mode: 'auto' = run by agent_worker, 'queue' = picked up via MCP.
    db.execute("""CREATE TABLE IF NOT EXISTS tasks (
        id TEXT PRIMARY KEY, prompt TEXT NOT NULL, photo_ids TEXT NOT NULL, photo_names TEXT NOT NULL,
        mode TEXT NOT NULL, status TEXT NOT NULL, reply TEXT, error TEXT, session_id TEXT,
        cost_usd REAL, pid INTEGER, has_screenshot INTEGER NOT NULL DEFAULT 0, screenshot_error TEXT,
        created TEXT NOT NULL, started TEXT, finished TEXT)""")
    task_columns = {row['name'] for row in db.execute('PRAGMA table_info(tasks)')}
    if 'parent_id' not in task_columns:  # 0.1.5: follow-up tasks ("補充") point at the task they continue
        db.execute('ALTER TABLE tasks ADD COLUMN parent_id TEXT')
    if 'inherited_photos' not in task_columns:
        db.execute('ALTER TABLE tasks ADD COLUMN inherited_photos INTEGER NOT NULL DEFAULT 0')


@asynccontextmanager
async def lifespan(_app):
    recover_interrupted_tasks()
    worker = asyncio.create_task(agent_worker())
    try:
        yield
    finally:
        worker.cancel()
        agent_runner.cancel_all()


app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None, lifespan=lifespan)
upload_lock = asyncio.Lock()
task_lock = asyncio.Lock()
agent_wake = asyncio.Event()


def is_local(request: Request) -> bool:
    # Require both peer and Host to be loopback: no LAN token disclosure or rebinding.
    host = request.url.hostname
    peer = request.client.host if request.client else ""
    return peer in ("127.0.0.1", "::1") and host in ("127.0.0.1", "localhost", "::1")


def local_admin(request: Request):
    if not is_local(request):
        raise HTTPException(403, "請在電腦本機開啟配對頁面")


def authorize(request: Request):
    supplied = request.headers.get("authorization", "")
    if not secrets.compare_digest(supplied, "Bearer " + TOKEN):
        raise HTTPException(401, "請重新掃描電腦上的 QR Code 配對")


@app.middleware("http")
async def boundaries(request: Request, call_next):
    peer = request.client.host if request.client else ""
    try:
        if not ipaddress.ip_address(peer).is_private:
            return Response("Local network only", status_code=403)
    except ValueError:
        return Response(status_code=403)
    response = await call_next(request)
    response.headers["Cache-Control"] = "no-store"
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["Referrer-Policy"] = "no-referrer"
    response.headers["Content-Security-Policy"] = (
        "default-src 'self'; script-src 'self'; style-src 'self'; "
        "img-src 'self' blob: data:; connect-src 'self'; "
        "frame-ancestors 'none'; base-uri 'none'; form-action 'self'"
    )
    return response


@app.get("/")
def home():
    return FileResponse(ROOT / "web" / "index.html")


@app.get("/api/health")
def health():
    return {"service": "phone-photo-transfer", "status": "ok"}


def network_config():
    path = DATA / "network.json"
    return json.loads(path.read_text(encoding="utf-8-sig")) if path.exists() else {"port": 8765, "addresses": []}


@app.get("/api/pairing")
def pairing(request: Request):
    local_admin(request)
    cfg = network_config()
    return {"token": TOKEN, "folder": str(INBOX), "max_mb": MAX_BYTES // 1024**2,
            "connections": [{"label": a["label"], "url": f'http://{a["ip"]}:{cfg["port"]}/#token={TOKEN}'}
                            for a in cfg["addresses"]]}


@app.get("/api/qr/{index}")
def qr(index: int, request: Request):
    local_admin(request)
    connections = pairing(request)["connections"]
    if index < 0 or index >= len(connections):
        raise HTTPException(404)
    output = io.BytesIO()
    qrcode.make(connections[index]["url"]).save(output, format="PNG")
    return Response(output.getvalue(), media_type="image/png")


@app.get("/api/photos")
def photos(request: Request, offset: int = Query(0, ge=0), limit: int = Query(40, ge=1, le=40)):
    authorize(request)
    with connect() as db:
        rows = db.execute("SELECT id,name,bytes,width,height,received,media_type FROM photos WHERE deleted=0 ORDER BY received DESC,id DESC LIMIT ? OFFSET ?", (limit, offset)).fetchall()
        total = db.execute("SELECT COUNT(*), COALESCE(SUM(bytes),0) FROM photos WHERE deleted=0").fetchone()
    return {"items": [dict(row) for row in rows], "count": total[0], "bytes": total[1]}


def lookup(photo_id: str):
    with connect() as db:
        row = db.execute("SELECT * FROM photos WHERE id=? AND deleted=0", (photo_id,)).fetchone()
    if not row:
        raise HTTPException(404, "找不到照片")
    return dict(row)


@app.get("/api/photos/{photo_id}/thumbnail")
def thumbnail(photo_id: str, request: Request):
    authorize(request)
    row = lookup(photo_id)
    return FileResponse(DATA / "thumbs" / (row["id"] + ".jpg"), media_type="image/jpeg")


@app.get("/api/photos/{photo_id}/original")
def original(photo_id: str, request: Request):
    authorize(request)
    row = lookup(photo_id)
    return FileResponse(INBOX / row["path"], filename=row["name"], media_type="application/octet-stream")


def make_preview(row):
    with Image.open(INBOX / row['path']) as im:
        im.thumbnail((1600, 1600))
        display = ImageOps.exif_transpose(im).convert('RGB')
        output = io.BytesIO()
        display.save(output, 'JPEG', quality=82)
        return output.getvalue()


@app.get('/api/photos/{photo_id}/preview')
async def preview(photo_id: str, request: Request):
    authorize(request)
    row = lookup(photo_id)
    if row['media_type'].startswith('video/'):
        path = INBOX / row['path']
        if not path.is_file():
            raise HTTPException(404, '影片檔案不存在')
        return FileResponse(path, media_type=row['media_type'])
    try:
        data = await run_in_threadpool(make_preview, row)
    except OSError:
        raise HTTPException(404, '照片檔案不存在或無法讀取')
    return Response(data, media_type='image/jpeg')


def recycle_photo(row):
    folder = DATA / 'trash' / row['id']
    folder.mkdir(parents=True, exist_ok=True)
    original = (INBOX / row['path']).resolve()
    if not original.is_relative_to(INBOX):
        raise HTTPException(409, '照片路徑無效')
    moved = []
    try:
        # Keep metadata for manual recovery; never permanently erase user photos.
        (folder / 'metadata.json').write_text(json.dumps(row, ensure_ascii=False, indent=2), encoding='utf-8')
        for source, dest in [(original, folder / original.name), (DATA / 'thumbs' / (row['id'] + '.jpg'), folder / 'thumbnail.jpg')]:
            if source.exists():
                if dest.exists():
                    raise OSError('Recovery file already exists')
                source.replace(dest)
                moved.append((source, dest))
        with connect() as db:
            db.execute('UPDATE photos SET deleted=1 WHERE id=?', (row['id'],))
    except Exception:
        for source, dest in reversed(moved):
            dest.replace(source)
        raise


@app.delete('/api/photos/{photo_id}')
async def delete_photo(photo_id: str, request: Request):
    authorize(request)
    async with upload_lock:
        with connect() as db:
            row = db.execute('SELECT * FROM photos WHERE id=?', (photo_id,)).fetchone()
        if not row:
            raise HTTPException(404, '找不到照片')
        if row['deleted']:
            return {'id': photo_id, 'deleted': True}
        try:
            await run_in_threadpool(recycle_photo, dict(row))
        except OSError:
            raise HTTPException(409, '照片正在使用中或無法移動，請稍後重試')
    return {'id': photo_id, 'deleted': True}


def finalize(temp: Path, photo_id: str, name: str, size: int, digest: str):
    thumb = DATA / "thumbs" / (photo_id + ".jpg")
    dest = None
    try:
        extension = Path(name).suffix.lower()
        media_type = VIDEO_TYPES.get(extension, "image")
        if media_type != "image":
            # Force the MP4/MOV demuxer and disallow non-file inputs and external tracks.
            try:
                subprocess.run(
                    [get_ffmpeg_exe(), "-nostdin", "-loglevel", "error",
                     "-protocol_whitelist", "file", "-f", "mov", "-enable_drefs", "0",
                     "-threads", "2", "-i", str(temp), "-map", "0:V:0",
                     "-frames:v", "1", "-vf", "scale=480:480:force_original_aspect_ratio=decrease",
                     "-update", "1", "-y", str(thumb)],
                    check=True, timeout=45, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                    creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                )
            except (subprocess.SubprocessError, OSError) as exc:
                raise ValueError("invalid video") from exc
            with Image.open(thumb) as frame:
                frame.verify()
            width, height = 0, 0
        else:
            with warnings.catch_warnings():
                warnings.simplefilter("error", Image.DecompressionBombWarning)
                with Image.open(temp) as im:
                    fmt = im.format
                    extensions = {"JPEG": ".jpg", "PNG": ".png", "WEBP": ".webp", "HEIF": ".heic", "AVIF": ".avif"}
                    if fmt not in extensions:
                        raise ValueError("unsupported format")
                    width, height = im.size
                    im.thumbnail((480, 480))
                    preview = ImageOps.exif_transpose(im).convert("RGB")
                    preview.save(thumb, "JPEG", quality=82)
            extension = extensions[fmt]
        now = datetime.now().astimezone()
        folder = INBOX / now.strftime("%Y-%m-%d")
        folder.mkdir(exist_ok=True)
        dest = folder / (now.strftime("%H%M%S") + "_" + photo_id + extension)
        temp.replace(dest)
        row = {"id": photo_id, "name": name, "path": str(dest.relative_to(INBOX)), "bytes": size,
               "width": width, "height": height, "media_type": media_type, "sha256": digest, "received": now.isoformat()}
        with connect() as db:
            db.execute("INSERT INTO photos (id,name,path,bytes,width,height,sha256,received,media_type) VALUES (:id,:name,:path,:bytes,:width,:height,:sha256,:received,:media_type)", row)
        return row
    except Exception:
        thumb.unlink(missing_ok=True)
        if dest:
            dest.unlink(missing_ok=True)
        raise


@app.put("/api/uploads/{photo_id}")
async def upload(photo_id: str, request: Request):
    authorize(request)
    try:
        photo_id = str(UUID(photo_id))
    except ValueError:
        raise HTTPException(400, "上傳識別碼無效")
    name = unquote(request.headers.get("x-file-name", "photo"))
    name = name.replace("\\", "/").split("/")[-1]
    name = "".join(c for c in name if ord(c) >= 32)[:180] or "photo"
    video = Path(name).suffix.lower() in VIDEO_TYPES
    limit = MAX_VIDEO_BYTES if video else MAX_BYTES
    limit_message = "單部影片上限 1 GiB" if video else "單張照片上限 40 MB"
    raw_length = request.headers.get("content-length")
    length = None
    if raw_length:
        try:
            length = int(raw_length)
        except ValueError:
            raise HTTPException(400, "檔案長度無效")
        if length < 0:
            raise HTTPException(400, "檔案長度無效")
        if length > limit:
            raise HTTPException(413, limit_message)
    async with upload_lock:
        with connect() as db:
            existing = db.execute("SELECT * FROM photos WHERE id=?", (photo_id,)).fetchone()
        if existing:
            if existing['deleted']:
                raise HTTPException(410, '這次上傳的照片已刪除；請重新選取照片來上傳')
            return dict(existing)
        if min(shutil.disk_usage(path).free for path in (INBOX, DATA)) < (length if length is not None else limit) + 128 * 1024**2:
            raise HTTPException(507, "電腦磁碟空間不足")
        temp = DATA / "tmp" / (photo_id + ".part")
        size, digest = 0, hashlib.sha256()
        try:
            with temp.open("wb") as out:
                async for chunk in request.stream():
                    size += len(chunk)
                    if size > limit:
                        raise HTTPException(413, limit_message)
                    out.write(chunk)
                    digest.update(chunk)
            if not size:
                raise HTTPException(400, "檔案是空的")
            try:
                return await run_in_threadpool(finalize, temp, photo_id, name, size, digest.hexdigest())
            except (OSError, ValueError, Image.DecompressionBombError, Image.DecompressionBombWarning):
                if video:
                    raise HTTPException(415, "無法讀取影片，請選擇完整的 MP4 或 MOV 影片")
                raise HTTPException(415, "無法讀取照片，請選擇完整的 JPEG、PNG、WebP、HEIC 或 AVIF 照片")
        finally:
            temp.unlink(missing_ok=True)


# ── Phone → AI agent → Fusion tasks ──────────────────────────────────────────

TASK_STATUSES = ("queued", "running", "done", "failed", "cancelled")
MAX_TASK_PHOTOS = 6


def now_iso():
    return datetime.now().astimezone().isoformat()


def agent_settings():
    try:
        saved = json.loads(SETTINGS_PATH.read_text(encoding="utf-8-sig"))
        budget = min(max(float(saved.get("budget_usd", 3.0)), 0.5), 50.0)
        return {"auto_enabled": saved.get("auto_enabled") is True, "budget_usd": budget}
    except (OSError, ValueError, TypeError, AttributeError):
        return {"auto_enabled": False, "budget_usd": 3.0}


class SettingsBody(BaseModel):
    auto_enabled: bool
    budget_usd: float = Field(3.0, ge=0.5, le=50)


class TaskBody(BaseModel):
    prompt: str = Field(min_length=1, max_length=4000)
    photo_ids: list[str] = Field(default_factory=list, max_length=MAX_TASK_PHOTOS)  # text-only tasks allowed
    auto: bool = False
    id: str | None = None  # client-chosen UUID makes a retried submit idempotent
    parent_id: str | None = None  # follow-up ("補充") to an earlier task


class CompleteBody(BaseModel):
    reply: str = Field(max_length=agent_runner.REPLY_LIMIT)
    success: bool = True
    screenshot: bool = True


@app.get("/api/agent-settings")
async def get_agent_settings(request: Request):
    # Only the PC itself may switch on auto-run: a leaked phone token alone cannot drive Fusion.
    local_admin(request)
    fusion = await run_in_threadpool(agent_runner.fusion_status)
    return {**agent_settings(), "claude_found": agent_runner.find_claude() is not None, "fusion": fusion}


@app.put("/api/agent-settings")
def put_agent_settings(body: SettingsBody, request: Request):
    local_admin(request)
    settings = body.model_dump()
    temp = SETTINGS_PATH.with_suffix(".part")
    temp.write_text(json.dumps(settings, indent=2), encoding="utf-8")
    temp.replace(SETTINGS_PATH)
    agent_wake.set()
    return settings


HISTORY_DEPTH = 5
HISTORY_REPLY_LIMIT = 1500


def task_photo_files(task_id: str, count: int) -> list[str]:
    folder = TASKS / task_id
    return [str(folder / f"photo-{i + 1}.jpg") for i in range(count)]


def task_history(parent_id: str | None, depth: int = HISTORY_DEPTH) -> list[dict]:
    """Earlier tasks of a follow-up chain, oldest first, so the agent knows what was already built."""
    chain, seen = [], set()
    with connect() as db:
        while parent_id and parent_id not in seen and len(chain) < depth:
            seen.add(parent_id)
            row = db.execute("SELECT * FROM tasks WHERE id=?", (parent_id,)).fetchone()
            if not row:
                break
            chain.append({"id": row["id"], "status": row["status"], "prompt": row["prompt"],
                          "reply": (row["reply"] or row["error"] or "")[:HISTORY_REPLY_LIMIT],
                          "photo_files": task_photo_files(row["id"], len(json.loads(row["photo_ids"])))})
            parent_id = row["parent_id"]
    return chain[::-1]


def task_view(row, local=False, history=False):
    task = dict(row)
    task.pop("pid", None)
    task["photo_ids"] = json.loads(task["photo_ids"])
    task["photo_names"] = json.loads(task["photo_names"])
    task["has_screenshot"] = bool(task["has_screenshot"])
    task["inherited_photos"] = bool(task.get("inherited_photos"))
    if local:  # absolute paths only for agents on this PC (MCP), never for the phone
        folder = TASKS / task["id"]
        task["work_dir"] = str(folder)
        task["photo_files"] = task_photo_files(task["id"], len(task["photo_ids"]))
        if history:
            task["history"] = task_history(task.get("parent_id"))
    return task


def task_row(task_id: str):
    with connect() as db:
        row = db.execute("SELECT * FROM tasks WHERE id=?", (task_id,)).fetchone()
    if not row:
        raise HTTPException(404, "找不到這個任務")
    return row


def prepare_task_photos(folder: Path, rows):
    # Agent-readable copies: JPEG, upright, ≤1600 px. Claude cannot read HEIC or very large originals.
    folder.mkdir(parents=True, exist_ok=True)
    for index, row in enumerate(rows):
        (folder / f"photo-{index + 1}.jpg").write_bytes(make_preview(row))


def inherit_task_photos(parent, folder: Path):
    """Follow-up without new photos: reuse the parent's agent-ready JPEGs (its originals may be gone)."""
    folder.mkdir(parents=True, exist_ok=True)
    source = TASKS / parent["id"]
    ids, names = [], []
    for index, (photo_id, name) in enumerate(zip(json.loads(parent["photo_ids"]), json.loads(parent["photo_names"]))):
        copy = source / f"photo-{index + 1}.jpg"
        if copy.is_file():
            ids.append(photo_id)
            names.append(name)
            shutil.copyfile(copy, folder / f"photo-{len(ids)}.jpg")
    return ids, names


def finish_task(task_id, status, *, reply=None, error=None, session_id=None, cost_usd=None,
                has_screenshot=False, screenshot_error=None):
    with connect() as db:
        db.execute("""UPDATE tasks SET status=?, reply=?, error=?, session_id=?, cost_usd=?, pid=NULL,
                      has_screenshot=?, screenshot_error=?, finished=? WHERE id=? AND status='running'""",
                   (status, reply, error, session_id, cost_usd, int(has_screenshot), screenshot_error,
                    now_iso(), task_id))


def start_task(task_id: str, mode: str | None = None) -> bool:
    """Atomically move one queued task to running, only while Fusion is free."""
    with connect() as db:
        db.execute("BEGIN IMMEDIATE")
        if db.execute("SELECT 1 FROM tasks WHERE status='running'").fetchone():
            return False
        changed = db.execute("UPDATE tasks SET status='running', started=?, mode=COALESCE(?, mode) "
                             "WHERE id=? AND status='queued'", (now_iso(), mode, task_id)).rowcount
        return changed == 1


@app.post("/api/tasks")
async def create_task(body: TaskBody, request: Request):
    authorize(request)
    try:
        task_id = str(UUID(body.id)) if body.id else str(uuid4())
    except ValueError:
        raise HTTPException(400, "任務識別碼無效")
    prompt = body.prompt.strip()
    if not prompt:
        raise HTTPException(400, "請輸入要 AI 做什麼")
    photo_ids = list(dict.fromkeys(body.photo_ids))
    try:
        parent_id = str(UUID(body.parent_id)) if body.parent_id else None
    except ValueError:
        raise HTTPException(400, "要補充的任務識別碼無效")
    async with task_lock:
        with connect() as db:
            existing = db.execute("SELECT * FROM tasks WHERE id=?", (task_id,)).fetchone()
            if existing:
                return task_view(existing, is_local(request))
            parent = db.execute("SELECT * FROM tasks WHERE id=?", (parent_id,)).fetchone() if parent_id else None
            rows = [db.execute("SELECT * FROM photos WHERE id=? AND deleted=0", (pid,)).fetchone() for pid in photo_ids]
        if parent_id and parent is None:
            raise HTTPException(404, "找不到要補充的任務")
        if any(row is None for row in rows):
            raise HTTPException(404, "有照片已刪除或不存在，請重新選擇")
        if any(row["media_type"] != "image" for row in rows):
            raise HTTPException(400, "AI 任務目前只能使用照片，不能使用影片")
        folder = TASKS / task_id
        inherit = parent is not None and not photo_ids
        try:
            if inherit:
                photo_ids, names = await run_in_threadpool(inherit_task_photos, dict(parent), folder)
            else:  # also creates the (possibly empty) work folder for text-only tasks
                await run_in_threadpool(prepare_task_photos, folder, [dict(row) for row in rows])
                names = [row["name"] for row in rows]
        except (OSError, ValueError, Image.DecompressionBombError):
            shutil.rmtree(folder, ignore_errors=True)
            raise HTTPException(415, "有照片無法讀取，請改選其他照片")
        auto = body.auto and agent_settings()["auto_enabled"]
        row = {"id": task_id, "prompt": prompt, "photo_ids": json.dumps(photo_ids),
               "photo_names": json.dumps(names, ensure_ascii=False),
               "mode": "auto" if auto else "queue", "status": "queued", "created": now_iso(),
               "parent_id": parent_id, "inherited_photos": int(inherit and bool(photo_ids))}
        with connect() as db:
            db.execute("INSERT INTO tasks (id,prompt,photo_ids,photo_names,mode,status,created,parent_id,inherited_photos) "
                       "VALUES (:id,:prompt,:photo_ids,:photo_names,:mode,:status,:created,:parent_id,:inherited_photos)",
                       row)
    if auto:
        agent_wake.set()
    result = task_view(task_row(task_id), is_local(request))
    result["auto_disabled"] = body.auto and not auto
    return result


@app.get("/api/tasks")
def list_tasks(request: Request, offset: int = Query(0, ge=0), limit: int = Query(20, ge=1, le=40),
               status: str | None = Query(None)):
    authorize(request)
    if status is not None and status not in TASK_STATUSES:
        raise HTTPException(400, "狀態無效")
    where, args = ("WHERE status=?", (status,)) if status else ("", ())
    with connect() as db:
        rows = db.execute(f"SELECT * FROM tasks {where} ORDER BY created DESC LIMIT ? OFFSET ?",
                          (*args, limit, offset)).fetchall()
        count = db.execute(f"SELECT COUNT(*) FROM tasks {where}", args).fetchone()[0]
        active = db.execute("SELECT COUNT(*) FROM tasks WHERE status IN ('queued','running')").fetchone()[0]
    local = is_local(request)
    return {"items": [task_view(row, local) for row in rows], "count": count, "active": active,
            "auto_enabled": agent_settings()["auto_enabled"]}


@app.get("/api/tasks/{task_id}")
def get_task(task_id: str, request: Request):
    authorize(request)
    local = is_local(request)
    return task_view(task_row(task_id), local, history=local)


@app.get("/api/tasks/{task_id}/screenshot")
def task_screenshot(task_id: str, request: Request):
    authorize(request)
    row = task_row(task_id)
    path = TASKS / row["id"] / "fusion.png"
    if not row["has_screenshot"] or not path.is_file():
        raise HTTPException(404, "這個任務沒有 Fusion 截圖")
    return FileResponse(path, media_type="image/png")


@app.post("/api/tasks/{task_id}/cancel")
async def cancel_task(task_id: str, request: Request):
    authorize(request)
    async with task_lock:
        row = task_row(task_id)
        if row["status"] not in ("queued", "running"):
            raise HTTPException(409, "任務已經結束，無法取消")
        with connect() as db:
            db.execute("UPDATE tasks SET status='cancelled', error='已取消', pid=NULL, finished=? "
                       "WHERE id=? AND status IN ('queued','running')", (now_iso(), task_id))
    await run_in_threadpool(agent_runner.cancel, task_id)
    agent_wake.set()
    return task_view(task_row(task_id), is_local(request))


@app.post("/api/tasks/{task_id}/claim")
async def claim_task(task_id: str, request: Request):
    """Queue mode: an agent (via photo_inbox_mcp.py) takes the task and runs Fusion itself."""
    authorize(request)
    async with task_lock:
        row = task_row(task_id)
        if row["status"] != "queued":
            raise HTTPException(409, f"任務狀態是 {row['status']}，只能領取排隊中的任務")
        if not await run_in_threadpool(start_task, task_id, "queue"):
            raise HTTPException(409, "Fusion 正在執行另一個任務，請等它完成")
    return task_view(task_row(task_id), is_local(request))


@app.post("/api/tasks/{task_id}/complete")
async def complete_task(task_id: str, body: CompleteBody, request: Request):
    authorize(request)
    row = task_row(task_id)
    if row["status"] != "running":
        raise HTTPException(409, f"任務狀態是 {row['status']}，無法回報完成")
    if agent_runner.is_running(task_id):
        raise HTTPException(409, "這個任務正由自動執行處理")
    shot_error = None
    if body.success and body.screenshot:
        shot_error = await run_in_threadpool(agent_runner.fusion_screenshot, TASKS / task_id / "fusion.png")
    reply = body.reply.strip()
    finish_task(task_id, "done" if body.success else "failed", reply=reply,
                error=None if body.success else (reply or "agent 回報失敗"),
                has_screenshot=body.success and body.screenshot and shot_error is None,
                screenshot_error=shot_error if body.screenshot else None)
    agent_wake.set()
    return task_view(task_row(task_id), is_local(request))


def recover_interrupted_tasks():
    """Auto tasks die with the receiver; stop any leftover agent and mark them failed."""
    with connect() as db:
        rows = db.execute("SELECT id, pid FROM tasks WHERE status='running' AND mode='auto'").fetchall()
        for row in rows:
            if row["pid"]:
                agent_runner.kill_orphan(row["pid"])
        db.execute("UPDATE tasks SET status='failed', error='接收器重新啟動，任務中斷', pid=NULL, finished=? "
                   "WHERE status='running' AND mode='auto'", (now_iso(),))


def claim_next_auto_task():
    settings = agent_settings()
    if not settings["auto_enabled"]:
        return None
    with connect() as db:
        row = db.execute("SELECT * FROM tasks WHERE status='queued' AND mode='auto' "
                         "ORDER BY created LIMIT 1").fetchone()
    if not row or not start_task(row["id"]):
        return None
    return dict(row), settings


def execute_auto_task(row, settings):
    task_id = row["id"]
    folder = TASKS / task_id
    photos = [(f"photo-{i + 1}.jpg", name) for i, name in enumerate(json.loads(row["photo_names"]))]
    prompt = agent_runner.build_prompt(row["prompt"], photos, task_history(row.get("parent_id")),
                                       inherited=bool(row.get("inherited_photos")))

    def remember_pid(pid):
        with connect() as db:
            db.execute("UPDATE tasks SET pid=? WHERE id=? AND status='running'", (pid, task_id))

    try:
        result = agent_runner.run_agent(task_id, folder, prompt, settings["budget_usd"], on_start=remember_pid)
    except agent_runner.Cancelled:
        return
    except agent_runner.AgentError as error:
        finish_task(task_id, "failed", error=str(error))
        return
    except Exception as error:  # noqa: BLE001 - never kill the worker loop
        logging.exception("agent task %s failed", task_id)
        finish_task(task_id, "failed", error=f"執行失敗：{error}")
        return
    shot_error = agent_runner.fusion_screenshot(folder / "fusion.png") if result["ok"] else None
    finish_task(task_id, "done" if result["ok"] else "failed", reply=result["reply"],
                error=None if result["ok"] else (result["reply"] or result["subtype"] or "Claude 回報錯誤"),
                session_id=result["session_id"], cost_usd=result["cost_usd"],
                has_screenshot=result["ok"] and shot_error is None, screenshot_error=shot_error)


async def run_next_auto_task() -> bool:
    claimed = await run_in_threadpool(claim_next_auto_task)
    if not claimed:
        return False
    await run_in_threadpool(execute_auto_task, *claimed)
    return True


async def agent_worker():
    while True:
        try:
            await asyncio.wait_for(agent_wake.wait(), timeout=5)
        except asyncio.TimeoutError:
            pass
        agent_wake.clear()
        try:
            while await run_next_auto_task():
                pass
        except Exception:  # noqa: BLE001
            logging.exception("agent worker error")


app.mount("/static", StaticFiles(directory=ROOT / "web"), name="static")

if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="0.0.0.0", port=network_config()["port"],
                proxy_headers=False, access_log=False, limit_concurrency=16,
                timeout_keep_alive=10)

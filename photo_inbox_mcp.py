"""MCP server: lets Claude Code read photos and phone tasks from the 隨拍傳 receiver.

Talks to the running receiver over http://127.0.0.1 with the pairing token, so the
receiver stays the only writer of the database. Register once:
    claude mcp add photo-inbox --scope user -- <.venv python> <this file>
"""
from __future__ import annotations

import json
import logging
import os
from pathlib import Path

import httpx
from mcp.server.mcpserver import Image, MCPServer
from mcp.server.mcpserver.exceptions import ToolError

logging.getLogger("httpx").setLevel(logging.WARNING)  # keep per-request lines out of the MCP log

ROOT = Path(__file__).resolve().parent
DATA = Path(os.environ.get("PHOTO_INBOX_DATA", str(ROOT / "data"))).resolve()

server = MCPServer(
    "photo-inbox",
    instructions=(
        "Photos and modeling tasks sent from the 隨拍傳 Android app to this PC. "
        "Queue workflow: list_tasks → claim_task (marks it running) → get_task to see the prompt and "
        "photos → build the model with the fusion360 MCP → complete_task with a short Traditional "
        "Chinese summary (shown on the phone; the receiver attaches a Fusion screenshot). "
        "A task may have no photos (text-only), or be a follow-up (補充) with parent_id: get_task then "
        "returns history (earlier prompts and replies, oldest first) — read it and modify the model "
        "already in Fusion instead of rebuilding it. "
        "To just look at recent photos: list_recent_photos → get_photo."
    ),
)


def _base() -> str:
    try:
        port = json.loads((DATA / "network.json").read_text(encoding="utf-8-sig"))["port"]
    except (OSError, ValueError, KeyError):
        port = 8765
    return f"http://127.0.0.1:{port}"


def _call(method: str, path: str, **kwargs) -> httpx.Response:
    try:
        token = (DATA / "pairing-token.txt").read_text(encoding="utf-8").strip()
    except OSError:
        raise ToolError("找不到配對憑證；請先在這台電腦啟動照片接收器。")
    try:
        response = httpx.request(method, _base() + path, headers={"Authorization": "Bearer " + token},
                                 timeout=60, **kwargs)
    except httpx.ConnectError:
        raise ToolError("照片接收器沒有執行；請雙擊「啟動照片接收器」後再試。")
    if response.status_code >= 400:
        try:
            detail = response.json().get("detail")
        except ValueError:
            detail = None
        raise ToolError(f"接收器回應 {response.status_code}：{detail or response.text[:200]}")
    return response


def _summary(task: dict) -> dict:
    keep = ("id", "status", "mode", "parent_id", "prompt", "photo_names", "inherited_photos", "photo_files",
            "work_dir", "history", "reply", "error", "has_screenshot", "screenshot_error", "created", "started",
            "finished")
    summary = {key: task.get(key) for key in keep if task.get(key) is not None}
    for key in ("inherited_photos", "history"):  # only shown when they matter
        if not summary.get(key):
            summary.pop(key, None)
    return summary


@server.tool()
def list_tasks(status: str = "queued", limit: int = 10) -> str:
    """List phone tasks. status: queued (default), running, done, failed, cancelled, or all."""
    query = {"limit": max(1, min(limit, 40))}
    if status != "all":
        query["status"] = status
    data = _call("GET", "/api/tasks", params=query).json()
    items = sorted((_summary(task) for task in data["items"]), key=lambda task: task["created"])
    return json.dumps({"tasks": items, "auto_run_enabled": data["auto_enabled"]}, ensure_ascii=False, indent=2)


@server.tool(structured_output=False)
def get_task(task_id: str) -> list:
    """Show one task's prompt and its photos (JPEG, ≤1600 px) so you can look at them directly.
    Follow-up tasks also carry history: earlier prompts/replies (text only; their photo paths can be Read)."""
    task = _call("GET", f"/api/tasks/{task_id}").json()
    content: list = [json.dumps(_summary(task), ensure_ascii=False, indent=2)]
    content += [Image(path=path) for path in task.get("photo_files", []) if Path(path).is_file()]
    return content


@server.tool()
def claim_task(task_id: str) -> str:
    """Take a queued task so no other agent (or auto-run) starts it. Fails if Fusion is busy."""
    task = _call("POST", f"/api/tasks/{task_id}/claim").json()
    return json.dumps(_summary(task), ensure_ascii=False, indent=2)


@server.tool()
def complete_task(task_id: str, reply: str, success: bool = True) -> str:
    """Finish a claimed task. reply: short Traditional Chinese summary for the phone (what was built,
    key dimensions, assumptions). The receiver captures a Fusion screenshot when success is true."""
    task = _call("POST", f"/api/tasks/{task_id}/complete", json={"reply": reply, "success": success}).json()
    return json.dumps(_summary(task), ensure_ascii=False, indent=2)


@server.tool()
def list_recent_photos(limit: int = 12) -> str:
    """List the most recent photos received from the phone (newest first)."""
    data = _call("GET", "/api/photos", params={"limit": max(1, min(limit, 40))}).json()
    keep = ("id", "name", "width", "height", "received", "media_type")
    return json.dumps([{k: item.get(k) for k in keep} for item in data["items"]], ensure_ascii=False, indent=2)


@server.tool(structured_output=False)
def get_photo(photo_id: str) -> Image:
    """Return one received photo as a JPEG preview (≤1600 px, upright) to look at."""
    response = _call("GET", f"/api/photos/{photo_id}/preview")
    if not response.headers.get("content-type", "").startswith("image/jpeg"):
        raise ToolError("這是影片，get_photo 只支援照片。")
    return Image(data=response.content, format="jpeg")


if __name__ == "__main__":
    server.run()

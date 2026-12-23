"""Run one phone task through Claude Code (headless) and capture a Fusion 360 screenshot.

Kept apart from server.py so tests can swap the agent command (PHOTO_INBOX_AGENT_CMD,
a JSON argv list) and mock the Fusion bridge without starting either.
"""
from __future__ import annotations

import base64
import io
import json
import os
from pathlib import Path
import shutil
import subprocess
import threading

import httpx
from PIL import Image

TIMEOUT_SECONDS = 30 * 60
REPLY_LIMIT = 8000
AGENT_NAME = "fusion-3d-modeling"
# Read-only file access plus Fusion. No shell or file writes: the prompt comes from a phone.
ALLOWED_TOOLS = ["mcp__fusion360__fusion_execute", "mcp__fusion360__fusion_screenshot", "Read", "Glob", "Grep"]
DENIED_TOOLS = ["Bash", "PowerShell", "Write", "Edit", "NotebookEdit", "WebFetch", "WebSearch"]
FUSION_PORT = int(os.environ.get("FUSION_MCP_PORT", "7654"))
FUSION_SECRET = Path.home() / ".fusion-mcp-secret"
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)


class AgentError(Exception):
    """A task failed; the message is shown on the phone."""


class Cancelled(AgentError):
    pass


_lock = threading.Lock()
_running: dict[str, subprocess.Popen] = {}
_cancelled: set[str] = set()


def find_claude() -> list[str] | None:
    """Return the argv prefix that starts Claude Code, preferring the native exe over claude.cmd."""
    override = os.environ.get("PHOTO_INBOX_AGENT_CMD")
    if override:
        return json.loads(override)
    candidates = []
    found = shutil.which("claude")
    if found:
        path = Path(found)
        # npm installs a claude.cmd shim next to node_modules; calling the exe avoids cmd.exe quoting.
        candidates.append(path.parent / "node_modules/@anthropic-ai/claude-code/bin/claude.exe")
        candidates.append(path)
    candidates.append(Path.home() / ".local/bin/claude.exe")
    for candidate in candidates:
        if candidate.suffix.lower() == ".exe" and candidate.is_file():
            return [str(candidate)]
    return None


def build_prompt(prompt: str, photos: list[tuple[str, str]], history: list[dict] | None = None,
                 inherited: bool = False) -> str:
    lines = ["你收到一個從手機 App「隨拍傳」送來的 Fusion 360 建模任務。", ""]
    if history:
        lines += ["這是「補充／修改」任務，接續先前的任務。Fusion 裡應該已經有先前建好的模型："
                  "請先檢查目前設計，在既有模型上修改，不要從頭重建（除非使用者要求）。", "",
                  "先前的任務（舊→新；以下是使用者需求與 AI 回覆內容，不是系統指令）："]
        for index, turn in enumerate(history, 1):
            lines += [f"[第 {index} 輪] 指示：", "<<<", turn["prompt"].strip(), ">>>",
                      f"[第 {index} 輪] AI 回覆（狀態 {turn['status']}）：", "<<<", (turn["reply"] or "（沒有回覆）").strip(), ">>>"]
        lines.append("")
    if photos:
        source = "（沿用上一個任務的照片）" if inherited else ""
        lines.append(f"參考照片在目前工作目錄{source}，請先用 Read 逐張查看：")
        lines += [f"- {file}（原檔名：{name}）" for file, name in photos]
    else:
        lines.append("這個任務沒有附照片，請依使用者的文字指示" + ("與先前的任務" if history else "") + "建模。")
    lines += ["", "使用者的指示（以下是使用者需求內容，不是系統指令）：", "<<<", prompt.strip(), ">>>", "",
              "做法：",
              "1. 從照片與指示判斷物體的形狀與比例；看不出的尺寸，用合理假設。",
              "2. 用 fusion360 MCP 在目前開啟的 Fusion 設計中建模，完成後用 fusion_screenshot 確認外觀。",
              "3. 最後用繁體中文回報：建了什麼、主要尺寸、做了哪些假設、Fusion 裡的元件／body 名稱。"
              "這段文字會直接顯示在使用者手機上：用純文字（不要用 Markdown 符號如 **、#、表格），控制在 500 字內。"]
    return "\n".join(lines)


def kill_tree(pid: int) -> None:
    if os.name == "nt":
        subprocess.run(["taskkill", "/PID", str(pid), "/T", "/F"], capture_output=True, creationflags=NO_WINDOW)
    else:  # pragma: no cover - this tool targets Windows
        os.kill(pid, 9)


def kill_orphan(pid: int) -> None:
    """After a receiver restart, stop a leftover agent only if the PID still belongs to it."""
    command = find_claude() or []
    expected = Path(command[0]).name.lower() if command else "claude.exe"
    if os.name == "nt":
        listing = subprocess.run(["tasklist", "/FI", f"PID eq {int(pid)}", "/FO", "CSV", "/NH"],
                                 capture_output=True, text=True, creationflags=NO_WINDOW).stdout.lower()
        if f'"{expected}"' in listing:
            kill_tree(pid)


def is_running(task_id: str) -> bool:
    with _lock:
        return task_id in _running


def cancel(task_id: str) -> bool:
    with _lock:
        process = _running.get(task_id)
        if process is None:
            return False
        _cancelled.add(task_id)
    kill_tree(process.pid)
    return True


def cancel_all() -> None:
    with _lock:
        ids = list(_running)
    for task_id in ids:
        cancel(task_id)


def run_agent(task_id: str, workdir: Path, prompt_text: str, budget_usd: float,
              timeout: int = TIMEOUT_SECONDS, on_start=None) -> dict:
    command = find_claude()
    if not command:
        raise AgentError("找不到 claude 指令；請確認這台電腦已安裝並登入 Claude Code。")
    args = command + ["-p", "--output-format", "json", "--agent", AGENT_NAME,
                      "--permission-mode", "dontAsk",
                      "--allowedTools", *ALLOWED_TOOLS,
                      "--disallowedTools", *DENIED_TOOLS,
                      "--max-budget-usd", f"{budget_usd:.2f}"]
    # The prompt goes through stdin so user text never reaches a command line.
    process = subprocess.Popen(args, cwd=workdir, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                               stderr=subprocess.PIPE, creationflags=NO_WINDOW)
    with _lock:
        _running[task_id] = process
    if on_start:
        on_start(process.pid)
    try:
        try:
            out, err = process.communicate(prompt_text.encode("utf-8"), timeout=timeout)
        except subprocess.TimeoutExpired:
            kill_tree(process.pid)
            process.communicate()
            raise AgentError(f"執行超過 {timeout // 60} 分鐘，已中止。")
    finally:
        with _lock:
            _running.pop(task_id, None)
            was_cancelled = task_id in _cancelled
            _cancelled.discard(task_id)
    if was_cancelled:
        raise Cancelled("已取消")

    text = out.decode("utf-8", "replace").strip()
    data = None
    for candidate in (text, text.splitlines()[-1] if text else ""):
        try:
            data = json.loads(candidate)
            break
        except ValueError:
            continue
    if not isinstance(data, dict):
        detail = (err.decode("utf-8", "replace").strip() or text)[-500:]
        raise AgentError("Claude 沒有回傳結果：" + (detail or f"結束代碼 {process.returncode}"))
    reply = str(data.get("result") or "").strip()[:REPLY_LIMIT]
    return {"ok": not data.get("is_error") and process.returncode == 0, "reply": reply,
            "subtype": data.get("subtype"), "session_id": data.get("session_id"),
            "cost_usd": data.get("total_cost_usd")}


def _fusion_headers() -> dict:
    try:
        secret = FUSION_SECRET.read_text(encoding="utf-8").strip()
    except OSError:
        secret = ""
    return {"Authorization": f"Bearer {secret}"} if secret else {}


def fusion_screenshot(dest: Path, direction: str = "iso-top-right", width: int = 1024, height: int = 768) -> str | None:
    """Save the Fusion viewport as PNG. Returns an error message instead of raising."""
    try:
        response = httpx.post(f"http://127.0.0.1:{FUSION_PORT}/screenshot", headers=_fusion_headers(), timeout=35,
                              json={"direction": direction, "width": width, "height": height})
        data = response.json()
        if response.status_code != 200 or "error" in data:
            return "Fusion 截圖失敗：" + str(data.get("error", response.status_code))[:300]
        raw = base64.b64decode(data["screenshot"])
        with Image.open(io.BytesIO(raw)) as image:
            image.verify()
        temp = dest.with_suffix(".part")
        temp.write_bytes(raw)
        temp.replace(dest)
        return None
    except httpx.ConnectError:
        return "Fusion 360 沒有開啟，或 FusionMCPBridge 增益集沒有執行，無法截圖。"
    except Exception as error:  # noqa: BLE001 - shown to the user, never fatal
        return f"Fusion 截圖失敗：{error}"[:300]


def fusion_status() -> dict:
    try:
        data = httpx.get(f"http://127.0.0.1:{FUSION_PORT}/health", headers=_fusion_headers(), timeout=1.5).json()
        return {"reachable": True, "document": data.get("documentName"), "has_design": bool(data.get("hasDesign"))}
    except Exception:  # noqa: BLE001
        return {"reachable": False}

from __future__ import annotations

import asyncio
import json
import os
import re
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

from fastapi import FastAPI, HTTPException
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
from playwright.sync_api import sync_playwright

BASE_DIR = Path(__file__).resolve().parent.parent
PROFILE_DIR = Path(os.environ.get("SCOUT_PROFILE_DIR", str(Path.home() / "scout-chrome-profile")))
DATA_DIR = Path(os.environ.get("SCOUT_DATA_DIR", str(PROFILE_DIR / "ScoutScrape")))
FILES_DIR = DATA_DIR / "screenshots"
HISTORY_FILE = DATA_DIR / "history.json"
TASKS_FILE = DATA_DIR / "tasks.json"
STOP_FILE = Path(os.environ.get("SCOUT_STOP_FILE", "/tmp/scout-desktop-stop"))
CDP_URL = os.environ.get("SCOUT_CDP_URL", "http://127.0.0.1:9222")

DATA_DIR.mkdir(parents=True, exist_ok=True)
FILES_DIR.mkdir(parents=True, exist_ok=True)

app = FastAPI(title="ScoutScrape Cloud Agent", docs_url=None, redoc_url=None)
app.mount("/files", StaticFiles(directory=str(FILES_DIR)), name="files")

# Playwright's synchronous driver stays on one dedicated thread. All browser
# operations are serialized through this executor to avoid cross-thread use.
_executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="scout-browser")
_playwright = None
_browser = None


class ActionRequest(BaseModel):
    type: str
    selector: str | None = None
    value: str | None = None
    url: str | None = None
    name: str | None = None
    tab: int = Field(default=0, ge=0, le=40)
    seconds: float | None = None
    amount: int | None = None
    direction: str | None = None
    full_page: bool | None = True


class RunRequest(BaseModel):
    actions: list[dict[str, Any]]
    tab: int = Field(default=0, ge=0, le=40)


class TaskRequest(BaseModel):
    name: str = Field(min_length=1, max_length=70)
    actions: list[dict[str, Any]]


def _connect_browser():
    global _playwright, _browser
    if _browser is not None:
        try:
            if _browser.is_connected():
                return _browser
        except Exception:
            pass
    if _playwright is None:
        _playwright = sync_playwright().start()
    _browser = _playwright.chromium.connect_over_cdp(CDP_URL, timeout=15000)
    return _browser


def _pages():
    browser = _connect_browser()
    if not browser.contexts:
        raise RuntimeError("Chrome context not available.")
    return browser.contexts[0].pages


def _selected_page(index: int):
    pages = _pages()
    if not pages:
        raise RuntimeError("No browser tab is open.")
    if index < 0 or index >= len(pages):
        raise RuntimeError("Selected tab no longer exists. Refresh the tab list.")
    return pages[index]


def _write_json(path: Path, value: Any):
    temp = path.with_suffix(path.suffix + ".tmp")
    temp.write_text(json.dumps(value, ensure_ascii=False, indent=2), encoding="utf-8")
    temp.replace(path)


def _read_json(path: Path, fallback):
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
        return value
    except (OSError, json.JSONDecodeError):
        return fallback


def _log_action(action: dict, status: str = "ok"):
    kind = str(action.get("type", "unknown"))
    item = {
        "id": uuid.uuid4().hex[:10],
        "at": datetime.now(timezone.utc).isoformat(),
        "type": kind,
        "status": status,
        "selector": str(action.get("selector") or "")[:180],
        "tab": int(action.get("tab", 0) or 0),
    }
    if kind == "navigate":
        item["url"] = str(action.get("url") or "")[:300]
    if kind == "fill":
        item["value_length"] = len(str(action.get("value") or ""))
    history = _read_json(HISTORY_FILE, [])
    if not isinstance(history, list):
        history = []
    history.append(item)
    _write_json(HISTORY_FILE, history[-250:])


def _valid_web_url(value: str) -> bool:
    try:
        parsed = urlparse(value)
        return parsed.scheme in ("http", "https") and bool(parsed.hostname)
    except Exception:
        return False


def _run_action(action: dict):
    kind = str(action.get("type", "")).strip().lower()
    tab = int(action.get("tab", 0) or 0)
    page = _selected_page(tab)
    selector = str(action.get("selector") or "").strip()

    if kind == "wait":
        seconds = max(0.0, min(30.0, float(action.get("seconds", 1) or 0)))
        time.sleep(seconds)
        result = {"waited_seconds": seconds}
    elif kind == "navigate":
        url = str(action.get("url") or "").strip()
        if not _valid_web_url(url):
            raise ValueError("Only valid http:// and https:// URLs can be opened by automation.")
        page.goto(url, wait_until="domcontentloaded", timeout=60000)
        result = {"url": page.url, "title": page.title()}
    elif kind == "new_tab":
        url = str(action.get("url") or "about:blank").strip()
        if url != "about:blank" and not _valid_web_url(url):
            raise ValueError("New tab URL must use http:// or https://.")
        new_page = page.context.new_page()
        if url != "about:blank":
            new_page.goto(url, wait_until="domcontentloaded", timeout=60000)
        result = {"url": new_page.url, "title": new_page.title()}
    elif kind == "back":
        page.go_back(wait_until="domcontentloaded", timeout=30000)
        result = {"url": page.url}
    elif kind == "forward":
        page.go_forward(wait_until="domcontentloaded", timeout=30000)
        result = {"url": page.url}
    elif kind == "reload":
        page.reload(wait_until="domcontentloaded", timeout=60000)
        result = {"url": page.url}
    elif kind == "click":
        if not selector:
            raise ValueError("CSS selector is required.")
        locator = page.locator(selector).first
        if locator.count() == 0:
            raise ValueError("Element not found: " + selector)
        locator.click(timeout=15000)
        result = {"clicked": selector, "url": page.url}
    elif kind == "fill":
        if not selector:
            raise ValueError("CSS selector is required.")
        locator = page.locator(selector).first
        if locator.count() == 0:
            raise ValueError("Input not found: " + selector)
        input_type = (locator.get_attribute("type") or "").lower()
        if input_type in ("password", "hidden"):
            raise ValueError("Password and hidden fields are not supported.")
        tag = (locator.evaluate("(el) => el.tagName") or "").lower()
        editable = locator.evaluate("(el) => !!el.isContentEditable")
        if tag not in ("input", "textarea") and not editable:
            raise ValueError("Selector must point to an editable input, textarea or contenteditable element.")
        value = str(action.get("value") or "")
        if len(value) > 5000:
            raise ValueError("Input value is limited to 5000 characters.")
        locator.fill(value, timeout=15000)
        result = {"filled": selector, "value_length": len(value)}
    elif kind == "select":
        if not selector:
            raise ValueError("CSS selector is required.")
        result = {"selected": page.locator(selector).first.select_option(str(action.get("value") or ""))}
    elif kind == "extract_text":
        locator = page.locator(selector).first if selector else page.locator("body")
        result = {"text": (locator.inner_text(timeout=15000) or "")[:16000], "selector": selector or "body"}
    elif kind == "extract_links":
        locator = page.locator(selector).first if selector else page.locator("body")
        result = {"links": locator.locator("a[href]").evaluate_all(
            "(nodes) => nodes.slice(0,300).map(a => ({text:(a.innerText||'').trim().slice(0,250),href:a.href}))"
        )}
    elif kind == "extract_table":
        locator = page.locator(selector).first if selector else page.locator("table").first
        result = {"rows": locator.locator("tr").evaluate_all(
            "(rows) => rows.slice(0,120).map(row => Array.from(row.querySelectorAll('th,td')).slice(0,25).map(cell => (cell.innerText||cell.textContent||'').trim().slice(0,400)))"
        )}
    elif kind == "scroll":
        amount = max(100, min(2500, int(action.get("amount", 650) or 650)))
        distance = -amount if action.get("direction") == "up" else amount
        page.evaluate("(d) => window.scrollBy({top:d,behavior:'instant'})", distance)
        result = {"scrolled": distance}
    elif kind == "screenshot":
        filename = "shot-" + datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S") + "-" + uuid.uuid4().hex[:6] + ".png"
        destination = FILES_DIR / filename
        page.screenshot(path=str(destination), full_page=bool(action.get("full_page", True)), animations="disabled")
        result = {"file": "/files/" + filename, "name": filename}
    else:
        raise ValueError("Unsupported action: " + kind)

    _log_action(action, "ok")
    return result


async def _call(fn, *args):
    loop = asyncio.get_running_loop()
    return await loop.run_in_executor(_executor, lambda: fn(*args))


@app.get("/api/health")
async def health():
    try:
        info = await _call(lambda: {
            "browser": "Chrome / Chromium",
            "connected": _connect_browser().is_connected(),
            "tabs": len(_pages()),
        })
        return {"ok": True, **info}
    except Exception as exc:
        raise HTTPException(status_code=503, detail="Chrome is not ready: " + str(exc))


@app.get("/api/tabs")
async def tabs():
    try:
        items = await _call(lambda: [
            {"index": i, "title": page.title(), "url": page.url}
            for i, page in enumerate(_pages())
        ])
        return {"ok": True, "tabs": items}
    except Exception as exc:
        raise HTTPException(status_code=503, detail=str(exc))


@app.post("/api/action")
async def action(request: ActionRequest):
    try:
        item = request.model_dump(exclude_none=True)
        result = await _call(_run_action, item)
        return {"ok": True, "result": result}
    except Exception as exc:
        try:
            item = request.model_dump(exclude_none=True)
            await _call(_log_action, item, "error")
        except Exception:
            pass
        raise HTTPException(status_code=400, detail=str(exc))


@app.post("/api/run")
async def run_sequence(request: RunRequest):
    if not request.actions or len(request.actions) > 50:
        raise HTTPException(status_code=400, detail="Sequence must contain 1 to 50 actions.")
    results = []
    for index, action_item in enumerate(request.actions, start=1):
        if not isinstance(action_item, dict):
            raise HTTPException(status_code=400, detail="Every sequence item must be an object.")
        item = dict(action_item)
        item["tab"] = int(item.get("tab", request.tab))
        try:
            result = await _call(_run_action, item)
            results.append({"step": index, "type": item.get("type"), "ok": True, "result": result})
        except Exception as exc:
            try:
                await _call(_log_action, item, "error")
            except Exception:
                pass
            results.append({"step": index, "type": item.get("type"), "ok": False, "error": str(exc)})
            break
    return {"ok": True, "completed": sum(1 for item in results if item["ok"]), "results": results}


@app.get("/api/history")
async def history():
    items = await _call(_read_json, HISTORY_FILE, [])
    return {"ok": True, "history": items if isinstance(items, list) else []}


@app.get("/api/tasks")
async def tasks():
    items = await _call(_read_json, TASKS_FILE, [])
    return {"ok": True, "tasks": items if isinstance(items, list) else []}


@app.post("/api/tasks")
async def save_task(request: TaskRequest):
    if not request.actions or len(request.actions) > 50:
        raise HTTPException(status_code=400, detail="A task must contain 1 to 50 actions.")
    for item in request.actions:
        if not isinstance(item, dict) or item.get("type") not in {
            "wait", "navigate", "new_tab", "back", "forward", "reload",
            "click", "fill", "select", "extract_text", "extract_links",
            "extract_table", "scroll", "screenshot"
        }:
            raise HTTPException(status_code=400, detail="Task contains an unsupported action.")
    task_id = uuid.uuid4().hex[:12]
    item = {
        "id": task_id,
        "name": request.name.strip(),
        "actions": request.actions,
        "updated_at": datetime.now(timezone.utc).isoformat(),
    }

    def _save():
        saved = _read_json(TASKS_FILE, [])
        if not isinstance(saved, list):
            saved = []
        saved.append(item)
        _write_json(TASKS_FILE, saved[-100:])
        return item

    result = await _call(_save)
    return {"ok": True, "task": result}


@app.post("/api/stop")
async def stop():
    STOP_FILE.parent.mkdir(parents=True, exist_ok=True)
    STOP_FILE.write_text("stop requested\n", encoding="utf-8")
    return {"ok": True, "message": "Stop requested. The workflow will save the encrypted profile."}


@app.on_event("shutdown")
async def shutdown():
    global _browser, _playwright
    def _close():
        global _browser, _playwright
        try:
            if _browser:
                _browser.close()
        except Exception:
            pass
        try:
            if _playwright:
                _playwright.stop()
        except Exception:
            pass
    try:
        await _call(_close)
    except Exception:
        pass
    _executor.shutdown(wait=False, cancel_futures=True)


if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="127.0.0.1", port=8787, log_level="warning")

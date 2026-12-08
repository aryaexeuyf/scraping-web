#!/usr/bin/env python3
"""Simple Playwright runner for user-authorized pages.

Supported actions: click, fill, select, wait, screenshot, extract_text,
extract_links, extract_table, and scroll.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
import time
from pathlib import Path
from urllib.parse import urlparse

from playwright.sync_api import sync_playwright, TimeoutError as PlaywrightTimeoutError


def read_config(path: Path) -> dict:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise SystemExit(f"Cannot read config: {exc}")
    if not isinstance(data, dict):
        raise SystemExit("Config root must be a JSON object.")
    return data


def valid_http_url(url: str) -> bool:
    parsed = urlparse(url)
    return parsed.scheme in ("http", "https") and bool(parsed.hostname)


def host_allowed(url: str, allowed_domains: list[str]) -> bool:
    host = (urlparse(url).hostname or "").lower().rstrip(".")
    return any(host == domain or host.endswith("." + domain) for domain in allowed_domains)


def safe_filename(value: str, fallback: str) -> str:
    name = Path(value or fallback).name
    name = re.sub(r"[^A-Za-z0-9._-]", "_", name)
    if not name or name in (".", ".."):
        return fallback
    return name[:100]


def main() -> int:
    parser = argparse.ArgumentParser(description="ScoutScrape Playwright runner")
    parser.add_argument("config", type=Path, help="Path to a JSON task config")
    parser.add_argument("--headed", action="store_true", help="Show the browser window")
    parser.add_argument("--output", type=Path, default=Path("scout-output"), help="Output folder")
    args = parser.parse_args()

    config = read_config(args.config)
    url = str(config.get("url", "")).strip()
    if not valid_http_url(url):
        raise SystemExit("Config url must be a valid http:// or https:// URL.")

    raw_domains = config.get("allowed_domains") or [urlparse(url).hostname]
    if not isinstance(raw_domains, list) or not raw_domains:
        raise SystemExit("allowed_domains must be a non-empty array.")
    allowed_domains = [str(item).lower().strip().lstrip(".") for item in raw_domains if str(item).strip()]
    if not allowed_domains or not host_allowed(url, allowed_domains):
        raise SystemExit("Initial URL is outside allowed_domains.")

    actions = config.get("actions", [])
    if not isinstance(actions, list) or len(actions) > 100:
        raise SystemExit("actions must be an array with at most 100 items.")

    args.output.mkdir(parents=True, exist_ok=True)
    results: list[dict] = []
    browser = None

    try:
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(headless=not args.headed)
            page = browser.new_page(viewport={"width": 1440, "height": 1000})
            page.set_default_timeout(15000)
            page.goto(url, wait_until="domcontentloaded", timeout=60000)

            if not host_allowed(page.url, allowed_domains):
                raise RuntimeError("Navigation redirected outside allowed_domains.")

            for index, action in enumerate(actions, start=1):
                if not isinstance(action, dict):
                    raise RuntimeError(f"Action {index} must be an object.")
                kind = str(action.get("type", "")).lower()
                selector = str(action.get("selector", "")).strip()
                result: dict = {"step": index, "type": kind}

                if kind == "wait":
                    seconds = max(0.0, min(30.0, float(action.get("seconds", 1))))
                    time.sleep(seconds)
                    result["waited_seconds"] = seconds
                elif kind == "click":
                    if not selector:
                        raise RuntimeError(f"Action {index}: selector is required.")
                    page.locator(selector).first.click()
                    result["clicked"] = selector
                elif kind == "fill":
                    if not selector:
                        raise RuntimeError(f"Action {index}: selector is required.")
                    locator = page.locator(selector).first
                    input_type = (locator.get_attribute("type") or "").lower()
                    if input_type in ("password", "hidden"):
                        raise RuntimeError("ScoutScrape does not fill password/hidden fields.")
                    locator.fill(str(action.get("value", "")))
                    result["filled"] = selector
                elif kind == "select":
                    if not selector:
                        raise RuntimeError(f"Action {index}: selector is required.")
                    locator = page.locator(selector).first
                    result["selected"] = locator.select_option(str(action.get("value", "")))
                elif kind == "screenshot":
                    filename = safe_filename(str(action.get("name", "")), f"step-{index:02d}.png")
                    destination = args.output / filename
                    page.screenshot(path=str(destination), full_page=bool(action.get("full_page", True)))
                    result["file"] = str(destination)
                elif kind == "extract_text":
                    locator = page.locator(selector).first if selector else page.locator("body")
                    result["text"] = (locator.inner_text() or "")[:12000]
                elif kind == "extract_links":
                    locator = page.locator(selector).first if selector else page.locator("body")
                    result["links"] = locator.locator("a[href]").evaluate_all(
                        "(nodes) => nodes.slice(0, 300).map(a => ({text: (a.innerText || '').trim().slice(0, 300), href: a.href}))"
                    )
                elif kind == "extract_table":
                    locator = page.locator(selector).first if selector else page.locator("table").first
                    result["rows"] = locator.locator("tr").evaluate_all(
                        "(rows) => rows.slice(0, 150).map(row => Array.from(row.querySelectorAll('th,td')).slice(0, 30).map(cell => (cell.innerText || cell.textContent || '').trim().slice(0, 500)))"
                    )
                elif kind == "scroll":
                    amount = max(100, min(2000, int(action.get("amount", 600))))
                    direction = -1 if action.get("direction") == "up" else 1
                    page.evaluate("(distance) => window.scrollBy({top: distance, behavior: 'instant'})", amount * direction)
                    result["scrolled"] = amount * direction
                else:
                    raise RuntimeError(f"Action {index}: unsupported type '{kind}'.")

                if not host_allowed(page.url, allowed_domains):
                    raise RuntimeError("Page navigated outside allowed_domains; sequence stopped.")
                results.append(result)
                print(f"[{index}/{len(actions)}] {kind}: ok")
                time.sleep(0.5)

            output_file = args.output / "results.json"
            output_file.write_text(json.dumps({
                "url": url,
                "final_url": page.url,
                "completed": len(results),
                "results": results
            }, ensure_ascii=False, indent=2), encoding="utf-8")
            print(f"Done. Results: {output_file}")
            browser.close()
            return 0

    except PlaywrightTimeoutError as exc:
        print(f"Timeout: {exc}", file=sys.stderr)
    except Exception as exc:  # Keep CLI failures readable.
        print(f"Error: {exc}", file=sys.stderr)
    finally:
        if browser:
            try:
                browser.close()
            except Exception:
                pass
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
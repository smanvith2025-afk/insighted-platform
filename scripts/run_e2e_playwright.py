"""Headless Chromium Playwright E2E smoke & accessibility verification (Phase 9).

Runs inside the existing `insighted-platform-discovery-browser:latest` image (zero new downloads)
against the live Compose network (`http://frontend:3000`).

Forwards browser requests aimed at `http://localhost:8000/**` to `http://backend:8000/**` via
`context.route()` so the sibling container resolves the backend API exactly as a host browser does.
"""

from __future__ import annotations

import sys
import urllib.error
import urllib.request

from playwright.sync_api import Route, sync_playwright

BASE_FE = "http://frontend:3000"
ROUTES = [
    "/",
    "/discover",
    "/compare",
    "/compatibility",
    "/assistant",
    "/marketplace",
    "/rentals",
    "/labs",
    "/groups",
    "/budget",
    "/products/mitutoyo-digital-vernier-caliper",
]


def _proxy_localhost_api(route: Route) -> None:
    req = route.request
    if req.method == "OPTIONS":
        route.fulfill(
            status=204,
            headers={
                "Access-Control-Allow-Origin": BASE_FE,
                "Access-Control-Allow-Credentials": "true",
                "Access-Control-Allow-Methods": "GET,POST,PUT,PATCH,DELETE,OPTIONS",
                "Access-Control-Allow-Headers": "Content-Type,Authorization,X-CSRF-Token",
            },
        )
        return

    target = req.url.replace("http://localhost:8000", "http://backend:8000", 1)
    headers: dict[str, str] = {"Origin": "http://localhost:3000"}
    for k, v in req.headers.items():
        lk = k.lower()
        if lk in {"content-type", "authorization", "x-csrf-token"}:
            headers[k] = v
    body = req.post_data_buffer if req.post_data_buffer is not None else None
    ureq = urllib.request.Request(target, data=body, headers=headers, method=req.method)
    try:
        with urllib.request.urlopen(ureq, timeout=15) as resp:
            raw = resp.read()
            ctype = resp.headers.get("Content-Type", "application/json")
            status = resp.status
    except urllib.error.HTTPError as e:
        raw = e.read()
        ctype = e.headers.get("Content-Type", "application/json")
        status = e.code
    except Exception as exc:  # pragma: no cover
        route.fulfill(status=502, body=str(exc).encode())
        return

    route.fulfill(
        status=status,
        body=raw,
        headers={
            "Content-Type": ctype,
            "Access-Control-Allow-Origin": BASE_FE,
            "Access-Control-Allow-Credentials": "true",
        },
    )


def main() -> int:
    failures: list[str] = []
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        context = browser.new_context(viewport={"width": 1280, "height": 800})
        context.route("http://localhost:8000/**", _proxy_localhost_api)
        page = context.new_page()

        console_errors: list[str] = []
        page_errors: list[str] = []
        server_5xx: list[str] = []

        page.on("console", lambda msg: console_errors.append(msg.text) if msg.type == "error" else None)
        page.on("pageerror", lambda err: page_errors.append(str(err)))
        page.on("response", lambda res: server_5xx.append(f"{res.status} {res.url}") if res.status >= 500 else None)

        for route_path in ROUTES:
            console_errors.clear()
            page_errors.clear()
            server_5xx.clear()

            resp = page.goto(BASE_FE + route_path, wait_until="domcontentloaded", timeout=20000)
            page.wait_for_timeout(1200)
            status = resp.status if resp else 0
            h1_count = page.locator("h1").count()
            nav_count = page.locator("nav[aria-label='Primary navigation']").count()
            ok = status == 200 and h1_count >= 1 and nav_count >= 1 and not page_errors and not server_5xx
            print(
                f"[{'PASS' if ok else 'FAIL'}] {route_path:45s} HTTP={status} h1={h1_count} nav={nav_count} "
                f"page_err={len(page_errors)} 5xx={len(server_5xx)} console_err={len(console_errors)}"
            )
            if not ok:
                failures.append(f"{route_path}: status={status} h1={h1_count} errs={page_errors} 5xx={server_5xx}")

        # Interactive flow 1: /labs renders seeded Rigol oscilloscope from live DB
        page.goto(BASE_FE + "/labs", wait_until="domcontentloaded", timeout=20000)
        page.wait_for_selector("text=Digital Storage Oscilloscope", timeout=10000)
        print("[PASS] interactive /labs renders seeded Rigol oscilloscope")

        # Interactive flow 2: /compatibility evaluates real software profile verdict
        page.goto(BASE_FE + "/compatibility", wait_until="domcontentloaded", timeout=20000)
        page.wait_for_selector("text=SOLIDWORKS 2024", timeout=10000)
        page.get_by_role("button", name="Evaluate Compatibility").click()
        page.wait_for_selector("text=Overall Verdict:", timeout=10000)
        print("[PASS] interactive /compatibility evaluates software matrix live")

        # Interactive flow 3: /assistant Prompt-to-BOM generates real BOM + safety accessory
        page.goto(BASE_FE + "/assistant", wait_until="domcontentloaded", timeout=20000)
        page.get_by_role("button", name="Prompt-to-BOM").click()
        page.get_by_role("button", name="Generate BOM").click()
        page.wait_for_selector("text=Export CSV", timeout=10000)
        page.wait_for_selector("text=logic-level shifter", timeout=10000)
        print("[PASS] interactive /assistant Prompt-to-BOM injects safety accessory live")

        browser.close()

    if failures:
        print("E2E_FAILURES:", failures)
        return 1
    print(f"E2E_ALL_PASSED ({len(ROUTES)} routes + 3 interactive live journeys)")
    return 0


if __name__ == "__main__":
    sys.exit(main())

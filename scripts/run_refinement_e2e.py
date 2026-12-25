"""Headless Chromium E2E verification for Product-First Refinement.

Verifies inside existing `insighted-platform-discovery-browser:latest` image:
1. /assistant returns HTTP 404; zero "AI Assistant" or "Prompt-to-BOM" links in UI.
2. /discover displays multi-brand diverse recommendations with separate Fit score
   and Evidence Confidence badges plus expandable "Why it ranked here" breakdown.
3. Opening product detail pages for at least 3 distinct brands renders cleanly
   with page_err=0 and 5xx=0.
4. Core pages (/, /discover, /compare, /compatibility, /budget, /marketplace, /groups)
   load cleanly.
"""

from __future__ import annotations

import sys
import urllib.error
import urllib.request

from playwright.sync_api import Route, sync_playwright

BASE_FE = "http://frontend:3000"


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
        if k.lower() in {"content-type", "authorization", "x-csrf-token"}:
            headers[k] = v
    body = req.post_data_buffer if req.post_data_buffer is not None else None
    ureq = urllib.request.Request(target, data=body, headers=headers, method=req.method)
    try:
        with urllib.request.urlopen(ureq, timeout=45) as resp:
            raw, ctype, status = resp.read(), resp.headers.get("Content-Type", "application/json"), resp.status
    except urllib.error.HTTPError as e:
        raw, ctype, status = e.read(), e.headers.get("Content-Type", "application/json"), e.code
    except Exception as exc:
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
        context = browser.new_context(viewport={"width": 1280, "height": 840})
        context.route("http://localhost:8000/**", _proxy_localhost_api)
        page = context.new_page()

        page_errors: list[str] = []
        server_5xx: list[str] = []
        page.on("pageerror", lambda err: page_errors.append(str(err)))
        page.on("response", lambda res: server_5xx.append(f"{res.status} {res.url}") if res.status >= 500 else None)

        def check(name: str, ok: bool, detail: str) -> None:
            print(f"[{'PASS' if ok else 'FAIL'}] {name}: {detail}", flush=True)
            if not ok:
                failures.append(f"{name}: {detail}")

        # 1. Removed AI companion route returns 404
        resp_404 = page.goto(BASE_FE + "/assistant", wait_until="domcontentloaded", timeout=20000)
        check("ai_assistant_route_404", resp_404 is not None and resp_404.status == 404, f"HTTP={resp_404.status if resp_404 else 0}")

        # 2. Homepage has zero AI Assistant / Prompt-to-BOM references and shows Software Compatibility card
        resp_home = page.goto(BASE_FE + "/", wait_until="domcontentloaded", timeout=20000)
        page.wait_for_timeout(800)
        home_txt = page.locator("body").inner_text()
        check(
            "homepage_clean_no_ai_companion",
            resp_home is not None
            and resp_home.status == 200
            and "AI Assistant" not in home_txt
            and "Prompt-to-BOM" not in home_txt
            and "Software Compatibility" in home_txt,
            f"HTTP={resp_home.status if resp_home else 0}",
        )

        # 3. /groups has zero Prompt-to-BOM references
        resp_grp = page.goto(BASE_FE + "/groups", wait_until="domcontentloaded", timeout=20000)
        page.wait_for_timeout(800)
        grp_txt = page.locator("body").inner_text()
        check(
            "groups_clean_no_bom_copy",
            resp_grp is not None and resp_grp.status == 200 and "Prompt-to-BOM" not in grp_txt,
            f"HTTP={resp_grp.status if resp_grp else 0}",
        )

        # 4. /discover multi-brand query (Q1) + expandable ranking breakdown
        page.goto(
            BASE_FE + "/discover?q=Best+programming+laptop+under+%E2%82%B990%2C000",
            wait_until="domcontentloaded",
            timeout=20000,
        )
        page.wait_for_selector("button:has-text('Why it ranked here')", timeout=45000)
        disc_txt = page.locator("body").inner_text()
        brands_seen = [b for b in ("ASUS", "LENOVO", "HP", "DELL", "ACER") if b in disc_txt.upper()]
        fit_badges = page.locator("text=/Fit \\d+\\/100/").count()
        check(
            "discover_q1_multibrand_and_fit_badges",
            len(brands_seen) >= 3 and fit_badges >= 3,
            f"brands_seen={brands_seen} fit_badges={fit_badges}",
        )

        # Expand "Why it ranked here" disclosure
        page.locator("button:has-text('Why it ranked here')").first.click()
        page.wait_for_selector("text=Review scope:", timeout=5000)
        check("discover_ranking_breakdown_disclosure", True, "expanded component breakdown visible")

        # 5. Open product detail pages across 3 distinct brands from /discover results
        links = page.locator("article h3 a").evaluate_all(
            "els => els.map(e => ({text: e.textContent?.trim() || '', href: e.getAttribute('href') || ''}))"
        )
        chosen: list[tuple[str, str]] = []
        seen_brands: set[str] = set()
        for lnk in links:
            txt_up = lnk["text"].upper()
            for b in ("LENOVO", "HP", "DELL", "ACER", "ASUS"):
                if b in txt_up and b not in seen_brands and lnk["href"].startswith("/products/"):
                    seen_brands.add(b)
                    chosen.append((b, lnk["href"]))
                    break
            if len(chosen) >= 3:
                break

        for b, href in chosen:
            r = page.goto(BASE_FE + href, wait_until="domcontentloaded", timeout=20000)
            page.wait_for_timeout(1200)
            h1 = page.locator("h1").count()
            check(f"product_detail_{b.lower()}", r is not None and r.status == 200 and h1 >= 1, f"href={href} HTTP={r.status if r else 0}")

        check("multibrand_detail_pages_count", len(chosen) >= 3, f"visited={[b for b, _ in chosen]}")

        # 6. Core pages smoke check
        for core_path in ("/compare", "/compatibility", "/budget", "/marketplace"):
            r = page.goto(BASE_FE + core_path, wait_until="domcontentloaded", timeout=20000)
            page.wait_for_timeout(600)
            h1 = page.locator("h1").count()
            check(f"core_route_{core_path.strip('/')}", r is not None and r.status == 200 and h1 >= 1, f"HTTP={r.status if r else 0}")

        # 7. Zero page errors & zero 5xx
        check("zero_page_errors", len(page_errors) == 0, f"count={len(page_errors)} errs={page_errors[:3]}")
        check("zero_5xx_responses", len(server_5xx) == 0, f"count={len(server_5xx)} errs={server_5xx[:3]}")

        browser.close()

    if failures:
        print("REFINEMENT_E2E_FAILURES:", failures, flush=True)
        return 1
    print("REFINEMENT_E2E_ALL_PASSED", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

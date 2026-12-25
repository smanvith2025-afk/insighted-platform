"""Headless Chromium E2E + responsive/visual verification for the Premium UI Redesign."""

from __future__ import annotations

import os
import sys
import urllib.error
import urllib.request

from playwright.sync_api import Route, sync_playwright

BASE_FE = "http://frontend:3000"
SHOT_DIR = os.environ.get("SHOT_DIR", "/shots")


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
    os.makedirs(SHOT_DIR, exist_ok=True)
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        context = browser.new_context(viewport={"width": 1440, "height": 900})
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

        # 1. Removed AI Companion stays 404
        r404 = page.goto(BASE_FE + "/assistant", wait_until="domcontentloaded", timeout=20000)
        check("assistant_404", r404 is not None and r404.status == 404, f"HTTP={r404.status if r404 else 0}")

        # 2. Desktop Opening Hero (/)
        r_home = page.goto(BASE_FE + "/", wait_until="networkidle", timeout=25000)
        page.wait_for_timeout(850)
        hero_img = page.locator("img[src='/images/hero-laptop.jpg']")
        hero_w = hero_img.evaluate("el => el.naturalWidth") if hero_img.count() > 0 else 0
        bg_dark = page.evaluate("() => getComputedStyle(document.body).backgroundColor")
        check("home_hero_loaded", r_home is not None and r_home.status == 200 and hero_w > 500, f"hero_naturalWidth={hero_w} bg={bg_dark}")
        page.screenshot(path=os.path.join(SHOT_DIR, "01_home_dark_desktop.png"), full_page=False)

        # Light theme toggle check
        page.get_by_role("button", name="Switch to light theme").click()
        page.wait_for_timeout(350)
        theme_after = page.evaluate("() => document.documentElement.getAttribute('data-theme')")
        check("theme_toggle_light", theme_after == "light", f"data-theme={theme_after}")
        page.screenshot(path=os.path.join(SHOT_DIR, "02_home_light_desktop.png"), full_page=False)
        page.get_by_role("button", name="Switch to dark theme").click()
        page.wait_for_timeout(250)

        # 3. Search transition from / into /discover
        page.get_by_label("Describe the product you are looking for").fill("Best programming laptop under ₹90,000")
        page.get_by_role("button", name="Search").click()
        page.wait_for_selector("article h3 a", timeout=45000)
        page.wait_for_timeout(1200)
        hrefs = page.locator("article h3 a").evaluate_all("els => els.map(e => e.getAttribute('href') || '')")
        bad_links = [h for h in hrefs if not h.startswith("/products/") or "undefined" in h]
        loaded_imgs = page.locator("article img").evaluate_all(
            "els => els.filter(e => e.complete && e.naturalWidth > 0).length"
        )
        total_imgs = page.locator("article img").count()
        discover_txt = page.locator("body").inner_text()
        check("discover_no_broken_links", len(hrefs) >= 5 and len(bad_links) == 0, f"links={len(hrefs)} bad={bad_links}")
        check("discover_dynamic_product_images", total_imgs >= 1 and loaded_imgs >= 1, f"loaded={loaded_imgs}/{total_imgs}")
        check("discover_research_summary", "research summary" in discover_txt.lower(), "summary_present=" + str("research summary" in discover_txt.lower()))
        page.screenshot(path=os.path.join(SHOT_DIR, "03_discover_dark_desktop.png"), full_page=False)

        # 4. Product Detail Page + ?variant= refresh persistence
        compare_ids: list[str] = []
        first_href = hrefs[0]
        r_det = page.goto(BASE_FE + first_href, wait_until="domcontentloaded", timeout=25000)
        page.wait_for_selector("button:has-text('Enrich specs')", timeout=20000)
        page.wait_for_timeout(700)
        check("detail_page_loaded_with_enrich_btn", r_det is not None and r_det.status == 200, f"href={first_href}")
        page.screenshot(path=os.path.join(SHOT_DIR, "04_detail_dark_desktop.png"), full_page=False)

        r_ref = page.reload(wait_until="domcontentloaded", timeout=20000)
        page.wait_for_selector("h1", timeout=15000)
        check("detail_page_refresh_preserves_variant", r_ref is not None and r_ref.status == 200 and "variant=" in page.url, page.url)

        for h in hrefs:
            if "variant=" in h:
                vid = h.split("variant=", 1)[1].split("&", 1)[0]
                if vid not in compare_ids:
                    compare_ids.append(vid)
            if len(compare_ids) >= 2:
                break

        # 5. Side-by-Side Comparison Workspace + Expandable Category
        if len(compare_ids) >= 2:
            cmp_url = f"{BASE_FE}/compare?ids={','.join(compare_ids)}&workload=programming"
            r_cmp = page.goto(cmp_url, wait_until="domcontentloaded", timeout=25000)
            page.wait_for_selector("section[aria-label='Comparison verdict']", timeout=30000)
            page.wait_for_timeout(600)
            cmp_txt = page.locator("body").inner_text()
            has_verdict = (
                "Evidence-backed verdict" in cmp_txt
                or "Insufficient evidence for a fair verdict" in cmp_txt
            )
            check(
                "compare_fair_verdict_and_table",
                r_cmp is not None and r_cmp.status == 200 and has_verdict and "review evidence" in cmp_txt.lower(),
                f"ids={compare_ids} verdict_visible={has_verdict}",
            )
            page.screenshot(path=os.path.join(SHOT_DIR, "05_compare_dark_desktop.png"), full_page=False)

        # 6. Mobile Responsive Check (390×844)
        page.set_viewport_size({"width": 390, "height": 844})
        page.goto(BASE_FE + "/", wait_until="networkidle", timeout=25000)
        page.wait_for_timeout(600)
        overflow_x = page.evaluate("() => document.documentElement.scrollWidth > document.documentElement.clientWidth")
        check("mobile_home_no_horizontal_overflow", not overflow_x, f"overflow_x={overflow_x}")
        page.screenshot(path=os.path.join(SHOT_DIR, "06_home_dark_mobile.png"), full_page=False)

        check("zero_page_errors", len(page_errors) == 0, f"count={len(page_errors)} errs={page_errors[:3]}")
        check("zero_5xx_responses", len(server_5xx) == 0, f"count={len(server_5xx)} errs={server_5xx[:3]}")
        browser.close()

    if failures:
        print("REDESIGN_E2E_FAILURES:", failures, flush=True)
        return 1
    print("REDESIGN_E2E_ALL_PASSED", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

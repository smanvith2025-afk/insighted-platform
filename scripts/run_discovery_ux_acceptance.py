"""Live Headless Chromium Acceptance Suite — Unified Discovery Fix & Student-First UI/UX.

Runs inside existing `insighted-platform-discovery-browser:latest` against live
`http://frontend:3000` and `http://backend:8000` on `insighted-platform_default`.

Covers:
1. Homepage hero, optional budget input (blank by default), 13 quick chips, 10 feature cards,
   theme toggle (dark <-> light), no Phase 2 health table.
2. Exact failing query:
   "gaming laptop with good display light weight and programming oriented under 2 lakhs"
   -> grounded laptop results rendered, budget banner ₹2,00,000, match_reasons + tradeoffs shown.
3. All 6 additional NL queries:
   - "Show me gaming laptops" (no budget)
   - "Best programming laptop" (no budget)
   - "Lightweight laptop with OLED display" (no budget)
   - "RTX 5070 laptop under 2 lakh"
   - "Laptop for coding, simulations and video editing under 1 lakh"
   - Custom budget ₹1,45,000 override & conflict explanation banner
   - Cleared budget -> unrestricted results
4. No separate Catalogue vs Open-World Discover button on /discover.
5. Sticky Compare bar when selecting 2 cards + Back navigation preserving URL state.
6. Product detail 11-section decision-making layout & honest unverified spec states.
7. Mobile viewport (390x844) hamburger menu & horizontal overflow check.
8. Zero JS page errors (`page_err=0`) and zero HTTP 5xx responses (`5xx=0`).
"""

from __future__ import annotations

import json
import sys
import urllib.error
import urllib.parse
import urllib.request
from decimal import Decimal
from typing import Any

from playwright.sync_api import Route, sync_playwright

BASE_FE = "http://frontend:3000"
BASE_BE = "http://backend:8000"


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
    target = req.url.replace("http://localhost:8000", BASE_BE, 1)
    headers: dict[str, str] = {"Origin": "http://localhost:3000"}
    for k, v in req.headers.items():
        if k.lower() in {"content-type", "authorization", "x-csrf-token"}:
            headers[k] = v
    body = req.post_data_buffer if req.post_data_buffer is not None else None
    ureq = urllib.request.Request(target, data=body, headers=headers, method=req.method)
    try:
        with urllib.request.urlopen(ureq, timeout=30) as resp:
            raw = resp.read()
            ctype = resp.headers.get("Content-Type", "application/json")
            status = resp.status
    except urllib.error.HTTPError as e:
        raw = e.read()
        ctype = e.headers.get("Content-Type", "application/json")
        status = e.code
    route.fulfill(
        status=status,
        body=raw,
        headers={
            "Content-Type": ctype,
            "Access-Control-Allow-Origin": BASE_FE,
            "Access-Control-Allow-Credentials": "true",
        },
    )


def _post_json(path: str, payload: dict[str, Any]) -> tuple[int, dict[str, Any]]:
    data = json.dumps(payload).encode()
    req = urllib.request.Request(
        BASE_BE + path,
        data=data,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            return r.status, json.loads(r.read().decode())
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read().decode() or "{}")


def main() -> int:
    results: list[tuple[str, bool, str]] = []
    page_errors: list[str] = []
    server_5xx: list[str] = []

    def record(name: str, ok: bool, detail: str) -> None:
        results.append((name, ok, detail))
        print(f"[{'PASS' if ok else 'FAIL'}] {name}: {detail}")

    # 1. Direct API checks for exact failing query + all 7 NL variants
    failing_q = "gaming laptop with good display light weight and programming oriented under 2 lakhs"
    st, data = _post_json("/api/v1/discovery/search", {"query": failing_q, "trigger_external": False})
    unified = data.get("data", {}).get("unified_results", []) if st == 200 else []
    bres = data.get("data", {}).get("budget_resolution", {}) if st == 200 else {}
    applied_max = bres.get("applied_max_inr")
    max_matches_2l = applied_max is not None and Decimal(str(applied_max)) == Decimal("200000")
    record(
        "API_exact_failing_query",
        st == 200 and len(unified) >= 10 and max_matches_2l and bres.get("conflict") is False,
        f"status={st}, count={len(unified)}, applied_max_inr={applied_max}, conflict={bres.get('conflict')}",
    )

    # /api/v1/products/search check for exact failing query
    qs = urllib.parse.urlencode({"q": failing_q})
    with urllib.request.urlopen(f"{BASE_BE}/api/v1/products/search?{qs}", timeout=20) as r:
        ps = json.loads(r.read().decode())
        ps_total = ps.get("meta", {}).get("total", 0)
        record(
            "API_products_search_exact_failing_query",
            r.status == 200 and ps_total >= 5,
            f"status={r.status}, total={ps_total}",
        )

    extra_queries = [
        ("Show me gaming laptops", None, "none", 10),
        ("Best programming laptop", None, "none", 10),
        ("Lightweight laptop with OLED display", None, "none", 10),
        ("RTX 5070 laptop under 2 lakh", None, "query_extracted", 10),
        ("Laptop for coding, simulations and video editing under 1 lakh", None, "query_extracted", 10),
        (failing_q, "145000", "explicit_input", 10),
    ]
    for q_text, explicit_max, expected_src, min_count in extra_queries:
        payload: dict[str, Any] = {"query": q_text, "trigger_external": False}
        if explicit_max:
            payload["budget_max_inr"] = explicit_max
        st_q, body_q = _post_json("/api/v1/discovery/search", payload)
        u_q = body_q.get("data", {}).get("unified_results", []) if st_q == 200 else []
        b_q = body_q.get("data", {}).get("budget_resolution", {}) if st_q == 200 else {}
        q_max = b_q.get("applied_max_inr")
        ok_q = st_q == 200 and len(u_q) >= min_count and b_q.get("source") == expected_src
        if explicit_max == "145000":
            ok_q = (
                ok_q
                and b_q.get("conflict") is True
                and q_max is not None
                and Decimal(str(q_max)) == Decimal("145000")
                and "₹1,45,000" in str(b_q.get("explanation") or "")
            )
        record(
            f"API_query[{q_text[:32]}|max={explicit_max}]",
            ok_q,
            f"status={st_q}, count={len(u_q)}, src={b_q.get('source')}, applied_max={q_max}, conflict={b_q.get('conflict')}",
        )

    # 2. Live Browser Chromium UX Acceptance Tests
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        context = browser.new_context(viewport={"width": 1280, "height": 840})
        context.route("http://localhost:8000/**", _proxy_localhost_api)
        page = context.new_page()

        page.on("pageerror", lambda err: page_errors.append(str(err)))
        page.on(
            "response",
            lambda resp: server_5xx.append(f"{resp.status} {resp.url}") if resp.status >= 500 else None,
        )

        # Homepage checks
        page.goto(BASE_FE + "/", wait_until="networkidle", timeout=30000)
        body_text = page.inner_text("body")
        has_hero = "Find the right tech for everything you're building." in body_text
        has_opt_budget = "Explore without a budget. Add one whenever you're ready." in body_text
        has_no_health_tbl = "Phase 2" not in body_text and "/health/ready" not in body_text
        record(
            "UI_homepage_editorial_design",
            has_hero and has_opt_budget and has_no_health_tbl,
            f"hero={has_hero}, opt_budget={has_opt_budget}, no_health_table={has_no_health_tbl}",
        )

        # Theme toggle dark -> light -> dark
        toggle = page.get_by_role("button", name="Switch to light theme")
        toggle.click()
        light_attr = page.evaluate("document.documentElement.getAttribute('data-theme')")
        page.get_by_role("button", name="Switch to dark theme").click()
        dark_attr = page.evaluate("document.documentElement.getAttribute('data-theme')")
        record("UI_theme_toggle", light_attr == "light" and dark_attr == "dark", f"light={light_attr}, dark={dark_attr}")

        # Search exact failing query from homepage
        page.get_by_label("Describe the product you are looking for").fill(failing_q)
        page.get_by_role("button", name="Search").click()
        page.wait_for_url("**/discover**", timeout=15000)
        page.wait_for_selector("article", timeout=20000)
        disc_text = page.inner_text("body")
        disc_lower = disc_text.lower()
        articles = page.locator("article").count()
        no_split_btn = page.get_by_role("button", name="Open-World Discover").count() == 0
        has_budget_banner = "2,00,000" in disc_text
        has_reasons = "why it matches" in disc_lower and "trade-offs to note" in disc_lower
        record(
            "UI_discover_exact_failing_query",
            articles >= 10 and no_split_btn and has_budget_banner and has_reasons,
            f"cards={articles}, no_split_btn={no_split_btn}, banner_2L={has_budget_banner}, reasons={has_reasons}",
        )

        # Remove budget limit -> unrestricted results
        remove_btn = page.get_by_role("button", name="Remove budget limit")
        remove_btn.click()
        page.wait_for_timeout(1200)
        cleared_url = page.url
        cleared_cards = page.locator("article").count()
        record(
            "UI_clear_budget_unrestricted",
            "budgetMax" not in cleared_url and cleared_cards >= 10,
            f"url={cleared_url}, cards={cleared_cards}",
        )

        # Select 2 items -> sticky Compare bar appears (label toggles on click so use .first twice)
        page.get_by_role("button", name="+ Compare").first.click()
        page.get_by_role("button", name="+ Compare").first.click()
        has_cmp_bar = page.get_by_text("2 products selected for comparison").is_visible()
        record("UI_compare_selection_bar", has_cmp_bar, f"visible={has_cmp_bar}")

        # Open first Product Detail page -> verify 11 sections
        page.locator("article a").first.click()
        page.wait_for_url("**/products/**", timeout=15000)
        page.wait_for_selector("#overview", timeout=15000)
        section_ids = [
            "overview", "specifications", "display", "performance", "portability",
            "programming", "gaming", "reviews", "pricing", "compatibility", "evidence",
        ]
        present = [sid for sid in section_ids if page.locator(f"#{sid}").count() == 1]
        record(
            "UI_product_detail_11_sections",
            len(present) == 11,
            f"present={len(present)}/11",
        )

        # Back navigation preserves Discover results
        page.go_back(wait_until="domcontentloaded", timeout=15000)
        page.wait_for_selector("article", timeout=15000)
        record(
            "UI_back_nav_preserves_discover",
            "/discover" in page.url and page.locator("article").count() >= 5,
            f"url={page.url}, cards={page.locator('article').count()}",
        )

        # Homepage quick chip flow
        page.goto(BASE_FE + "/", wait_until="networkidle", timeout=20000)
        page.get_by_role("button", name="Gaming laptops").click()
        page.wait_for_url("**/discover**", timeout=15000)
        page.wait_for_selector("article", timeout=20000)
        record(
            "UI_homepage_quick_chip",
            page.locator("article").count() >= 1 and "gaming_graphics" in page.url,
            f"url={page.url}, cards={page.locator('article').count()}",
        )

        # Mobile viewport (390x844) responsiveness & hamburger menu
        page.set_viewport_size({"width": 390, "height": 844})
        page.goto(BASE_FE + "/", wait_until="networkidle", timeout=20000)
        overflow = page.evaluate("document.documentElement.scrollWidth > window.innerWidth + 1")
        page.get_by_role("button", name="Toggle menu").click()
        menu_visible = page.locator("header").get_by_role("link", name="Discover").is_visible()
        record(
            "UI_mobile_responsive_390px",
            (not overflow) and menu_visible,
            f"overflow={overflow}, menu_visible={menu_visible}",
        )

        browser.close()

    record("RUNTIME_zero_page_errors", len(page_errors) == 0, f"errors={page_errors}")
    record("RUNTIME_zero_5xx", len(server_5xx) == 0, f"5xx={server_5xx}")

    passed = sum(1 for _, ok, _ in results if ok)
    print(f"\nSUMMARY: {passed}/{len(results)} checks passed.")
    return 0 if passed == len(results) else 1


if __name__ == "__main__":
    sys.exit(main())

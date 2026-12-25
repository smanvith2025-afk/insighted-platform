"""LIVE End-to-End Open-World Product Intelligence Verification & Browser Journey (Test 8).

Runs inside existing `insighted-platform-discovery-browser:latest` against live
`http://frontend:3000` and `http://backend:8000` on `insighted-platform_default`.

Performs REAL (non-mocked!) live external discovery against:
- Official ASUS / ROG India JSON API (exact Indian SKUs, PartNo, specs, CDN images)
- Notebookcheck (multi-brand generations, deep lab specs, pro reviews & scores)
- PrimeABGB India public WooCommerce Store API (real live INR prices & stock status)
- Hacker News Algolia JSON API (real engineer/owner commentary scored with LightGBM + TreeSHAP)
- YouTube Independent Reviewer Atom feeds (Jarrod'sTech, Matthew Moniz, Dave2D, Just Josh)
"""

from __future__ import annotations

import json
import sys
import urllib.error
import urllib.request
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
        with urllib.request.urlopen(ureq, timeout=45) as resp:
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


def _post_json(path: str, payload: dict[str, Any], timeout: int = 60) -> tuple[int, dict[str, Any]]:
    data = json.dumps(payload).encode()
    req = urllib.request.Request(
        BASE_BE + path,
        data=data,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.status, json.loads(r.read().decode())
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read().decode() or "{}")


def _get_json(path: str, timeout: int = 30) -> tuple[int, dict[str, Any]]:
    req = urllib.request.Request(BASE_BE + path, method="GET")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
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

    # 1. LIVE Discovery: ASUS ROG Zephyrus G14 (multiple generations/SKUs + specs + pro review)
    st_g14, d_g14 = _post_json(
        "/api/v1/discovery/search",
        {"query": "ASUS ROG Zephyrus G14", "trigger_external": True, "wait_seconds": 5.0},
    )
    g14_data = d_g14.get("data", {}) if st_g14 == 200 else {}
    g14_sources = {s["source_key"]: s for s in g14_data.get("source_status_summary", [])}
    g14_cards = g14_data.get("unified_results", [])
    g14_ext = [c for c in g14_cards if not c.get("is_demo_seed")]
    g14_gens = sorted({c.get("generation_year") for c in g14_ext if c.get("generation_year")})
    g14_specs_cnt = sum(len(c.get("specifications") or []) for c in g14_ext)
    g14_models = [c.get("model_number") for c in g14_ext if c.get("model_number")]
    print("  G14 sources:", {k: v.get("status") for k, v in g14_sources.items() if k in {"notebookcheck_catalog", "asus_india_catalog", "primeabgb_in", "wikidata_catalog", "open_icecat"}})
    print(f"  G14 discovered variants={len(g14_ext)}, gens={g14_gens}, models={g14_models[:8]}, total_specs={g14_specs_cnt}")
    record(
        "LIVE_G14_multi_config_discovery",
        st_g14 == 200 and len(g14_ext) >= 3 and g14_specs_cnt >= 6,
        f"status={st_g14}, ext_variants={len(g14_ext)}, gens={g14_gens}, total_specs={g14_specs_cnt}",
    )

    # 2. LIVE Review Research on first discovered G14 variant
    target_var = next((c for c in g14_ext if c.get("model_number")), g14_ext[0] if g14_ext else None)
    if target_var:
        vid = target_var["variant_id"]
        st_rv, d_rv = _post_json(f"/api/v1/reviews/variants/{vid}/research", {}, timeout=45)
        rv_data = d_rv.get("data", {}) if st_rv == 200 else {}
        pro_cnt = len(rv_data.get("professional_reviews") or [])
        bm_cnt = len(rv_data.get("benchmarks") or [])
        own_cnt = rv_data.get("deduplicated_review_count", 0)
        topic_cnt = len(rv_data.get("topic_sentiments") or [])
        record(
            "LIVE_G14_review_and_benchmark_research",
            st_rv == 200 and (pro_cnt + own_cnt) >= 1,
            f"status={st_rv}, pro_reviews={pro_cnt}, benchmarks={bm_cnt}, dedup_owner={own_cnt}, topics={topic_cnt}",
        )
    else:
        record("LIVE_G14_review_and_benchmark_research", False, "No discovered G14 variant available")

    # 3. LIVE Pricing: Lenovo LOQ & Dell XPS 14 via PrimeABGB India
    st_loq, d_loq = _post_json(
        "/api/v1/discovery/search",
        {"query": "Lenovo LOQ 15", "trigger_external": True, "wait_seconds": 5.0},
    )
    loq_cards = d_loq.get("data", {}).get("unified_results", []) if st_loq == 200 else []
    loq_priced = [c for c in loq_cards if c.get("price_inr") is not None]
    record(
        "LIVE_PrimeABGB_real_INR_pricing",
        st_loq == 200 and len(loq_priced) >= 1,
        f"status={st_loq}, total={len(loq_cards)}, priced={len(loq_priced)}, sample={[c.get('price_inr') for c in loq_priced[:3]]}",
    )

    # 4. LIVE Natural-language query under ₹2 lakh (always-on catalogue + external!)
    nl_q = "Gaming laptop with excellent display, lightweight, good battery life and strong programming performance under ₹2 lakh"
    st_nl, d_nl = _post_json(
        "/api/v1/discovery/search",
        {"query": nl_q, "trigger_external": True, "wait_seconds": 5.0},
    )
    nl_data = d_nl.get("data", {}) if st_nl == 200 else {}
    nl_cards = nl_data.get("unified_results", [])
    nl_sources = {s["source_key"]: s.get("status") for s in nl_data.get("source_status_summary", [])}
    nl_ext_cnt = sum(1 for c in nl_cards if not c.get("is_demo_seed"))
    record(
        "LIVE_NL_query_always_on_unified",
        st_nl == 200
        and nl_data.get("catalogue_status") == "succeeded"
        and len(nl_cards) >= 10
        and any(k in nl_sources for k in ("notebookcheck_catalog", "asus_india_catalog", "primeabgb_in")),
        f"status={st_nl}, total={len(nl_cards)}, discovered={nl_ext_cnt}, budget={nl_data.get('budget_resolution', {}).get('applied_max_inr')}",
    )

    # 5. Product Family Detail API shows ALL discovered G14 generations/configs
    st_fam, d_fam = _get_json("/api/v1/products/asus-rog-zephyrus-g14")
    fam_vars = d_fam.get("data", {}).get("variants", []) if st_fam == 200 else []
    record(
        "API_G14_family_expansion",
        st_fam == 200 and len(fam_vars) >= 3,
        f"status={st_fam}, variants={len(fam_vars)}, labels={[v.get('variant_label') for v in fam_vars[:5]]}",
    )

    # 6. TEST 8: Full Real Headless Chromium Browser Journey
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        context = browser.new_context(viewport={"width": 1280, "height": 860})
        context.route("http://localhost:8000/**", _proxy_localhost_api)
        page = context.new_page()
        page.on("pageerror", lambda err: page_errors.append(str(err)))
        page.on(
            "response",
            lambda resp: server_5xx.append(f"{resp.status} {resp.url}") if resp.status >= 500 else None,
        )

        # Search NL query from Homepage
        page.goto(BASE_FE + "/", wait_until="networkidle", timeout=25000)
        page.get_by_label("Describe the product you are looking for").fill(nl_q)
        page.get_by_role("button", name="Search").click()
        page.wait_for_url("**/discover**", timeout=20000)
        page.wait_for_selector("article", timeout=35000)
        cards_cnt = page.locator("article").count()
        record("BROWSER_nl_unified_results", cards_cnt >= 10, f"url={page.url}, cards={cards_cnt}")

        # Open ASUS ROG Zephyrus G14 family page and inspect all 12 sections
        page.goto(BASE_FE + "/products/asus-rog-zephyrus-g14", wait_until="networkidle", timeout=30000)
        page.wait_for_selector("#overview", timeout=20000)
        page.wait_for_timeout(1500)
        sec_ids = [
            "overview", "configuration", "specifications", "display-performance", "suitability",
            "pro-reviews", "owner-reviews", "review-trust", "seller-offers", "price-history",
            "compatibility", "evidence",
        ]
        present = [s for s in sec_ids if page.locator(f"#{s}").count() == 1]
        cfg_btns = page.locator("#configuration button").count()
        # Select first discovered (non-starter) config button if available
        discovered_btn = page.locator("#configuration button", has_text="Discovered").first
        if discovered_btn.count() > 0:
            discovered_btn.click()
            page.wait_for_timeout(1800)
        page_text = page.inner_text("body")
        has_pro_or_owner = ("Notebookcheck" in page_text) or ("YouTube" in page_text) or ("Exact config" in page_text) or ("Family level" in page_text)
        record(
            "BROWSER_G14_12_sections_and_configs",
            len(present) == 12 and cfg_btns >= 3 and has_pro_or_owner,
            f"sections={len(present)}/12, config_buttons={cfg_btns}, has_review_evidence={has_pro_or_owner}",
        )

        # Open Compare page for discovered G14 configs
        cmp_link = page.locator("#configuration a", has_text="Compare family configs")
        if cmp_link.count() > 0:
            cmp_link.click()
            page.wait_for_url("**/compare**", timeout=20000)
            page.wait_for_timeout(1500)
            record("BROWSER_compare_family_configs", "/compare" in page.url, f"url={page.url}")

        browser.close()

    record("RUNTIME_zero_page_errors", len(page_errors) == 0, f"errors={page_errors}")
    record("RUNTIME_zero_5xx", len(server_5xx) == 0, f"5xx={server_5xx}")

    passed = sum(1 for _, ok, _ in results if ok)
    print(f"\nLIVE E2E SUMMARY: {passed}/{len(results)} checks passed.")
    return 0 if passed == len(results) else 1


if __name__ == "__main__":
    sys.exit(main())

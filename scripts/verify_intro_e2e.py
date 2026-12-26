"""Headless Chromium verification for the Cinematic Center-to-Navbar Logo Intro Animation."""

from __future__ import annotations

import os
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

    def check(name: str, ok: bool, detail: str) -> None:
        print(f"[{'PASS' if ok else 'FAIL'}] {name}: {detail}", flush=True)
        if not ok:
            failures.append(f"{name}: {detail}")

    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)

        # ── Desktop fresh opening (1440×900) ────────────────────────────────────
        ctx_desk = browser.new_context(viewport={"width": 1440, "height": 900})
        ctx_desk.route("http://localhost:8000/**", _proxy_localhost_api)
        page = ctx_desk.new_page()

        console_errors: list[str] = []
        hydration_warnings: list[str] = []
        page_errors: list[str] = []
        server_5xx: list[str] = []

        def on_console(msg) -> None:
            txt = msg.text
            low = txt.lower()
            if "hydrat" in low or "did not match" in low:
                hydration_warnings.append(txt)
            if msg.type == "error":
                console_errors.append(txt)

        page.on("console", on_console)
        page.on("pageerror", lambda err: page_errors.append(str(err)))
        page.on("response", lambda res: server_5xx.append(f"{res.status} {res.url}") if res.status >= 500 else None)

        page.goto(BASE_FE + "/", wait_until="domcontentloaded", timeout=25000)
        # Stage 1: wait ~380ms for centered logo intro
        page.wait_for_selector("[data-testid='intro-traveling-logo']", timeout=5000)
        page.wait_for_timeout(380)

        stage1 = page.evaluate("""() => {
            const travel = document.querySelector("[data-testid='intro-traveling-logo']");
            const navLogo = document.querySelector("[data-testid='navbar-brand-logo']");
            const backdrop = document.querySelector("[data-testid='intro-backdrop']");
            const tr = travel ? travel.getBoundingClientRect() : null;
            const nr = navLogo ? navLogo.getBoundingClientRect() : null;
            return {
                hasBackdrop: !!backdrop,
                travelOpacity: travel ? getComputedStyle(travel).opacity : null,
                navLogoOpacity: navLogo ? getComputedStyle(navLogo).opacity : null,
                backdropBg: backdrop ? getComputedStyle(backdrop).backgroundColor : null,
                travelCenterX: tr ? tr.left + tr.width / 2 : null,
                travelCenterY: tr ? tr.top + tr.height / 2 : null,
                navRect: nr ? { left: nr.left, top: nr.top, width: nr.width, height: nr.height } : null,
            };
        }""")
        page.screenshot(path=os.path.join(SHOT_DIR, "01_desktop_stage1_center.png"), full_page=False)
        centered_ok = (
            stage1["travelCenterX"] is not None
            and abs(stage1["travelCenterX"] - 720) < 12
            and abs(stage1["travelCenterY"] - 450) < 12
        )
        check(
            "desktop_stage1_centered_single_logo",
            stage1["hasBackdrop"] and centered_ok and stage1["navLogoOpacity"] == "0",
            f"center=({stage1['travelCenterX']},{stage1['travelCenterY']}) navOpacity={stage1['navLogoOpacity']} bg={stage1['backdropBg']}",
        )

        # Stage 2: mid-travel (~480ms later -> ~860ms total)
        page.wait_for_timeout(480)
        stage2 = page.evaluate("""() => {
            const travel = document.querySelector("[data-testid='intro-traveling-logo']");
            const backdrop = document.querySelector("[data-testid='intro-backdrop']");
            const tr = travel ? travel.getBoundingClientRect() : null;
            return {
                present: !!travel,
                backdropOpacity: backdrop ? parseFloat(getComputedStyle(backdrop).opacity) : null,
                backdropPointerEvents: backdrop ? getComputedStyle(backdrop).pointerEvents : null,
                travelCenterX: tr ? tr.left + tr.width / 2 : null,
                travelCenterY: tr ? tr.top + tr.height / 2 : null,
                travelWidth: tr ? tr.width : null,
            };
        }""")
        page.screenshot(path=os.path.join(SHOT_DIR, "02_desktop_stage2_travel.png"), full_page=False)
        check(
            "desktop_stage2_traveling",
            stage2["present"]
            and stage2["travelCenterX"] is not None
            and stage2["travelCenterX"] < 700
            and stage2["travelCenterY"] < 430
            and stage2["backdropPointerEvents"] == "none",
            f"pos=({stage2['travelCenterX']},{stage2['travelCenterY']}) backdropOpacity={stage2['backdropOpacity']} pe={stage2['backdropPointerEvents']}",
        )

        # Stage 3: settled (~900ms later -> ~1760ms total)
        page.wait_for_timeout(900)
        stage3 = page.evaluate("""() => {
            const travel = document.querySelector("[data-testid='intro-traveling-logo']");
            const backdrop = document.querySelector("[data-testid='intro-backdrop']");
            const navLogo = document.querySelector("[data-testid='navbar-brand-logo']");
            const header = document.querySelector("header");
            const h1 = document.querySelector("h1");
            const nr = navLogo ? navLogo.getBoundingClientRect() : null;
            return {
                overlayUnmounted: !travel && !backdrop,
                navLogoOpacity: navLogo ? getComputedStyle(navLogo).opacity : null,
                headerOpacity: header ? getComputedStyle(header).opacity : null,
                h1Opacity: h1 ? getComputedStyle(h1).opacity : null,
                navRect: nr ? { left: nr.left, top: nr.top, width: nr.width, height: nr.height } : null,
                dataIntroAttr: document.documentElement.getAttribute("data-intro"),
            };
        }""")
        page.screenshot(path=os.path.join(SHOT_DIR, "03_desktop_stage3_settled.png"), full_page=False)
        dx = abs(stage1["navRect"]["left"] - stage3["navRect"]["left"]) if stage1["navRect"] and stage3["navRect"] else 999
        dy = abs(stage1["navRect"]["top"] - stage3["navRect"]["top"]) if stage1["navRect"] and stage3["navRect"] else 999
        check(
            "desktop_stage3_settled_and_aligned",
            stage3["overlayUnmounted"]
            and stage3["navLogoOpacity"] == "1"
            and stage3["headerOpacity"] == "1"
            and stage3["h1Opacity"] == "1"
            and dx <= 1.0
            and dy <= 1.0
            and stage3["dataIntroAttr"] is None,
            f"overlayUnmounted={stage3['overlayUnmounted']} navOp={stage3['navLogoOpacity']} hdrOp={stage3['headerOpacity']} h1Op={stage3['h1Opacity']} drift=({dx:.2f},{dy:.2f})px",
        )

        # Search interaction works immediately after intro
        page.get_by_label("Describe the product you are looking for").fill("programming laptop")
        page.get_by_role("button", name="Search").click()
        page.wait_for_url("**/discover**", timeout=15000)
        page.wait_for_timeout(300)

        # Internal navigation back to / MUST NOT replay intro
        page.locator("header a[aria-label='InsightEd home']").click()
        page.wait_for_url(BASE_FE + "/", timeout=15000)
        page.wait_for_timeout(250)
        replay_internal = page.locator("[data-testid='intro-backdrop']").count()
        check("internal_nav_does_not_replay", replay_internal == 0, f"backdrop_count={replay_internal}")

        # Browser reload on / MUST NOT replay intro or emit hydration warnings
        page.reload(wait_until="networkidle", timeout=25000)
        page.wait_for_timeout(250)
        replay_reload = page.locator("[data-testid='intro-backdrop']").count()
        nav_op_reload = page.evaluate("() => getComputedStyle(document.querySelector(\"[data-testid='navbar-brand-logo']\")).opacity")
        check("reload_skips_intro_no_hydration_errors", replay_reload == 0 and nav_op_reload == "1", f"backdrop={replay_reload} navOp={nav_op_reload}")

        ctx_desk.close()

        # ── Mobile fresh opening (390×844) ──────────────────────────────────────
        ctx_mob = browser.new_context(viewport={"width": 390, "height": 844})
        ctx_mob.route("http://localhost:8000/**", _proxy_localhost_api)
        pm = ctx_mob.new_page()
        pm.on("console", on_console)
        pm.on("pageerror", lambda err: page_errors.append(str(err)))
        pm.goto(BASE_FE + "/", wait_until="domcontentloaded", timeout=25000)
        pm.wait_for_selector("[data-testid='intro-traveling-logo']", timeout=5000)
        pm.wait_for_timeout(380)
        m1 = pm.evaluate("""() => {
            const tr = document.querySelector("[data-testid='intro-traveling-logo']").getBoundingClientRect();
            return { cx: tr.left + tr.width / 2, cy: tr.top + tr.height / 2 };
        }""")
        pm.screenshot(path=os.path.join(SHOT_DIR, "04_mobile_stage1_center.png"), full_page=False)
        check(
            "mobile_stage1_centered",
            abs(m1["cx"] - 195) < 12 and abs(m1["cy"] - 422) < 12,
            f"center=({m1['cx']},{m1['cy']})",
        )
        pm.wait_for_timeout(1350)
        m3 = pm.evaluate("""() => ({
            overlayUnmounted: !document.querySelector("[data-testid='intro-backdrop']"),
            overflowX: document.documentElement.scrollWidth > document.documentElement.clientWidth,
            navOp: getComputedStyle(document.querySelector("[data-testid='navbar-brand-logo']")).opacity,
        })""")
        pm.screenshot(path=os.path.join(SHOT_DIR, "05_mobile_stage3_settled.png"), full_page=False)
        check(
            "mobile_stage3_settled_no_overflow",
            m3["overlayUnmounted"] and not m3["overflowX"] and m3["navOp"] == "1",
            str(m3),
        )
        ctx_mob.close()

        # ── Reduced motion skips intro immediately ──────────────────────────────
        ctx_rm = browser.new_context(viewport={"width": 1440, "height": 900}, reduced_motion="reduce")
        ctx_rm.route("http://localhost:8000/**", _proxy_localhost_api)
        pr = ctx_rm.new_page()
        pr.on("console", on_console)
        pr.on("pageerror", lambda err: page_errors.append(str(err)))
        pr.goto(BASE_FE + "/", wait_until="domcontentloaded", timeout=25000)
        pr.wait_for_timeout(200)
        rm_state = pr.evaluate("""() => ({
            backdropCount: document.querySelectorAll("[data-testid='intro-backdrop']").length,
            navOp: getComputedStyle(document.querySelector("[data-testid='navbar-brand-logo']")).opacity,
            h1Op: getComputedStyle(document.querySelector("h1")).opacity,
        })""")
        check(
            "reduced_motion_skips_intro",
            rm_state["backdropCount"] == 0 and rm_state["navOp"] == "1",
            str(rm_state),
        )
        ctx_rm.close()

        # ── Light theme first visit renders crisp dark intro then reveals light theme ──
        ctx_lt = browser.new_context(viewport={"width": 1440, "height": 900})
        ctx_lt.add_init_script("try{localStorage.setItem('insighted_theme','light')}catch(e){}")
        ctx_lt.route("http://localhost:8000/**", _proxy_localhost_api)
        pl = ctx_lt.new_page()
        pl.goto(BASE_FE + "/", wait_until="domcontentloaded", timeout=25000)
        pl.wait_for_selector("[data-testid='intro-traveling-logo']", timeout=5000)
        pl.wait_for_timeout(350)
        lt1 = pl.evaluate("""() => {
            const logo = document.querySelector("[data-testid='intro-traveling-logo']");
            return {
                logoTheme: logo ? logo.getAttribute("data-theme") : null,
                wordColor: logo ? getComputedStyle(logo.querySelector("span span:last-child")).color : null,
            };
        }""")
        pl.wait_for_timeout(1400)
        lt3 = pl.evaluate("""() => ({
            docTheme: document.documentElement.getAttribute("data-theme"),
            bodyBg: getComputedStyle(document.body).backgroundColor,
        })""")
        check(
            "light_theme_compat",
            lt1["logoTheme"] == "dark" and lt3["docTheme"] == "light",
            f"stage1={lt1} settled={lt3}",
        )
        ctx_lt.close()

        check("zero_hydration_warnings", len(hydration_warnings) == 0, f"count={len(hydration_warnings)} msgs={hydration_warnings[:2]}")
        check("zero_console_errors", len(console_errors) == 0, f"count={len(console_errors)} msgs={console_errors[:3]}")
        check("zero_page_errors", len(page_errors) == 0, f"count={len(page_errors)} msgs={page_errors[:3]}")
        check("zero_5xx_responses", len(server_5xx) == 0, f"count={len(server_5xx)} msgs={server_5xx[:3]}")

        browser.close()

    if failures:
        print("INTRO_E2E_FAILURES:", failures, flush=True)
        return 1
    print("INTRO_E2E_ALL_PASSED", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

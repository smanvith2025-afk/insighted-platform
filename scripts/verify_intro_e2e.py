"""Headless Chromium visual & functional verification for the 4.4s Winged Intro & Laptop Hero."""

from __future__ import annotations

import os
import time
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

        # ── 1. Desktop fresh opening (1440×900) — full 4.45s choreography ──────
        ctx_desk = browser.new_context(viewport={"width": 1440, "height": 900})
        ctx_desk.route("http://localhost:8000/**", _proxy_localhost_api)
        page = ctx_desk.new_page()

        home_console_errors: list[str] = []
        hydration_warnings: list[str] = []
        page_errors: list[str] = []
        server_5xx: list[str] = []
        on_home = [True]

        def on_console(msg) -> None:
            txt = msg.text
            low = txt.lower()
            if "hydrat" in low or "did not match" in low:
                hydration_warnings.append(txt)
            if msg.type == "error" and on_home[0]:
                home_console_errors.append(txt)

        page.on("console", on_console)
        page.on("pageerror", lambda err: page_errors.append(str(err)))
        page.on("response", lambda res: server_5xx.append(f"{res.status} {res.url}") if res.status >= 500 else None)

        page.goto(BASE_FE + "/", wait_until="domcontentloaded", timeout=25000)
        page.wait_for_selector("[data-testid='intro-traveling-logo']", timeout=5000)
        t0 = time.monotonic()

        # Stage 1 (~820ms): calm central hold before wings unfold
        page.wait_for_timeout(820)
        s1 = page.evaluate("""() => {
            const travel = document.querySelector("[data-testid='intro-traveling-logo']");
            const wings = document.querySelector("[data-testid='intro-snitch-wings']");
            const navLogo = document.querySelector("[data-testid='navbar-brand-logo']");
            const backdrop = document.querySelector("[data-testid='intro-backdrop']");
            const tr = travel.getBoundingClientRect();
            const nr = navLogo.getBoundingClientRect();
            return {
                wingStage: wings ? wings.getAttribute("data-wing-stage") : null,
                navLogoOpacity: getComputedStyle(navLogo).opacity,
                backdropBg: getComputedStyle(backdrop).backgroundColor,
                cx: tr.left + tr.width / 2,
                cy: tr.top + tr.height / 2,
                navRect: { left: nr.left, top: nr.top, width: nr.width, height: nr.height },
            };
        }""")
        page.screenshot(path=os.path.join(SHOT_DIR, "01_desktop_stage1_hold.png"), full_page=False)
        check(
            "desktop_stage1_calm_hold",
            s1["wingStage"] == "hidden"
            and s1["navLogoOpacity"] == "0"
            and abs(s1["cx"] - 720) < 12
            and abs(s1["cy"] - 450) < 12,
            f"center=({s1['cx']:.1f},{s1['cy']:.1f}) wingStage={s1['wingStage']} navOp={s1['navLogoOpacity']}",
        )

        # Stage 2/3 (~2120ms): wings fully unfolded & fluttering subtly
        wait_to_wings = max(100, int((2.12 - (time.monotonic() - t0)) * 1000))
        page.wait_for_timeout(wait_to_wings)
        s2 = page.evaluate("""() => {
            const wings = document.querySelector("[data-testid='intro-snitch-wings']");
            const svgs = wings ? Array.from(wings.querySelectorAll("svg")) : [];
            const rects = svgs.map(s => {
                const r = s.getBoundingClientRect();
                return { left: r.left, right: r.right, width: r.width, height: r.height, op: getComputedStyle(s).opacity };
            });
            return {
                wingStage: wings ? wings.getAttribute("data-wing-stage") : null,
                svgCount: svgs.length,
                rects,
            };
        }""")
        page.screenshot(path=os.path.join(SHOT_DIR, "02_desktop_stage2_wings_open.png"), full_page=False)
        wings_sym_ok = (
            s2["svgCount"] == 2
            and s2["wingStage"] in ("unfolding", "flutter")
            and s2["rects"][0]["width"] > 150
            and s2["rects"][1]["width"] > 150
            and s2["rects"][0]["left"] > 100
            and s2["rects"][1]["right"] < 1340
            and abs((720 - s2["rects"][0]["left"]) - (s2["rects"][1]["right"] - 720)) < 16
        )
        check(
            "desktop_stage2_symmetrical_wings_open",
            wings_sym_ok,
            f"wingStage={s2['wingStage']} left={s2['rects'][0] if s2['rects'] else None} right={s2['rects'][1] if len(s2['rects'])>1 else None}",
        )

        # Stage 4 (~3220ms): mid-journey toward navbar, wings retracting, backdrop releasing
        wait_to_travel = max(100, int((3.22 - (time.monotonic() - t0)) * 1000))
        page.wait_for_timeout(wait_to_travel)
        s4 = page.evaluate("""() => {
            const travel = document.querySelector("[data-testid='intro-traveling-logo']");
            const wings = document.querySelector("[data-testid='intro-snitch-wings']");
            const backdrop = document.querySelector("[data-testid='intro-backdrop']");
            const tr = travel ? travel.getBoundingClientRect() : null;
            return {
                present: !!travel,
                wingStage: wings ? wings.getAttribute("data-wing-stage") : null,
                cx: tr ? tr.left + tr.width / 2 : null,
                cy: tr ? tr.top + tr.height / 2 : null,
                pe: backdrop ? getComputedStyle(backdrop).pointerEvents : null,
            };
        }""")
        page.screenshot(path=os.path.join(SHOT_DIR, "03_desktop_stage4_traveling.png"), full_page=False)
        check(
            "desktop_stage4_slow_journey_and_retract",
            s4["present"]
            and s4["cx"] is not None
            and 70 < s4["cx"] < 660
            and 25 < s4["cy"] < 420
            and s4["wingStage"] == "retracting"
            and s4["pe"] == "none",
            f"pos=({s4['cx']},{s4['cy']}) wingStage={s4['wingStage']} pe={s4['pe']}",
        )

        # Measure exact logo settlement timestamp (~4.13s)
        page.wait_for_function("() => !document.querySelector(\"[data-testid='intro-traveling-logo']\")", timeout=4000)
        logo_settled_s = time.monotonic() - t0
        # Wait ~500ms more for hero + secondary laptop fins to finish unfolding (~4.6s total)
        page.wait_for_timeout(550)
        total_settled_s = time.monotonic() - t0

        s5 = page.evaluate("""() => {
            const navLogo = document.querySelector("[data-testid='navbar-brand-logo']");
            const header = document.querySelector("header");
            const h1 = document.querySelector("h1");
            const img = document.querySelector("img[src='/images/hero-laptop.jpg']");
            const heroWings = document.querySelector("[data-testid='hero-laptop-wings']");
            const nr = navLogo.getBoundingClientRect();
            const ir = img ? img.getBoundingClientRect() : null;
            // Measure actual rendered laptop image brightness via canvas
            let avgLum = 0, brightPct = 0;
            if (img && img.complete && img.naturalWidth > 0) {
                const c = document.createElement("canvas");
                c.width = 120; c.height = 68;
                const g = c.getContext("2d");
                g.drawImage(img, 0, 0, 120, 68);
                const d = g.getImageData(0, 0, 120, 68).data;
                let sum = 0, bright = 0;
                for (let i = 0; i < d.length; i += 4) {
                    const l = 0.299*d[i] + 0.587*d[i+1] + 0.114*d[i+2];
                    sum += l;
                    if (l > 85) bright++;
                }
                const tot = 120 * 68;
                avgLum = +(sum / tot).toFixed(1);
                brightPct = +((bright / tot) * 100).toFixed(1);
            }
            const finSvgs = heroWings ? Array.from(heroWings.querySelectorAll("svg")) : [];
            const finTopDiff =
                finSvgs.length === 2
                    ? Math.abs(finSvgs[0].getBoundingClientRect().top - finSvgs[1].getBoundingClientRect().top)
                    : 999;
            return {
                navOp: getComputedStyle(navLogo).opacity,
                hdrOp: getComputedStyle(header).opacity,
                h1Op: getComputedStyle(h1).opacity,
                navRect: { left: nr.left, top: nr.top, width: nr.width, height: nr.height },
                imgNaturalW: img ? img.naturalWidth : 0,
                imgRect: ir ? { w: ir.width, h: ir.height } : null,
                avgLum,
                brightPct,
                hasHeroWings: finSvgs.length === 2 && finTopDiff <= 1.0,
                finTopDiff,
                dataIntro: document.documentElement.getAttribute("data-intro"),
            };
        }""")
        page.screenshot(path=os.path.join(SHOT_DIR, "04_desktop_stage5_settled_dark.png"), full_page=False)
        dx = abs(s1["navRect"]["left"] - s5["navRect"]["left"])
        dy = abs(s1["navRect"]["top"] - s5["navRect"]["top"])
        check(
            "desktop_stage5_duration_alignment_and_visible_laptop",
            3.7 <= logo_settled_s <= 4.8
            and s5["navOp"] == "1"
            and s5["hdrOp"] == "1"
            and s5["h1Op"] == "1"
            and dx <= 1.0
            and dy <= 1.0
            and s5["imgNaturalW"] >= 1200
            and s5["avgLum"] >= 28.0
            and s5["brightPct"] >= 14.0
            and s5["hasHeroWings"]
            and s5["dataIntro"] is None,
            f"logoSettled={logo_settled_s:.2f}s total={total_settled_s:.2f}s drift=({dx:.2f},{dy:.2f})px lum={s5['avgLum']} brightPct={s5['brightPct']}% heroWings={s5['hasHeroWings']}",
        )

        # Light theme check on settled homepage (laptop + metallic architectural fins visible on #FAFAF9)
        page.get_by_role("button", name="Switch to light theme").click()
        page.wait_for_timeout(400)
        page.screenshot(path=os.path.join(SHOT_DIR, "05_desktop_settled_light.png"), full_page=False)
        page.get_by_role("button", name="Switch to dark theme").click()
        page.wait_for_timeout(250)

        # Search + internal navigation back to / must NOT replay intro
        on_home[0] = False
        page.get_by_label("Describe the product you are looking for").fill("programming laptop")
        page.get_by_role("button", name="Search").click()
        page.wait_for_url("**/discover**", timeout=15000)
        page.wait_for_timeout(250)
        page.locator("header a[aria-label='InsightEd home']").click()
        page.wait_for_url(BASE_FE + "/", timeout=15000)
        page.wait_for_timeout(300)
        on_home[0] = True
        check(
            "internal_nav_no_replay",
            page.locator("[data-testid='intro-backdrop']").count() == 0,
            f"backdrop_count={page.locator('[data-testid=\"intro-backdrop\"]').count()}",
        )

        # Reload on / skips intro cleanly
        page.reload(wait_until="networkidle", timeout=25000)
        page.wait_for_timeout(300)
        check(
            "reload_no_replay_and_laptop_visible",
            page.locator("[data-testid='intro-backdrop']").count() == 0
            and page.evaluate("() => document.querySelector(\"img[src='/images/hero-laptop.jpg']\").naturalWidth") >= 1200,
            "ok",
        )
        ctx_desk.close()

        # ── 2. Mobile fresh opening (390×844) — centered wings without clipping ─
        ctx_mob = browser.new_context(viewport={"width": 390, "height": 844})
        ctx_mob.route("http://localhost:8000/**", _proxy_localhost_api)
        pm = ctx_mob.new_page()
        pm.on("console", on_console)
        pm.on("pageerror", lambda err: page_errors.append(str(err)))
        pm.goto(BASE_FE + "/", wait_until="domcontentloaded", timeout=25000)
        pm.wait_for_selector("[data-testid='intro-traveling-logo']", timeout=5000)
        tm0 = time.monotonic()
        wait_m_wings = max(100, int((2.12 - (time.monotonic() - tm0)) * 1000))
        pm.wait_for_timeout(wait_m_wings)
        ms2 = pm.evaluate("""() => {
            const tr = document.querySelector("[data-testid='intro-traveling-logo']").getBoundingClientRect();
            const svgs = Array.from(document.querySelectorAll("[data-testid='intro-snitch-wings'] svg"));
            const rects = svgs.map(s => {
                const r = s.getBoundingClientRect();
                return { left: r.left, right: r.right, width: r.width };
            });
            return { cx: tr.left + tr.width / 2, cy: tr.top + tr.height / 2, rects };
        }""")
        pm.screenshot(path=os.path.join(SHOT_DIR, "06_mobile_stage2_wings_open.png"), full_page=False)
        mob_wings_ok = (
            abs(ms2["cx"] - 195) < 12
            and abs(ms2["cy"] - 422) < 12
            and len(ms2["rects"]) == 2
            and ms2["rects"][0]["left"] >= 8.0
            and ms2["rects"][1]["right"] <= 382.0
        )
        check(
            "mobile_wings_centered_and_unclipped",
            mob_wings_ok,
            f"center=({ms2['cx']:.1f},{ms2['cy']:.1f}) wings={ms2['rects']}",
        )

        pm.wait_for_function("() => !document.querySelector(\"[data-testid='intro-traveling-logo']\")", timeout=4500)
        pm.wait_for_timeout(600)
        ms5 = pm.evaluate("""() => {
            const img = document.querySelector("img[src='/images/hero-laptop.jpg']");
            const ir = img.getBoundingClientRect();
            return {
                overflowX: document.documentElement.scrollWidth > document.documentElement.clientWidth,
                navOp: getComputedStyle(document.querySelector("[data-testid='navbar-brand-logo']")).opacity,
                imgW: ir.width,
                imgH: ir.height,
                naturalW: img.naturalWidth,
            };
        }""")
        pm.screenshot(path=os.path.join(SHOT_DIR, "07_mobile_stage5_settled.png"), full_page=False)
        check(
            "mobile_settled_no_overflow_and_laptop_visible",
            not ms5["overflowX"] and ms5["navOp"] == "1" and ms5["imgW"] > 300 and ms5["naturalW"] >= 1200,
            str(ms5),
        )
        ctx_mob.close()

        # ── 3. Reduced motion skips intro & shows laptop immediately ────────────
        ctx_rm = browser.new_context(viewport={"width": 1440, "height": 900}, reduced_motion="reduce")
        ctx_rm.route("http://localhost:8000/**", _proxy_localhost_api)
        pr = ctx_rm.new_page()
        pr.on("console", on_console)
        pr.on("pageerror", lambda err: page_errors.append(str(err)))
        pr.goto(BASE_FE + "/", wait_until="networkidle", timeout=25000)
        pr.wait_for_timeout(260)
        rm_state = pr.evaluate("""() => {
            const img = document.querySelector("img[src='/images/hero-laptop.jpg']");
            const stage = document.querySelector("[data-testid='hero-laptop-stage']");
            return {
                backdropCount: document.querySelectorAll("[data-testid='intro-backdrop']").length,
                navOp: getComputedStyle(document.querySelector("[data-testid='navbar-brand-logo']")).opacity,
                stageOp: stage ? parseFloat(getComputedStyle(stage).opacity) : 0,
                imgNaturalW: img ? img.naturalWidth : 0,
            };
        }""")
        check(
            "reduced_motion_immediate_brand_and_laptop",
            rm_state["backdropCount"] == 0
            and rm_state["navOp"] == "1"
            and rm_state["stageOp"] >= 0.99
            and rm_state["imgNaturalW"] >= 1200,
            str(rm_state),
        )
        ctx_rm.close()

        check("zero_hydration_warnings", len(hydration_warnings) == 0, f"count={len(hydration_warnings)} msgs={hydration_warnings[:2]}")
        check("zero_home_console_errors", len(home_console_errors) == 0, f"count={len(home_console_errors)} msgs={home_console_errors[:3]}")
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

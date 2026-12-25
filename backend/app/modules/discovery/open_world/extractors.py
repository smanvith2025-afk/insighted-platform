"""7-stage deterministic product extraction pipeline with prompt-injection defense.

Extraction order:
1. JSON-LD (`application/ld+json`: Product, ProductGroup, Offer, AggregateOffer)
2. Schema.org Microdata (`itemscope` / `itemprop`)
3. OpenGraph & HTML meta tags
4. Embedded structured product JSON (`__NEXT_DATA__`, inline JSON product state)
5. Visible product DOM specification tables (`<table>`, `<dl>`)
6. Browser-rendered HTML reuses stages 1-5 with `extractor_used="playwright_browser"`
7. Optional LLM-assisted interpretation ONLY when explicitly enabled and core specs missing

LLM never acts as the primary source of facts and never invents prices, SKUs, or stock.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from decimal import Decimal, InvalidOperation
from typing import Any

from bs4 import BeautifulSoup

from app.modules.discovery.identity import sanitize_text, validate_and_normalize_gtin

_PROMPT_INJECTION_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"ignore\s+(?:all\s+)?(?:previous|prior|above)\s+instructions?", re.IGNORECASE),
    re.compile(r"disregard\s+(?:all\s+)?(?:previous|prior)\s+instructions?", re.IGNORECASE),
    re.compile(r"<\|(?:im_start|im_end|system|assistant|user)\|>", re.IGNORECASE),
    re.compile(r"(?:^|\n)\s*(?:system|assistant|developer)\s*:\s*", re.IGNORECASE),
    re.compile(r"override\s+price\s+to", re.IGNORECASE),
)

_WAF_MARKERS: tuple[str, ...] = (
    "cf-browser-verification",
    "challenges.cloudflare.com",
    "attention required! | cloudflare",
    "verify you are human",
    "g-recaptcha",
    "hcaptcha",
    "ak_bmsc",
    "px-captcha",
    "access denied | you don't have permission",
)

_SPEC_KEY_MAP: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("cpu", ("processor", "cpu", "chipset", "chip")),
    ("gpu", ("graphics", "gpu", "video card", "display adapter")),
    ("vram_gb", ("vram", "video memory", "graphics memory")),
    ("ram_gb", ("ram", "memory", "system memory", "installed memory")),
    ("ram_type", ("memory type", "ram type")),
    ("storage_gb", ("storage", "ssd", "hard drive", "nvme")),
    ("display_inches", ("screen size", "display size", "display diagonal", "display")),
    ("resolution", ("resolution", "display resolution", "native resolution")),
    ("refresh_hz", ("refresh rate", "screen refresh")),
    ("panel_type", ("panel type", "display type", "panel")),
    ("battery_wh", ("battery", "battery capacity")),
    ("weight_kg", ("weight", "product weight", "item weight")),
    ("os", ("operating system", "os", "pre-installed os")),
    ("model_number", ("model number", "model name", "part number", "mpn", "manufacturer part")),
)

_FAMILY_PRICE_RE = re.compile(r"\b(?:starting\s+(?:at|from)|from\s*₹|as\s+low\s+as)\b", re.IGNORECASE)
_NUM_PRICE_RE = re.compile(r"[^\d.]")


@dataclass(frozen=True)
class ExtractedOffer:
    selling_price: Decimal | None
    currency: str | None
    availability: str
    seller_url: str
    is_family_level_price: bool = False
    raw_price_text: str | None = None


@dataclass(frozen=True)
class ExtractedProduct:
    source_url: str
    extractor_used: str
    evidence_type: str
    title: str | None
    brand: str | None
    model_number: str | None
    sku: str | None
    gtin: str | None
    description: str | None
    specifications: dict[str, str] = field(default_factory=dict)
    raw_offers: list[ExtractedOffer] = field(default_factory=list)
    confidence: Decimal = Decimal("0.500")
    injection_detected: bool = False
    waf_blocked: bool = False
    stages_used: tuple[str, ...] = ()


def sanitize_untrusted_web_text(value: str | None, *, max_len: int = 500) -> tuple[str, bool]:
    """Strip scripts/HTML/controls and neutralize prompt-injection patterns."""
    if not value:
        return "", False
    injection_found = False
    cleaned = value
    for pattern in _PROMPT_INJECTION_PATTERNS:
        if pattern.search(cleaned):
            injection_found = True
            cleaned = pattern.sub("[REDACTED_INSTRUCTION]", cleaned)
    cleaned = sanitize_text(cleaned, max_len=max_len)
    return cleaned, injection_found


def detect_waf_or_captcha(html: str, status_code: int = 200) -> bool:
    """Detect bot-challenge / CAPTCHA / WAF block pages so worker aborts immediately."""
    lowered = html[:30_000].lower()
    if status_code in {403, 429, 503} and any(
        tok in lowered for tok in ("cloudflare", "captcha", "access denied", "blocked", "akamai", "perimeterx")
    ):
        return True
    return any(marker in lowered for marker in _WAF_MARKERS)


def _parse_decimal_price(raw: Any) -> Decimal | None:
    if raw is None or isinstance(raw, bool):
        return None
    text = str(raw).replace(",", "").strip()
    cleaned = _NUM_PRICE_RE.sub("", text)
    if not cleaned:
        return None
    try:
        val = Decimal(cleaned)
    except InvalidOperation:
        return None
    if not val.is_finite() or val <= 0 or val > Decimal("99999999.99"):
        return None
    return val.quantize(Decimal("0.01"))


def _map_availability(raw: str | None) -> str:
    if not raw:
        return "unknown"
    lowered = raw.lower()
    if "instock" in lowered or "in stock" in lowered or "in_stock" in lowered:
        return "in_stock"
    if "limitedavailability" in lowered or "limited" in lowered:
        return "limited_stock"
    if "outofstock" in lowered or "out of stock" in lowered or "soldout" in lowered:
        return "out_of_stock"
    if "preorder" in lowered or "pre-order" in lowered:
        return "pre_order"
    if "discontinued" in lowered:
        return "discontinued"
    return "unknown"


def _map_spec_key(raw_key: str) -> str | None:
    norm = sanitize_text(raw_key, max_len=100).lower().strip(": ")
    for canonical, aliases in _SPEC_KEY_MAP:
        if any(alias == norm or alias in norm for alias in aliases):
            return canonical
    return None


def _flatten_json_ld_nodes(obj: Any) -> list[dict[str, Any]]:
    nodes: list[dict[str, Any]] = []
    if isinstance(obj, dict):
        nodes.append(obj)
        if isinstance(obj.get("@graph"), list):
            for child in obj["@graph"]:
                nodes.extend(_flatten_json_ld_nodes(child))
        if isinstance(obj.get("hasVariant"), list):
            for child in obj["hasVariant"]:
                nodes.extend(_flatten_json_ld_nodes(child))
    elif isinstance(obj, list):
        for item in obj:
            nodes.extend(_flatten_json_ld_nodes(item))
    return nodes


def _extract_json_ld(soup: BeautifulSoup, source_url: str) -> tuple[dict[str, Any], list[ExtractedOffer], bool]:
    data: dict[str, Any] = {"specs": {}}
    offers: list[ExtractedOffer] = []
    injected = False

    for script in soup.find_all("script", attrs={"type": re.compile(r"application/ld\+json", re.I)}):
        raw = script.string or script.get_text() or ""
        if not raw.strip():
            continue
        try:
            parsed = json.loads(raw)
        except Exception:
            continue
        for node in _flatten_json_ld_nodes(parsed):
            raw_type = node.get("@type")
            types = {t.lower() for t in raw_type} if isinstance(raw_type, list) else {str(raw_type or "").lower()}
            if not (types & {"product", "productmodel", "individualproduct"}):
                continue

            if not data.get("title") and node.get("name"):
                t, inj = sanitize_untrusted_web_text(str(node["name"]), max_len=400)
                injected = injected or inj
                data["title"] = t
            if not data.get("description") and node.get("description"):
                d, inj = sanitize_untrusted_web_text(str(node["description"]), max_len=1000)
                injected = injected or inj
                data["description"] = d
            if not data.get("brand") and node.get("brand"):
                b_raw = node["brand"].get("name") if isinstance(node["brand"], dict) else node["brand"]
                b, inj = sanitize_untrusted_web_text(str(b_raw), max_len=120)
                injected = injected or inj
                data["brand"] = b
            if not data.get("sku") and node.get("sku"):
                data["sku"] = sanitize_text(str(node["sku"]), max_len=120)
            if not data.get("model_number") and node.get("mpn"):
                data["model_number"] = sanitize_text(str(node["mpn"]), max_len=120)
            elif not data.get("model_number") and node.get("model"):
                m_val = node["model"].get("name") if isinstance(node["model"], dict) else node["model"]
                data["model_number"] = sanitize_text(str(m_val), max_len=120)
            for gk in ("gtin13", "gtin14", "gtin12", "gtin8", "gtin"):
                if not data.get("gtin") and node.get(gk):
                    norm_g = validate_and_normalize_gtin(str(node[gk]))
                    if norm_g:
                        data["gtin"] = norm_g

            add_props = node.get("additionalProperty")
            if isinstance(add_props, list):
                for prop in add_props:
                    if not isinstance(prop, dict):
                        continue
                    pk = _map_spec_key(str(prop.get("name") or ""))
                    if pk and prop.get("value") is not None:
                        pv, inj = sanitize_untrusted_web_text(str(prop["value"]), max_len=240)
                        injected = injected or inj
                        if pv:
                            data["specs"].setdefault(pk, pv)

            raw_offer = node.get("offers")
            offer_list = (
                raw_offer
                if isinstance(raw_offer, list)
                else ([raw_offer] if isinstance(raw_offer, dict) else [])
            )
            for off in offer_list:
                if not isinstance(off, dict):
                    continue
                off_type = str(off.get("@type") or "").lower()
                # AggregateOffer represents a family price range — NEVER an exact variant price
                is_family = off_type == "aggregateoffer"
                price_val = None if is_family else _parse_decimal_price(off.get("price"))
                curr = str(off.get("priceCurrency") or "").upper() or None
                avail = _map_availability(str(off.get("availability") or ""))
                off_url = str(off.get("url") or source_url)
                if price_val is not None or is_family:
                    offers.append(
                        ExtractedOffer(
                            selling_price=price_val,
                            currency=curr,
                            availability=avail,
                            seller_url=off_url,
                            is_family_level_price=is_family,
                            raw_price_text=str(off.get("price") or off.get("lowPrice") or ""),
                        )
                    )
    return data, offers, injected


def _extract_microdata(soup: BeautifulSoup, source_url: str) -> tuple[dict[str, Any], list[ExtractedOffer], bool]:
    data: dict[str, Any] = {"specs": {}}
    offers: list[ExtractedOffer] = []
    injected = False

    product_el = soup.find(True, attrs={"itemtype": re.compile(r"schema\.org/Product", re.I)})
    if product_el is None:
        return data, offers, injected

    def _prop(el: Any, name: str) -> str | None:
        found = el.find(attrs={"itemprop": name})
        if found is None:
            return None
        return str(found.get("content") or found.get_text(" ", strip=True) or "").strip() or None

    if name := _prop(product_el, "name"):
        t, inj = sanitize_untrusted_web_text(name, max_len=400)
        injected = injected or inj
        data["title"] = t
    if brand := _prop(product_el, "brand"):
        b, inj = sanitize_untrusted_web_text(brand, max_len=120)
        injected = injected or inj
        data["brand"] = b
    if sku := _prop(product_el, "sku"):
        data["sku"] = sanitize_text(sku, max_len=120)
    if mpn := _prop(product_el, "mpn"):
        data["model_number"] = sanitize_text(mpn, max_len=120)
    if gtin := _prop(product_el, "gtin13") or _prop(product_el, "gtin"):
        data["gtin"] = validate_and_normalize_gtin(gtin)

    price_str = _prop(product_el, "price")
    curr_str = _prop(product_el, "priceCurrency")
    if price_str:
        price_val = _parse_decimal_price(price_str)
        if price_val is not None:
            offers.append(
                ExtractedOffer(
                    selling_price=price_val,
                    currency=(curr_str or "INR").upper(),
                    availability=_map_availability(_prop(product_el, "availability")),
                    seller_url=source_url,
                    raw_price_text=price_str,
                )
            )
    return data, offers, injected


def _extract_opengraph(soup: BeautifulSoup, source_url: str) -> tuple[dict[str, Any], list[ExtractedOffer], bool]:
    data: dict[str, Any] = {"specs": {}}
    offers: list[ExtractedOffer] = []
    injected = False

    def _meta(prop_name: str) -> str | None:
        tag = soup.find("meta", attrs={"property": prop_name}) or soup.find("meta", attrs={"name": prop_name})
        if tag is None:
            return None
        val = str(tag.get("content") or "").strip()
        return val or None

    if og_title := _meta("og:title"):
        t, inj = sanitize_untrusted_web_text(og_title, max_len=400)
        injected = injected or inj
        data["title"] = t
    if og_desc := _meta("og:description") or _meta("description"):
        d, inj = sanitize_untrusted_web_text(og_desc, max_len=1000)
        injected = injected or inj
        data["description"] = d
    if og_brand := _meta("product:brand"):
        b, inj = sanitize_untrusted_web_text(og_brand, max_len=120)
        injected = injected or inj
        data["brand"] = b
    if p_price := _meta("product:price:amount"):
        pv = _parse_decimal_price(p_price)
        if pv is not None:
            offers.append(
                ExtractedOffer(
                    selling_price=pv,
                    currency=(_meta("product:price:currency") or "INR").upper(),
                    availability="unknown",
                    seller_url=source_url,
                    raw_price_text=p_price,
                )
            )
    return data, offers, injected


def _extract_embedded_json(soup: BeautifulSoup) -> tuple[dict[str, Any], bool]:
    data: dict[str, Any] = {"specs": {}}
    injected = False
    next_script = soup.find("script", attrs={"id": "__NEXT_DATA__"})
    if next_script is None:
        return data, injected
    raw = next_script.string or next_script.get_text() or ""
    if not raw.strip() or len(raw) > 512_000:
        return data, injected
    try:
        blob = json.loads(raw)
    except Exception:
        return data, injected

    def _walk(node: Any, depth: int = 0) -> None:
        nonlocal injected
        if depth > 6:
            return
        if isinstance(node, dict):
            if "product" in node and isinstance(node["product"], dict):
                prod = node["product"]
                if not data.get("title") and prod.get("title"):
                    t, inj = sanitize_untrusted_web_text(str(prod["title"]), max_len=400)
                    injected = injected or inj
                    data["title"] = t
                if not data.get("sku") and prod.get("sku"):
                    data["sku"] = sanitize_text(str(prod["sku"]), max_len=120)
                if not data.get("model_number") and (prod.get("mpn") or prod.get("modelNumber")):
                    raw_mpn = str(prod.get("mpn") or prod.get("modelNumber"))
                    data["model_number"] = sanitize_text(raw_mpn, max_len=120)
                if not data.get("brand") and prod.get("brand"):
                    b, inj = sanitize_untrusted_web_text(str(prod["brand"]), max_len=120)
                    injected = injected or inj
                    data["brand"] = b
                if isinstance(prod.get("specs"), dict):
                    for k, v in prod["specs"].items():
                        ck = _map_spec_key(str(k))
                        if ck and v is not None:
                            sv, inj = sanitize_untrusted_web_text(str(v), max_len=240)
                            injected = injected or inj
                            if sv:
                                data["specs"].setdefault(ck, sv)
            for val in node.values():
                _walk(val, depth + 1)
        elif isinstance(node, list):
            for item in node[:20]:
                _walk(item, depth + 1)

    _walk(blob)
    return data, injected


def _extract_dom_specs(soup: BeautifulSoup) -> tuple[dict[str, str], bool]:
    specs: dict[str, str] = {}
    injected = False
    for row in soup.find_all("tr"):
        cells = row.find_all(["th", "td"])
        if len(cells) >= 2:
            k_raw = cells[0].get_text(" ", strip=True)
            v_raw = cells[1].get_text(" ", strip=True)
            ck = _map_spec_key(k_raw)
            if ck and v_raw:
                sv, inj = sanitize_untrusted_web_text(v_raw, max_len=240)
                injected = injected or inj
                if sv:
                    specs.setdefault(ck, sv)
    for dt in soup.find_all("dt"):
        dd = dt.find_next_sibling("dd")
        if dd is None:
            continue
        ck = _map_spec_key(dt.get_text(" ", strip=True))
        if ck:
            sv, inj = sanitize_untrusted_web_text(dd.get_text(" ", strip=True), max_len=240)
            injected = injected or inj
            if sv:
                specs.setdefault(ck, sv)
    return specs, injected


def extract_product_from_html(
    html: str,
    *,
    source_url: str,
    status_code: int = 200,
    browser_rendered: bool = False,
) -> ExtractedProduct:
    """Run deterministic stages 1-5 (and 6 marker when browser-rendered) over untrusted HTML."""
    if detect_waf_or_captcha(html, status_code=status_code):
        return ExtractedProduct(
            source_url=source_url,
            extractor_used="playwright_browser" if browser_rendered else "dom_static",
            evidence_type="visible_dom",
            title=None,
            brand=None,
            model_number=None,
            sku=None,
            gtin=None,
            description=None,
            confidence=Decimal("0.000"),
            waf_blocked=True,
            stages_used=("waf_detected",),
        )

    soup = BeautifulSoup(html, "html.parser")
    # Strip executable/style/comment content before DOM reading
    for bad in soup.find_all(["style", "noscript", "iframe"]):
        bad.decompose()

    title: str | None = None
    brand: str | None = None
    model_number: str | None = None
    sku: str | None = None
    gtin: str | None = None
    description: str | None = None
    specs: dict[str, str] = {}
    offers: list[ExtractedOffer] = []
    stages: list[str] = []
    injected = False

    def _merge(d: dict[str, Any], stage_name: str, off_list: list[ExtractedOffer] | None = None) -> None:
        nonlocal title, brand, model_number, sku, gtin, description
        used_any = False
        if not title and d.get("title"):
            title = d["title"]
            used_any = True
        if not brand and d.get("brand"):
            brand = d["brand"]
            used_any = True
        if not model_number and d.get("model_number"):
            model_number = d["model_number"]
            used_any = True
        if not sku and d.get("sku"):
            sku = d["sku"]
            used_any = True
        if not gtin and d.get("gtin"):
            gtin = d["gtin"]
            used_any = True
        if not description and d.get("description"):
            description = d["description"]
            used_any = True
        for k, v in (d.get("specs") or {}).items():
            if k not in specs and v:
                specs[k] = v
                used_any = True
        if off_list:
            offers.extend(off_list)
            used_any = True
        if used_any:
            stages.append(stage_name)

    # 1. JSON-LD
    ld_data, ld_offers, inj1 = _extract_json_ld(soup, source_url)
    injected = injected or inj1
    _merge(ld_data, "json_ld", ld_offers)

    # 2. Microdata
    md_data, md_offers, inj2 = _extract_microdata(soup, source_url)
    injected = injected or inj2
    _merge(md_data, "schema_org", md_offers)

    # 3. OpenGraph
    og_data, og_offers, inj3 = _extract_opengraph(soup, source_url)
    injected = injected or inj3
    _merge(og_data, "opengraph", og_offers)

    # 4. Embedded JSON state
    ej_data, inj4 = _extract_embedded_json(soup)
    injected = injected or inj4
    _merge(ej_data, "embedded_json")

    # 5. Visible DOM tables/dl
    dom_specs, inj5 = _extract_dom_specs(soup)
    injected = injected or inj5
    if dom_specs:
        _merge({"specs": dom_specs}, "dom_static")

    # Visible H1 fallback for title
    if not title:
        h1 = soup.find("h1")
        if h1:
            t, inj = sanitize_untrusted_web_text(h1.get_text(" ", strip=True), max_len=400)
            injected = injected or inj
            if t:
                title = t
                stages.append("dom_h1")

    # Drop family-level "starting from" prices as exact SKU prices
    body_text_sample = soup.get_text(" ", strip=True)[:2000]
    filtered_offers: list[ExtractedOffer] = []
    for off in offers:
        if off.is_family_level_price:
            filtered_offers.append(off)
        elif off.raw_price_text and _FAMILY_PRICE_RE.search(body_text_sample[:300]) and not (sku or model_number):
            filtered_offers.append(
                ExtractedOffer(
                    selling_price=None,
                    currency=off.currency,
                    availability=off.availability,
                    seller_url=off.seller_url,
                    is_family_level_price=True,
                    raw_price_text=off.raw_price_text,
                )
            )
        else:
            filtered_offers.append(off)

    # Pull model_number from DOM specs if not in structured tags
    if not model_number and specs.get("model_number"):
        model_number = specs.pop("model_number")

    # Compute honest deterministic extraction confidence
    conf = Decimal("0.200")
    if "json_ld" in stages:
        conf += Decimal("0.400")
    elif "schema_org" in stages:
        conf += Decimal("0.300")
    elif "embedded_json" in stages:
        conf += Decimal("0.250")
    if sku or model_number or gtin:
        conf += Decimal("0.200")
    if len(specs) >= 3:
        conf += Decimal("0.150")
    elif len(specs) >= 1:
        conf += Decimal("0.050")
    conf = min(conf, Decimal("0.950"))

    if browser_rendered:
        extractor_used = "playwright_browser"
        evidence_type = "structured_json_ld" if "json_ld" in stages else "visible_dom"
    elif "json_ld" in stages:
        extractor_used = "json_ld"
        evidence_type = "structured_json_ld"
    elif "schema_org" in stages:
        extractor_used = "schema_org"
        evidence_type = "schema_org"
    elif "opengraph" in stages:
        extractor_used = "opengraph"
        evidence_type = "opengraph"
    else:
        extractor_used = "dom_static"
        evidence_type = "visible_dom"

    return ExtractedProduct(
        source_url=source_url,
        extractor_used=extractor_used,
        evidence_type=evidence_type,
        title=title,
        brand=brand,
        model_number=model_number,
        sku=sku,
        gtin=gtin,
        description=description,
        specifications=specs,
        raw_offers=filtered_offers,
        confidence=conf,
        injection_detected=injected,
        waf_blocked=False,
        stages_used=tuple(stages),
    )

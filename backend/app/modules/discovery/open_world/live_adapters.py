"""Live permitted Open-World Product Intelligence adapters: Official Brand Stores & Trusted Search/Shopping APIs.

All external HTTP calls go through `SafeHttpClient` (DNS pinning, SSRF protection, timeouts,
response-size caps) and respect robots.txt / public API terms. Zero CAPTCHA or WAF bypasses.
"""

from __future__ import annotations

import asyncio
import html
import json
import re
import time
from decimal import Decimal, InvalidOperation
from typing import Any

import httpx

from app.core.config import settings
from app.core.safe_http import DnsResolver, SafeHttpClient, SafeHttpError
from app.modules.discovery.identity import sanitize_text, slugify
from app.modules.discovery.open_world.extractors import ExtractedOffer, sanitize_untrusted_web_text
from app.modules.discovery.open_world.models import DiscoverySource
from app.modules.discovery.open_world.notebookcheck_price import parse_notebookcheck_price
from app.modules.discovery.open_world.query_understanding import DiscoveryIntent
from app.modules.discovery.open_world.search_providers import (
    DiscoveredCandidatePayload,
    SourceDiscoveryBatch,
)
from app.modules.discovery.open_world.source_trust import (
    TAVILY_TRUSTED_INDIA_DOMAINS,
    resolve_trusted_indian_merchant,
)

_KNOWN_LAPTOP_BRANDS: tuple[str, ...] = (
    "ASUS",
    "Lenovo",
    "HP",
    "Dell",
    "Acer",
    "MSI",
    "Apple",
    "Samsung",
    "LG",
    "Microsoft",
    "Gigabyte",
    "Razer",
)

_NON_LAPTOP_KEYWORDS: tuple[str, ...] = (
    "power supply",
    "smps",
    "motherboard",
    "graphic card",
    "graphics card",
    "desktop",
    "monitor",
    "keyboard",
    "mouse",
    "headset",
    "backpack",
    "bag",
    "sleeve",
    "charger",
    "adapter",
    "dock",
    "router",
    "cooler",
    "ram memory",
    "ddr4 memory",
    "ddr5 memory",
    "sodimm",
    "ssd nvme",
    "1000w",
    "850w",
    "750w",
    "650w",
    "platinum iii",
)

_MODEL_CODE_RE = re.compile(
    r"\b([A-Z]{2,5}\d{2,4}[A-Z0-9]*-[A-Z0-9]{3,10}|\d{2}[A-Z]{2}\d{4}[A-Z]{2}|"
    r"90NR[A-Z0-9]+-[A-Z0-9]+|GU\d{3}[A-Z]{0,3}|GA\d{3}[A-Z]{0,3}|"
    r"21[A-Z0-9]{8}|82[A-Z0-9]{8}|83[A-Z0-9]{8}|9S7-[A-Z0-9]+-\d+)\b",
    re.IGNORECASE,
)
_YEAR_RE = re.compile(r"\b(202[0-9])\b")
_RAM_SPEC_RE = re.compile(
    r"\b(8|12|16|24|32|36|48|64|96|128)\s*GB\s*(LPDDR5X?|DDR5|DDR4)?(?=\s|/|,|$|\)|\b)",
    re.I,
)
_SSD_SPEC_RE = re.compile(
    r"\b(\d+(?:\.\d+)?)\s*TB\s*(?:M\.2|NVMe|PCIe|SSD)?\b|"
    r"\b(256|512|1000|1024|2048)\s*GB\s*(?:M\.2|NVMe|PCIe|SSD)\b|"
    r"\b(?:8|12|16|24|32|36|48|64)\s*GB\s*/\s*(256|512|1024|2048)\s*GB\b",
    re.I,
)
_GPU_SPEC_RE = re.compile(
    r"(NVIDIA[®™]?\s*GeForce\s*RTX[®™]?\s*\d{4}(?:\s*Ti|\s*Super)?(?:\s*Laptop\s*GPU)?|"
    r"GeForce\s*RTX\s*\d{4}(?:\s*Ti|\s*Super)?|"
    r"RTX\s*\d{4}(?:\s*Ti|\s*Super)?|"
    r"Radeon\s*RX\s*\d{4}[SMX]?|"
    r"Intel\s*Arc(?:\s*\w+)?|"
    r"Apple\s*M[1-9](?:\s*Pro|\s*Max|\s*Ultra)?)",
    re.I,
)
_CPU_SPEC_RE = re.compile(
    r"(Intel[®™]?\s*Core[®™]?\s*(?:Ultra\s*[579]|i[3579])[-\s]*(?:Processor\s*)?(?:\d{3,5}[A-Z]{0,2}|\d{1,2}(?:th|nd|rd|st)\s*Gen)|"
    r"AMD\s*Ryzen[®™]?\s*(?:AI\s*)?[3579]\s*(?:PRO\s*)?(?:HX\s*)?(?:\d{3,4}[A-Z]{0,2}|Max\+?\s*\d{3})|"
    r"Ryzen\s*(?:AI\s*)?[3579]\s*(?:PRO\s*)?(?:HX\s*)?\d{3,4}[A-Z]{0,2}|"
    r"Snapdragon\s*X\s*(?:Elite|Plus)(?:\s*[A-Z0-9-]+)?|"
    r"Intel[®™]?\s*(?:Celeron|Pentium)\s*[A-Z]?\d{4}[A-Z]?|"
    r"Apple\s*M[1-9](?:\s*(?:Pro|Max|Ultra))?)",
    re.I,
)
_DISPLAY_INCH_RE = re.compile(
    r"\b(13\.3|13\.4|13\.6|14\.0|14|14\.2|14\.5|15\.3|15\.6|16\.0|16|16\.2|17\.3|18)"
    r"\s*(?:inch|in|\")\b|\((\d{2}(?:\.\d+)?)\)",
    re.I,
)
_RES_SPEC_RE = re.compile(r"\b(\d{4}\s*x\s*\d{4}|2\.8K|3K|3\.2K|4K|WQXGA|WUXGA|QHD\+|QHD|FHD\+|FHD)\b", re.I)
_HZ_SPEC_RE = re.compile(r"\b(60|90|120|144|165|240|300|360)\s*Hz\b", re.I)
_PANEL_SPEC_RE = re.compile(r"\b(OLED|AMOLED|Mini[-\s]?LED|IPS|Liquid Retina XDR)\b", re.I)
_WEIGHT_KG_RE = re.compile(r"(?<!\d)(\d\.\d{1,3})\s*kg\b", re.I)
_CHARGER_G_RE = re.compile(r"Power Supply:\s*(\d{3,4})\s*g", re.I)
_BATTERY_WH_RE = re.compile(r"(?<!\d)(\d{2,3}(?:\.\d+)?)\s*Wh\b", re.I)
_TGP_W_RE = re.compile(r"(?<!\d)(\d{2,3})\s*W\s*(?:TDP|TGP)", re.I)
_VRAM_GB_RE = re.compile(r"(?<!\d)(\d{1,2})\s*GB\s*VRAM", re.I)
_NITS_RE = re.compile(r"(?<!\d)(\d{1,2},\d{3}|\d{3,4})[-\s]?nit", re.I)
_OS_SPEC_RE = re.compile(r"\b(Windows\s*11\s*(?:Pro|Home)?|Windows\s*10|macOS|Ubuntu|Linux)\b", re.I)


def _strip_html(text: str) -> str:
    return re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", text))).strip()


def _detect_brand(title: str, fallback: str | None = None) -> str | None:
    low = title.lower()
    for brand in _KNOWN_LAPTOP_BRANDS:
        if re.search(rf"(?<!\w){re.escape(brand.lower())}(?!\w)", low):
            return brand
    return fallback


def _is_laptop_title(title: str) -> bool:
    low = title.lower()
    if any(bad in low for bad in _NON_LAPTOP_KEYWORDS):
        # Allow if explicitly says "laptop" or "gaming laptop" despite "monitor" word in desc
        if not any(good in low for good in ("laptop", "notebook", "macbook", "zephyrus", "thinkpad", "xps 1")):
            return False
        if any(bad_t in low for bad_t in ("desktop", "power supply", "smps", "ram memory", "graphic card")):
            return False
    return any(
        w in low
        for w in (
            "laptop", "notebook", "zephyrus", "strix", "zenbook", "vivobook", "proart", "tuf gaming",
            "thinkpad", "thinkbook", "ideapad", "legion", "loq", "yoga", "pavilion", "envy", "spectre",
            "omen", "victus", "elitebook", "zbook", "probook", "omnibook", "xps", "inspiron", "latitude",
            "alienware", "precision", "predator", "nitro", "swift", "aspire", "katana", "stealth",
            "raider", "titan", "cyborg", "macbook", "galaxy book", "lg gram", "surface laptop", "aorus",
            "blade 1", "blade 14", "blade 16",
        )
    )


def extract_family_identity(title: str, brand: str | None = None) -> tuple[str | None, str | None, int | None]:
    """Derive canonical (family_slug, family_name, generation_year) from a laptop title."""
    clean = _strip_html(title)
    clean = re.sub(r"^(?:Review|Short Review|Preview|First Impressions)[:\-\s]+", "", clean, flags=re.I)
    # Strip Notebookcheck headline prefixes before " - "
    if " - " in clean:
        parts = [p.strip() for p in clean.split(" - ") if p.strip()]
        # Pick the part containing a known brand or laptop series
        best = next((p for p in parts if _detect_brand(p)), parts[-1])
        clean = best
    elif ": " in clean and _detect_brand(clean.split(": ", 1)[1]):
        clean = clean.split(": ", 1)[1]

    year_m = _YEAR_RE.search(clean)
    gen_year = int(year_m.group(1)) if year_m else None

    b = brand or _detect_brand(clean)
    low = clean.lower()

    # Known family normalization patterns (groups 2024/2025/2026 & SKU suffixes cleanly)
    family_patterns: tuple[tuple[str, str], ...] = (
        (r"(?:asus\s+)?rog\s+zephyrus\s+g14", "ASUS ROG Zephyrus G14"),
        (r"(?:asus\s+)?rog\s+zephyrus\s+g16", "ASUS ROG Zephyrus G16"),
        (r"(?:asus\s+)?rog\s+strix\s+g16", "ASUS ROG Strix G16"),
        (r"(?:asus\s+)?rog\s+strix\s+scar\s+16", "ASUS ROG Strix SCAR 16"),
        (r"(?:asus\s+)?rog\s+strix\s+scar\s+18", "ASUS ROG Strix SCAR 18"),
        (r"(?:asus\s+)?tuf\s+gaming\s+a15", "ASUS TUF Gaming A15"),
        (r"(?:asus\s+)?tuf\s+gaming\s+f15", "ASUS TUF Gaming F15"),
        (r"(?:asus\s+)?zenbook\s+s\s*14", "ASUS Zenbook S 14"),
        (r"(?:asus\s+)?zenbook\s+14\s+oled", "ASUS Zenbook 14 OLED"),
        (r"(?:asus\s+)?zenbook\s+14", "ASUS Zenbook 14"),
        (r"(?:asus\s+)?vivobook\s+s\s*15", "ASUS Vivobook S 15"),
        (r"(?:asus\s+)?vivobook\s+15", "ASUS Vivobook 15"),
        (r"(?:asus\s+)?proart\s+p16", "ASUS ProArt P16"),
        (r"(?:lenovo\s+)?legion\s+pro\s+7i", "Lenovo Legion Pro 7i"),
        (r"(?:lenovo\s+)?legion\s+pro\s+5i", "Lenovo Legion Pro 5i"),
        (r"(?:lenovo\s+)?legion\s+slim\s+5", "Lenovo Legion Slim 5"),
        (r"(?:lenovo\s+)?legion\s+5", "Lenovo Legion 5"),
        (r"(?:lenovo\s+)?loq\s+15", "Lenovo LOQ 15"),
        (r"(?:lenovo\s+)?thinkpad\s+x1\s+carbon", "Lenovo ThinkPad X1 Carbon"),
        (r"(?:lenovo\s+)?thinkpad\s+p14s", "Lenovo ThinkPad P14s"),
        (r"(?:lenovo\s+)?thinkpad\s+p16", "Lenovo ThinkPad P16"),
        (r"(?:lenovo\s+)?thinkpad\s+t14", "Lenovo ThinkPad T14"),
        (r"(?:lenovo\s+)?thinkpad\s+e14", "Lenovo ThinkPad E14"),
        (r"(?:lenovo\s+)?thinkbook\s+14x", "Lenovo ThinkBook 14x"),
        (r"(?:lenovo\s+)?ideapad\s+slim\s+5", "Lenovo IdeaPad Slim 5"),
        (r"(?:lenovo\s+)?yoga\s+pro\s+9i", "Lenovo Yoga Pro 9i"),
        (r"(?:lenovo\s+)?yoga\s+pro\s+7", "Lenovo Yoga Pro 7"),
        (r"(?:lenovo\s+)?yoga\s+slim\s+7", "Lenovo Yoga Slim 7"),
        (r"(?:hp\s+)?omen\s+transcend\s+14", "HP Omen Transcend 14"),
        (r"(?:hp\s+)?omen\s+16", "HP Omen 16"),
        (r"(?:hp\s+)?victus\s+15", "HP Victus 15"),
        (r"(?:hp\s+)?victus\s+16", "HP Victus 16"),
        (r"(?:hp\s+)?omnibook\s+x\s+14", "HP OmniBook X 14"),
        (r"(?:hp\s+)?spectre\s+x360", "HP Spectre x360"),
        (r"(?:hp\s+)?envy\s+x360", "HP Envy x360"),
        (r"(?:hp\s+)?envy\s+16", "HP Envy 16"),
        (r"(?:hp\s+)?envy\s+14", "HP Envy 14"),
        (r"(?:hp\s+)?elitebook\s+840", "HP EliteBook 840"),
        (r"(?:hp\s+)?elitebook\s+860", "HP EliteBook 860"),
        (r"(?:hp\s+)?zbook\s+fury", "HP ZBook Fury"),
        (r"(?:hp\s+)?zbook\s+studio", "HP ZBook Studio"),
        (r"(?:hp\s+)?probook\s+450", "HP ProBook 450"),
        (r"(?:hp\s+)?probook\s+440", "HP ProBook 440"),
        (r"(?:hp\s+)?pavilion\s+plus\s+14", "HP Pavilion Plus 14"),
        (r"(?:hp\s+)?pavilion\s+15", "HP Pavilion 15"),
        (r"(?:dell\s+)?xps\s+13", "Dell XPS 13"),
        (r"(?:dell\s+)?xps\s+14", "Dell XPS 14"),
        (r"(?:dell\s+)?xps\s+16", "Dell XPS 16"),
        (r"(?:dell\s+)?inspiron\s+14", "Dell Inspiron 14"),
        (r"(?:dell\s+)?inspiron\s+15", "Dell Inspiron 15"),
        (r"(?:dell\s+)?inspiron\s+16", "Dell Inspiron 16"),
        (r"(?:dell\s+)?latitude\s+5440", "Dell Latitude 5440"),
        (r"(?:dell\s+)?latitude\s+5450", "Dell Latitude 5450"),
        (r"(?:dell\s+)?latitude\s+7450", "Dell Latitude 7450"),
        (r"(?:dell\s+)?alienware\s+m16", "Dell Alienware m16"),
        (r"(?:dell\s+)?alienware\s+x16", "Dell Alienware x16"),
        (r"(?:dell\s+)?precision\s+5690", "Dell Precision 5690"),
        (r"(?:dell\s+)?g16", "Dell G16"),
        (r"(?:dell\s+)?g15", "Dell G15"),
        (r"(?:acer\s+)?predator\s+helios\s+neo\s+16", "Acer Predator Helios Neo 16"),
        (r"(?:acer\s+)?predator\s+helios\s+16", "Acer Predator Helios 16"),
        (r"(?:acer\s+)?nitro\s+v\s*15", "Acer Nitro V 15"),
        (r"(?:acer\s+)?nitro\s+16", "Acer Nitro 16"),
        (r"(?:acer\s+)?swift\s+go\s+14", "Acer Swift Go 14"),
        (r"(?:acer\s+)?swift\s+x\s+14", "Acer Swift X 14"),
        (r"(?:acer\s+)?aspire\s+5", "Acer Aspire 5"),
        (r"(?:acer\s+)?travelmate\s+p4", "Acer TravelMate P4"),
        (r"(?:acer\s+)?travelmate\s+p6", "Acer TravelMate P6"),
        (r"(?:msi\s+)?stealth\s+16", "MSI Stealth 16"),
        (r"(?:msi\s+)?stealth\s+14", "MSI Stealth 14"),
        (r"(?:msi\s+)?katana\s+15", "MSI Katana 15"),
        (r"(?:msi\s+)?cyborg\s+15", "MSI Cyborg 15"),
        (r"(?:msi\s+)?pulse\s+16", "MSI Pulse 16"),
        (r"(?:msi\s+)?raider\s+ge78", "MSI Raider GE78"),
        (r"(?:msi\s+)?raider\s+18", "MSI Raider 18"),
        (r"(?:msi\s+)?titan\s+18", "MSI Titan 18"),
        (r"(?:msi\s+)?prestige\s+16", "MSI Prestige 16"),
        (r"(?:msi\s+)?prestige\s+14", "MSI Prestige 14"),
        (r"(?:msi\s+)?modern\s+14", "MSI Modern 14"),
        (r"(?:msi\s+)?thin\s+15", "MSI Thin 15"),
        (r"(?:apple\s+)?macbook\s+pro\s+14", "Apple MacBook Pro 14"),
        (r"(?:apple\s+)?macbook\s+pro\s+16", "Apple MacBook Pro 16"),
        (r"(?:apple\s+)?macbook\s+air\s+13", "Apple MacBook Air 13"),
        (r"(?:apple\s+)?macbook\s+air\s+15", "Apple MacBook Air 15"),
        (r"(?:samsung\s+)?galaxy\s+book5\s+pro", "Samsung Galaxy Book5 Pro"),
        (r"(?:samsung\s+)?galaxy\s+book4\s+pro", "Samsung Galaxy Book4 Pro"),
        (r"(?:samsung\s+)?galaxy\s+book4\s+ultra", "Samsung Galaxy Book4 Ultra"),
        (r"(?:samsung\s+)?galaxy\s+book4\s+360", "Samsung Galaxy Book4 360"),
        (r"(?:samsung\s+)?galaxy\s+book4", "Samsung Galaxy Book4"),
        (r"(?:lg\s+)?gram\s+pro\s+16", "LG Gram Pro 16"),
        (r"(?:lg\s+)?gram\s+14", "LG Gram 14"),
        (r"(?:lg\s+)?gram\s+15", "LG Gram 15"),
        (r"(?:lg\s+)?gram\s+16", "LG Gram 16"),
        (r"(?:lg\s+)?gram\s+17", "LG Gram 17"),
        (r"(?:microsoft\s+)?surface\s+laptop\s+studio\s+2", "Microsoft Surface Laptop Studio 2"),
        (r"(?:microsoft\s+)?surface\s+laptop\s+7", "Microsoft Surface Laptop 7"),
        (r"(?:microsoft\s+)?surface\s+laptop\s+6", "Microsoft Surface Laptop 6"),
        (r"(?:microsoft\s+)?surface\s+pro\s+11", "Microsoft Surface Pro 11"),
        (r"(?:razer\s+)?blade\s+14", "Razer Blade 14"),
        (r"(?:razer\s+)?blade\s+16", "Razer Blade 16"),
    )
    for pat, canonical_name in family_patterns:
        if re.search(pat, low):
            return slugify(canonical_name, max_len=140), canonical_name, gen_year

    # Generic fallback: brand + first 3-4 cleaned words before model code/year
    cleaned_base = re.sub(r"\(\s*202[0-9]\s*\)|\b202[0-9]\b|review|laptop", "", clean, flags=re.I)
    cleaned_base = _MODEL_CODE_RE.sub("", cleaned_base)
    cleaned_base = re.sub(r"\s+", " ", cleaned_base).strip(" -:/,")
    words = cleaned_base.split()[:4]
    if not words:
        return None, None, gen_year
    fam_name = " ".join(words)
    if b and b.lower() not in fam_name.lower():
        fam_name = f"{b} {fam_name}"
    return slugify(fam_name, max_len=140), fam_name[:200], gen_year


def _extract_specs_from_text(text: str) -> dict[str, str]:
    specs: dict[str, str] = {}
    clean = _strip_html(text)
    if m := _CPU_SPEC_RE.search(clean):
        specs["cpu"] = re.sub(r"\s+", " ", m.group(1)).replace("®", "").replace("™", "").strip()
    if m := _GPU_SPEC_RE.search(clean):
        specs["gpu"] = re.sub(r"\s+", " ", m.group(1)).replace("®", "").replace("™", "").strip()
    if m := _RAM_SPEC_RE.search(clean):
        specs["ram_gb"] = f"{m.group(1)} GB"
        if m.group(2):
            specs["ram_type"] = m.group(2).upper()
    if m := _SSD_SPEC_RE.search(clean):
        if m.group(1):
            specs["storage_gb"] = f"{m.group(1)} TB"
        elif m.group(2):
            specs["storage_gb"] = f"{m.group(2)} GB"
        elif m.group(3):
            specs["storage_gb"] = f"{m.group(3)} GB"
    if m := _DISPLAY_INCH_RE.search(clean):
        inch = m.group(1) or m.group(2)
        if inch:
            specs["display_inches"] = f"{inch} in"
    if m := _RES_SPEC_RE.search(clean):
        specs["resolution"] = re.sub(r"\s+", " ", m.group(1)).upper()
    if m := _HZ_SPEC_RE.search(clean):
        specs["refresh_hz"] = f"{m.group(1)} Hz"
    if m := _PANEL_SPEC_RE.search(clean):
        specs["panel_type"] = m.group(1).upper()
    if m := _WEIGHT_KG_RE.search(clean):
        specs["weight_kg"] = f"{m.group(1)} kg"
    if m := _CHARGER_G_RE.search(clean):
        specs["charger_weight_g"] = f"{m.group(1)} g"
    if m := _BATTERY_WH_RE.search(clean):
        specs["battery_wh"] = f"{m.group(1)} Wh"
    if m := _TGP_W_RE.search(clean):
        specs["gpu_tgp_w"] = f"{m.group(1)} W"
    if m := _VRAM_GB_RE.search(clean):
        specs["vram_gb"] = f"{m.group(1)} GB"
    if m := _NITS_RE.search(clean):
        nits_clean = m.group(1).replace(",", "")
        if nits_clean.isdigit() and 150 <= int(nits_clean) <= 2000:
            specs["brightness_nits"] = f"{int(nits_clean)} nits"
    if m := _OS_SPEC_RE.search(clean):
        specs["os"] = re.sub(r"\s+", " ", m.group(1)).strip()
    if m := re.search(r"\b(100%\s*(?:sRGB|DCI-P3|Adobe\s*RGB)|99%\s*DCI-P3|72%\s*NTSC)\b", clean, re.I):
        specs["color_gamut"] = re.sub(r"\s+", " ", m.group(1)).strip()
    if m := re.search(r"\b(Thunderbolt\s*[45]|USB4)\b", clean, re.I):
        specs["thunderbolt_usb4"] = re.sub(r"\s+", " ", m.group(1)).strip()
    if m := re.search(r"\b(HDMI\s*2\.[01])\b", clean, re.I):
        specs["hdmi"] = re.sub(r"\s+", " ", m.group(1)).upper().strip()
    if m := re.search(r"\b(Wi[-\s]?Fi\s*(?:7|6E|6))\b", clean, re.I):
        specs["wireless"] = re.sub(r"\s+", " ", m.group(1)).strip()
    if m := re.search(r"\b(Bluetooth\s*5\.[0-4])\b", clean, re.I):
        specs["bluetooth"] = re.sub(r"\s+", " ", m.group(1)).strip()
    if m := re.search(r"\b(12MP\s*Center\s*Stage|1080p\s*FHD(?:\s*IR)?|5MP(?:\s*IR)?|IR\s*webcam)\b", clean, re.I):
        specs["webcam"] = re.sub(r"\s+", " ", m.group(1)).strip()
    if m := re.search(r"\b(\d\s*YEARS?\s*WARRANTY)\b", clean, re.I):
        specs["warranty"] = re.sub(r"\s+", " ", m.group(1)).title().strip()
    return specs


_TERM_FILLER_WORDS: frozenset[str] = frozenset(
    {
        "laptop", "laptops", "notebook", "notebooks", "under", "below", "above", "over",
        "lakh", "lakhs", "lac", "lacs", "budget", "good", "best", "great", "nice",
        "india", "indian", "price", "prices", "inr", "rs", "with", "and", "or", "for",
        "the", "in", "student", "students", "display", "screen", "battery", "life",
        "long", "lightweight", "light", "weight", "portable", "thin", "slim", "buy",
        "show", "me", "find", "give", "need", "want", "gaming", "programming", "coding",
    }
)


def _select_search_terms(intent: DiscoveryIntent, *, max_terms: int = 5) -> list[str]:
    """Pick balanced, brand-neutral multi-brand search terms across ASUS/Lenovo/HP/Dell/Acer."""
    if intent.product_family:
        return [intent.product_family]
    if intent.model_number or intent.sku:
        prefix = f"{intent.brand} " if intent.brand else ""
        return [f"{prefix}{intent.model_number or intent.sku}".strip()]
    if intent.brand:
        specific_tokens = [
            tok.strip(".,!?()[]{}")
            for tok in intent.normalized_query.split()
            if tok.strip(".,!?()[]{}").lower() not in _TERM_FILLER_WORDS
            and not tok.strip(".,!?()[]{}").isdigit()
        ]
        # Keep brand + any specific model/series tokens (e.g. "Lenovo Yoga Pro 7")
        raw_kept = [
            tok.strip(".,!?()[]{}")
            for tok in intent.normalized_query.split()
            if tok.strip(".,!?()[]{}").lower() not in _TERM_FILLER_WORDS
        ]
        non_brand = [t for t in specific_tokens if t.lower() != intent.brand.lower()]
        if non_brand:
            return [" ".join(raw_kept[:5])]
        return [intent.brand]

    uses = set(intent.use_cases)
    feats = set(intent.feature_preferences)
    is_budget_mid = intent.budget_max_inr is not None and intent.budget_max_inr <= Decimal("105000")
    terms: list[str] = []

    if is_budget_mid and ("coding" in uses or "programming" in feats):
        terms.extend(
            ["Lenovo IdeaPad", "HP Pavilion", "Acer Swift Go 14", "Dell Inspiron 14", "ASUS Vivobook"]
        )
        if "creator" in uses or "video_editing" in feats or "gaming" in uses:
            terms.extend(["Lenovo LOQ 15", "HP Victus 15", "Acer Nitro V 15", "ASUS TUF"])
    elif "ml_ai" in uses or "ai_ml" in feats or "cad_3d" in uses or "workstation" in uses:
        terms.extend(
            [
                "Lenovo Legion",
                "HP Omen 16",
                "MSI Stealth 16",
                "Acer Predator Helios",
                "Dell G16",
                "ASUS ROG Strix",
            ]
        )
    elif "gaming" in uses or "gaming_graphics" in feats:
        if is_budget_mid:
            terms.extend(
                [
                    "Lenovo LOQ 15",
                    "HP Victus 15",
                    "Acer Nitro V 15",
                    "MSI Katana 15",
                    "Dell G15",
                    "ASUS TUF",
                ]
            )
        else:
            terms.extend(
                [
                    "Lenovo Legion",
                    "HP Omen 16",
                    "MSI Stealth 16",
                    "Acer Predator Helios",
                    "Dell Alienware",
                    "ASUS Zephyrus G14",
                ]
            )
    elif "lightweight" in feats or "ultrabook" in uses or "good_display" in feats:
        terms.extend(
            [
                "LG Gram 16",
                "Samsung Galaxy Book4 Pro",
                "Apple MacBook Air 13",
                "Microsoft Surface Laptop 7",
                "Dell XPS 14",
                "Lenovo Yoga Slim 7",
                "ASUS Zenbook OLED",
            ]
        )
    elif "coding" in uses or "programming" in feats:
        terms.extend(
            [
                "Lenovo IdeaPad",
                "Apple MacBook Air 13",
                "Dell Inspiron 14",
                "HP Envy 14",
                "Acer Swift Go 14",
                "ASUS Vivobook",
            ]
        )
    else:
        raw = intent.raw_query.strip()
        if raw and len(raw.split()) <= 3:
            terms.append(raw)
        terms.extend(
            [
                "Lenovo IdeaPad",
                "HP Pavilion",
                "Dell Inspiron 14",
                "Acer Swift Go 14",
                "ASUS Vivobook",
                "MSI Prestige 14",
            ]
        )
    return list(dict.fromkeys(terms))[:max_terms]


class NotebookcheckAdapter:
    """Permitted Notebookcheck multi-brand laptop spec, configuration & professional review adapter."""

    source_key = "notebookcheck_catalog"

    def __init__(
        self,
        *,
        transport: httpx.AsyncBaseTransport | None = None,
        resolver: DnsResolver | None = None,
        max_pages: int = 10,
    ) -> None:
        self._transport = transport
        self._resolver = resolver
        self._max_pages = max_pages

    def _client(self) -> SafeHttpClient:
        return SafeHttpClient(
            provider_key=self.source_key,
            allowed_hosts=("www.notebookcheck.net",),
            read_timeout=10.0,
            max_bytes=3_145_728,
            max_retries=1,
            transport=self._transport,
            resolver=self._resolver,
        )

    @staticmethod
    def parse_search_links(html_text: str, *, query_tokens: list[str], limit: int = 6) -> list[str]:
        raw_links = re.findall(
            r'href="(https://www\.notebookcheck\.net/[^"]+\.\d+\.0\.html)"',
            html_text,
            re.IGNORECASE,
        )
        scored: list[tuple[int, str]] = []
        seen: set[str] = set()
        for url in raw_links:
            if url in seen:
                continue
            low = url.lower()
            if any(skip in low for skip in ("-search.", "-benchmarks-and-specs.", "-news.", "rss-feed")):
                continue
            hits = sum(1 for tok in query_tokens if tok in low)
            if query_tokens and hits == 0:
                continue
            seen.add(url)
            score = hits * 10 + (8 if "review" in low else 0)
            if re.search(r"202[4-6]", low):
                score += 5
            scored.append((score, url))
        scored.sort(key=lambda t: (-t[0], t[1]))
        return [u for _s, u in scored[:limit]]

    @staticmethod
    def parse_review_page(page_html: str, *, source_url: str) -> DiscoveredCandidatePayload | None:
        # 1. Extract Product JSON-LD block
        product_ld: dict[str, Any] = {}
        jld_blocks = re.findall(
            r'<script[^>]+type="application/ld\+json"[^>]*>(.*?)</script>',
            page_html,
            re.S | re.IGNORECASE,
        )
        for raw_b in jld_blocks:
            try:
                obj = json.loads(raw_b)
                if isinstance(obj, dict) and obj.get("@type") == "Product":
                    product_ld = obj
                    break
            except Exception:
                continue

        raw_name = str(product_ld.get("name") or "").strip()
        if not raw_name:
            m_h1 = re.search(r"<h1[^>]*>(.*?)</h1>", page_html, re.S | re.I)
            if m_h1:
                raw_name = _strip_html(m_h1.group(1))
        if not raw_name or len(raw_name) < 4:
            return None

        title, _ = sanitize_untrusted_web_text(raw_name, max_len=300)
        if not _is_laptop_title(title):
            return None

        brand_raw = product_ld.get("brand", {})
        brand_name = brand_raw.get("name") if isinstance(brand_raw, dict) else None
        brand = _detect_brand(title, sanitize_text(str(brand_name), max_len=80) if brand_name else None)
        fam_slug, fam_name, gen_year = extract_family_identity(title, brand)

        desc_raw = str(product_ld.get("description") or "")
        if not gen_year and (m_y := _YEAR_RE.search(f"{desc_raw} {source_url}")):
            gen_year = int(m_y.group(1))

        # 2. Extract Notebookcheck deep specs (<div class="specs_element">)
        specs: dict[str, str] = {}
        spec_pairs = re.findall(
            r'<div[^>]*class="specs"[^>]*>(.*?)</div>\s*<div[^>]*class="specs_details"[^>]*>(.*?)</div>',
            page_html,
            re.S | re.I,
        )
        spec_map: dict[str, str] = {}
        for k_html, v_html in spec_pairs:
            k_clean = _strip_html(k_html).lower()
            v_clean = _strip_html(v_html)[:280]
            if k_clean and v_clean:
                spec_map[k_clean] = v_clean

        if "processor" in spec_map:
            p_raw = spec_map["processor"]
            specs["cpu"] = p_raw.split(",")[0][:120].strip()
            if m_c := re.search(r"(\d+c/\d+t)", p_raw, re.I):
                specs["cpu_cores"] = m_c.group(1)
            if m_clk := re.search(r"(\d+(?:\.\d+)?\s*-\s*\d+(?:\.\d+)?\s*GHz|\d+(?:\.\d+)?\s*GHz)", p_raw, re.I):
                specs["cpu_clock_ghz"] = m_clk.group(1)
        if "graphics adapter" in spec_map:
            g_raw = spec_map["graphics adapter"]
            g_first = g_raw.split("-")[0].split(",")[0][:120].strip()
            specs["gpu"] = g_first
            g_low = g_first.lower()
            specs["gpu_type"] = (
                "discrete"
                if any(k in g_low for k in ("rtx", "gtx", "radeon rx", "arc a", "quadro", "ada"))
                else "integrated"
            )
            if m_vram := _VRAM_GB_RE.search(g_raw):
                specs["vram_gb"] = f"{m_vram.group(1)} GB"
            if m_tgp := _TGP_W_RE.search(g_raw):
                specs["gpu_tgp_w"] = f"{m_tgp.group(1)} W"
        if "memory" in spec_map:
            m_raw = spec_map["memory"]
            m_low = m_raw.lower()
            if m_ram := re.search(r"(\d+\s*GB)", m_raw, re.I):
                specs["ram_gb"] = m_ram.group(1).upper()
            if m_rt := re.search(r"(LPDDR5X?|DDR5|DDR4)", m_raw, re.I):
                specs["ram_type"] = m_rt.group(1).upper()
            if m_spd := re.search(
                r"(?:(?:LP)?DDR[45]X?[- ](\d{4})|(\d{4})\s*(?:MHz|MT/s))", m_raw, re.I
            ):
                spd_val = m_spd.group(1) or m_spd.group(2)
                specs["ram_speed_mhz"] = f"{spd_val} MT/s"
            if m_slots := re.search(r"(\d+)\s*(?:x\s*\d+\s*GB|SO-?DIMM|slots?)", m_raw, re.I):
                specs["ram_slots"] = m_slots.group(0)[:40]
            if "soldered" in m_low or "onboard" in m_low:
                specs["upgradeable_ram"] = "No (soldered)"
            elif "so-dimm" in m_low or "sodimm" in m_low or "slots" in m_low:
                specs["upgradeable_ram"] = "Yes (SO-DIMM slots)"
            if m_max := re.search(r"(?:max(?:imum)?|up\s+to)\s*(\d{2,3})\s*GB", m_raw, re.I):
                specs["max_ram_gb"] = f"{m_max.group(1)} GB"
        if "storage" in spec_map:
            st_raw = spec_map["storage"]
            specs["storage_gb"] = st_raw[:120]
            if m_if := (
                re.search(r"(PCIe\s*(?:Gen\s*)?[345](?:\.\d)?)", st_raw, re.I)
                or re.search(r"(NVMe|SATA)", st_raw, re.I)
            ):
                specs["storage_interface"] = m_if.group(1)
            if m_ssl := re.search(r"(\d+\s*(?:x\s*)?M\.2[^,;)]*)", st_raw, re.I):
                specs["storage_slots"] = m_ssl.group(1)[:60]
        if "display" in spec_map:
            d_raw = spec_map["display"]
            if m_in := re.search(r"(\d{2}(?:\.\d{1,2})?)\s*inch", d_raw, re.I):
                specs["display_inches"] = f"{m_in.group(1)} in"
            if m_res := _RES_SPEC_RE.search(d_raw):
                specs["resolution"] = re.sub(r"\s+", " ", m_res.group(1)).upper()
            if m_panel := _PANEL_SPEC_RE.search(d_raw):
                specs["panel_type"] = m_panel.group(1).upper()
            if m_hz := _HZ_SPEC_RE.search(d_raw):
                specs["refresh_hz"] = f"{m_hz.group(1)} Hz"
            if m_gam := re.search(r"(\d{2,3}%\s*(?:DCI-P3|sRGB|AdobeRGB|NTSC))", d_raw, re.I):
                specs["color_gamut"] = m_gam.group(1)
            if "hdr" in d_raw.lower():
                specs["hdr"] = "Yes"
        if "weight" in spec_map:
            if m_w := _WEIGHT_KG_RE.search(spec_map["weight"]):
                specs["weight_kg"] = f"{m_w.group(1)} kg"
            if m_ch := _CHARGER_G_RE.search(spec_map["weight"]):
                specs["charger_weight_g"] = f"{m_ch.group(1)} g"
        if "battery" in spec_map:
            b_raw = spec_map["battery"]
            if m_b := _BATTERY_WH_RE.search(b_raw):
                specs["battery_wh"] = f"{m_b.group(1)} Wh"
            if m_chg := re.search(r"(\d{2,3})\s*W\b", b_raw, re.I):
                specs["charging"] = f"{m_chg.group(1)} W"
        if "operating system" in spec_map:
            specs["os"] = spec_map["operating system"][:80]
        if "connections" in spec_map:
            conn_raw = spec_map["connections"]
            specs["ports"] = conn_raw[:220]
            if m_tb := re.search(r"(Thunderbolt\s*[345]|USB4[^,;]*)", conn_raw, re.I):
                specs["thunderbolt_usb4"] = m_tb.group(1)[:60]
            if m_hd := re.search(r"(HDMI\s*[\d\.a-zA-Z]*)", conn_raw, re.I):
                specs["hdmi"] = m_hd.group(1)[:32]
            if "rj-45" in conn_raw.lower() or "ethernet" in conn_raw.lower() or "lan" in conn_raw.lower():
                specs["ethernet"] = "Yes (RJ-45 / LAN)"
        if "networking" in spec_map:
            net_raw = spec_map["networking"]
            specs["wireless"] = net_raw[:140]
            if m_bt := re.search(r"(Bluetooth\s*[\d\.]+)", net_raw, re.I):
                specs["bluetooth"] = m_bt.group(1)
        if "camera" in spec_map:
            specs["webcam"] = spec_map["camera"][:100]
        if "size" in spec_map:
            specs["dimensions"] = spec_map["size"][:120]
        if "sound" in spec_map or "speakers" in spec_map:
            specs["speakers"] = (spec_map.get("sound") or spec_map.get("speakers") or "")[:120]
        if "keyboard" in spec_map:
            specs["keyboard"] = spec_map["keyboard"][:120]
        if "warranty" in spec_map:
            specs["warranty"] = spec_map["warranty"][:100]
        if "case" in spec_map or "additional features" in spec_map:
            extra_case = spec_map.get("case") or spec_map.get("additional features") or ""
            if any(m in extra_case.lower() for m in ("aluminum", "aluminium", "magnesium", "carbon", "plastic")):
                specs["chassis_material"] = extra_case[:100]

        # Extract measured lab values directly from Notebookcheck HTML when present (never fabricated!)
        plain_page = _strip_html(page_html)
        if "brightness_nits" not in specs and (
            m_br := re.search(
                r"(?:average|brightness)[^.]{0,35}?(?<!\d)(\d{1,2},\d{3}|\d{3,4}(?:\.\d+)?)\s*(?:cd/m|nits)",
                plain_page,
                re.I,
            )
        ):
            val_nits = float(m_br.group(1).replace(",", ""))
            if 150 <= val_nits <= 2000:
                specs["brightness_nits"] = f"{val_nits:.0f} nits"
        if "color_accuracy_delta_e" not in specs and (
            m_de := re.search(r"DeltaE[^0-9]{0,12}(\d\.\d{1,2})", plain_page, re.I)
        ):
            specs["color_accuracy_delta_e"] = f"{m_de.group(1)}"
        if "response_time_ms" not in specs and (
            m_rt_ms := re.search(r"response time[^0-9]{0,25}(\d+(?:\.\d+)?)\s*ms", plain_page, re.I)
        ):
            specs["response_time_ms"] = f"{m_rt_ms.group(1)} ms"
        if "battery_runtime_wifi_h" not in specs and (
            m_wifi := re.search(r"WLAN[^0-9]{0,25}(\d{1,2})\s*h\s*(\d{1,2})\s*min", plain_page, re.I)
        ):
            hrs = int(m_wifi.group(1)) + int(m_wifi.group(2)) / 60.0
            if 1.0 <= hrs <= 30.0:
                specs["battery_runtime_wifi_h"] = f"{hrs:.1f} h"
        if "cooling_fan_noise_db" not in specs and (
            m_db := re.search(r"(?:load maximum|under load)[^0-9]{0,30}(\d{2}(?:\.\d)?)\s*dB", plain_page, re.I)
        ):
            db_v = float(m_db.group(1))
            if 25.0 <= db_v <= 68.0:
                specs["cooling_fan_noise_db"] = f"{db_v:.1f} dB(A)"

        # Backfill missing keys from description text (e.g. brightness nits, storage)
        desc_specs = _extract_specs_from_text(desc_raw)
        for k, v in desc_specs.items():
            specs.setdefault(k, v)

        m_code = _MODEL_CODE_RE.search(title)
        model_number = m_code.group(1).upper() if m_code else None

        # 3. Extract image URL from og:image or JSON-LD
        image_url: str | None = None
        if isinstance(product_ld.get("image"), str):
            image_url = product_ld["image"]
        else:
            m_og = re.search(
                r'<meta[^>]+property="og:image"[^>]+content="([^"]+)"', page_html, re.I
            )
            if m_og and m_og.group(1).startswith("https://"):
                image_url = m_og.group(1)

        # 4. Extract Professional Review & Measured Benchmarks
        pro_review: dict[str, Any] | None = None
        benchmarks: list[dict[str, Any]] = []
        rev_obj = product_ld.get("review")
        if isinstance(rev_obj, dict):
            rating_obj = rev_obj.get("reviewRating") or {}
            score_val: str | None = None
            score_scale: str | None = None
            if isinstance(rating_obj, dict) and rating_obj.get("ratingValue") is not None:
                score_val = str(rating_obj["ratingValue"])
                score_scale = str(rating_obj.get("bestRating") or "100")
            author_obj = rev_obj.get("author") or {}
            author_name = author_obj.get("name") if isinstance(author_obj, dict) else None
            # Extract pros/cons from Notebookcheck verdict markup if present
            pros = [
                _strip_html(x)[:160]
                for x in re.findall(r'<div[^>]*class="[^"]*pc_pro[^"]*"[^>]*>(.*?)</div>', page_html, re.S | re.I)
                if _strip_html(x)
            ][:6]
            cons = [
                _strip_html(x)[:160]
                for x in re.findall(r'<div[^>]*class="[^"]*pc_con[^"]*"[^>]*>(.*?)</div>', page_html, re.S | re.I)
                if _strip_html(x)
            ][:6]
            pro_review = {
                "publication": "Notebookcheck",
                "author": sanitize_text(str(author_name), max_len=140) if author_name else None,
                "headline": sanitize_text(str(rev_obj.get("headline") or title), max_len=380),
                "summary": sanitize_text(str(rev_obj.get("reviewBody") or desc_raw), max_len=1200),
                "review_url": str(rev_obj.get("mainEntityOfPage") or source_url),
                "score_value": score_val,
                "score_scale": score_scale,
                "pros": pros,
                "cons": cons,
                "published_at": rev_obj.get("datePublished"),
            }
            if score_val:
                benchmarks.append(
                    {
                        "category": "cpu",
                        "metric_name": "Notebookcheck Overall Review Rating",
                        "value_numeric": score_val,
                        "unit": f"/ {score_scale}",
                        "test_methodology": (
                            "Notebookcheck weighted editorial rating across performance, "
                            "display, battery, thermals, and build."
                        ),
                        "is_independently_measured": True,
                        "source_name": "Notebookcheck",
                        "source_url": pro_review["review_url"],
                        "measured_at": rev_obj.get("datePublished"),
                    }
                )
        if "weight_kg" in specs and (mw := _WEIGHT_KG_RE.search(specs["weight_kg"])):
            benchmarks.append(
                {
                    "category": "portability",
                    "metric_name": "Measured Chassis Weight",
                    "value_numeric": mw.group(1),
                    "unit": "kg",
                    "test_methodology": "Notebookcheck lab scale measurement (without charger).",
                    "is_independently_measured": True,
                    "source_name": "Notebookcheck",
                    "source_url": source_url,
                }
            )
        if "battery_wh" in specs and (mb := _BATTERY_WH_RE.search(specs["battery_wh"])):
            benchmarks.append(
                {
                    "category": "battery",
                    "metric_name": "Battery Capacity",
                    "value_numeric": mb.group(1),
                    "unit": "Wh",
                    "test_methodology": (
                        "Published internal battery pack specification verified on Notebookcheck."
                    ),
                    "is_independently_measured": False,
                    "source_name": "Notebookcheck",
                    "source_url": source_url,
                }
            )
        if "gpu_tgp_w" in specs and (mt := re.search(r"(\d{2,3})", specs["gpu_tgp_w"])):
            benchmarks.append(
                {
                    "category": "gpu",
                    "metric_name": "GPU Power Limit (TGP/TDP)",
                    "value_numeric": mt.group(1),
                    "unit": "W",
                    "test_methodology": "Notebookcheck GPU specification readout.",
                    "is_independently_measured": True,
                    "source_name": "Notebookcheck",
                    "source_url": source_url,
                }
            )
        if "brightness_nits" in specs and (mn := re.search(r"(\d{3,4})", specs["brightness_nits"])):
            benchmarks.append(
                {
                    "category": "display",
                    "metric_name": "Display Peak Brightness",
                    "value_numeric": mn.group(1),
                    "unit": "nits",
                    "test_methodology": "Notebookcheck display characterization.",
                    "is_independently_measured": True,
                    "source_name": "Notebookcheck",
                    "source_url": source_url,
                }
            )
        if "battery_runtime_wifi_h" in specs and (
            mbw := re.search(r"(\d+(?:\.\d+)?)", specs["battery_runtime_wifi_h"])
        ):
            benchmarks.append(
                {
                    "category": "battery",
                    "metric_name": "Wi-Fi Web Surfing Battery Runtime",
                    "value_numeric": mbw.group(1),
                    "unit": "hours",
                    "test_methodology": "Notebookcheck standardized WLAN web surfing test at ~150 nits.",
                    "is_independently_measured": True,
                    "source_name": "Notebookcheck",
                    "source_url": source_url,
                }
            )
        if "cooling_fan_noise_db" in specs and (
            mfn := re.search(r"(\d+(?:\.\d+)?)", specs["cooling_fan_noise_db"])
        ):
            benchmarks.append(
                {
                    "category": "noise",
                    "metric_name": "Fan Noise Under Load",
                    "value_numeric": mfn.group(1),
                    "unit": "dB(A)",
                    "test_methodology": "Notebookcheck acoustic measurement under sustained load.",
                    "is_independently_measured": True,
                    "source_name": "Notebookcheck",
                    "source_url": source_url,
                }
            )

        # Extract international reference price from Notebookcheck specs table (never fabricated!)
        nb_offer: ExtractedOffer | None = None
        parsed_nb_price = parse_notebookcheck_price(
            spec_map.get("price"),
            fallback_text=desc_raw if not spec_map.get("price") else None,
        )
        if parsed_nb_price is not None:
            nb_offer = ExtractedOffer(
                selling_price=parsed_nb_price.amount,
                currency=parsed_nb_price.currency,
                availability="unknown",
                seller_url=source_url,
                is_family_level_price=parsed_nb_price.is_family_level,
                raw_price_text=parsed_nb_price.raw_text,
            )

        # Keep uncertain identity cleanly tagged when no exact MPN exists
        has_core_specs = {"cpu", "gpu", "ram_gb"}.issubset(specs.keys())
        identity_status = "verified" if (model_number or has_core_specs) else "uncertain"

        return DiscoveredCandidatePayload(
            source_key="notebookcheck_catalog",
            source_url=source_url,
            title=title,
            brand=brand,
            category_slug="laptops-workstations",
            model_number=model_number,
            sku=model_number,
            region_code="GLOBAL",
            specifications=specs,
            raw_evidence={
                "description": desc_raw[:800],
                "family_name": fam_name,
                "review_published_at": pro_review.get("published_at") if pro_review else None,
                "price_market_code": parsed_nb_price.market_code if parsed_nb_price else None,
            },
            evidence_type="open_spec_catalog",
            extractor_used="json_ld",
            source_type="open_spec_catalog",
            extraction_confidence=Decimal("0.900"),
            offer=nb_offer,
            seller_name="Notebookcheck International Reference" if nb_offer else None,
            seller_domain="www.notebookcheck.net" if nb_offer else None,
            family_slug=fam_slug,
            family_name=fam_name,
            generation_year=gen_year,
            image_url=image_url,
            identity_status=identity_status,
            professional_review=pro_review,
            benchmarks=benchmarks,
        )

    async def discover(self, source: DiscoverySource, intent: DiscoveryIntent) -> SourceDiscoveryBatch:
        _ = source
        start = time.monotonic()
        client = self._client()
        terms = _select_search_terms(intent, max_terms=5)
        per_term_limit = 5 if (intent.product_family or intent.brand) else 2
        all_urls: list[str] = []
        last_err: str | None = None

        for term in terms:
            try:
                resp = await client.request(
                    "GET",
                    "https://www.notebookcheck.net/Laptop-Search.8223.0.html",
                    params={"model": term, "submit": "Search"},
                    headers={"User-Agent": settings.discovery_bot_user_agent},
                    allowed_content_types=("text/html", "application/xhtml+xml"),
                    allow_404=True,
                )
                if resp.status_code == 200:
                    q_tokens = [t.lower() for t in re.findall(r"[a-zA-Z0-9]+", term) if len(t) >= 2]
                    all_urls.extend(
                        self.parse_search_links(
                            resp.body.decode("utf-8", errors="replace"),
                            query_tokens=q_tokens,
                            limit=per_term_limit,
                        )
                    )
            except SafeHttpError as exc:
                last_err = str(exc)

        unique_urls = list(dict.fromkeys(all_urls))[: self._max_pages]
        if not unique_urls:
            return SourceDiscoveryBatch(
                source_key=self.source_key,
                status="source_unavailable" if last_err else "no_product_exists",
                failure_classification="source_unavailable" if last_err else None,
                reason=last_err or f"No matching Notebookcheck laptop entries for {terms}.",
                latency_ms=int((time.monotonic() - start) * 1000),
            )

        async def _fetch_one(u: str) -> DiscoveredCandidatePayload | None:
            try:
                r = await client.request(
                    "GET",
                    u,
                    headers={"User-Agent": settings.discovery_bot_user_agent},
                    allowed_content_types=("text/html", "application/xhtml+xml"),
                    allow_404=True,
                )
                if r.status_code != 200:
                    return None
                return self.parse_review_page(r.body.decode("utf-8", errors="replace"), source_url=u)
            except Exception:
                return None

        fetched = await asyncio.gather(*(_fetch_one(u) for u in unique_urls))
        cands = [c for c in fetched if c is not None]
        elapsed = int((time.monotonic() - start) * 1000)
        return SourceDiscoveryBatch(
            source_key=self.source_key,
            status="succeeded" if cands else "no_product_exists",
            candidates=cands,
            discovered_urls=unique_urls,
            reason=None if cands else "Notebookcheck pages lacked parseable laptop specs.",
            latency_ms=elapsed,
        )


class AsusIndiaCatalogAdapter:
    """Official ASUS / ROG India SearchResult JSON API for exact Indian laptop SKUs & images."""

    source_key = "asus_india_catalog"

    def __init__(
        self,
        *,
        transport: httpx.AsyncBaseTransport | None = None,
        resolver: DnsResolver | None = None,
        max_items: int = 8,
    ) -> None:
        self._transport = transport
        self._resolver = resolver
        self._max_items = max_items

    def _client(self) -> SafeHttpClient:
        return SafeHttpClient(
            provider_key=self.source_key,
            allowed_hosts=("odinapi.asus.com",),
            read_timeout=8.0,
            max_bytes=2_097_152,
            max_retries=1,
            transport=self._transport,
            resolver=self._resolver,
        )

    @staticmethod
    def parse_asus_item(item: dict[str, Any]) -> DiscoveredCandidatePayload | None:
        raw_title = _strip_html(str(item.get("Name") or ""))
        if not raw_title or not _is_laptop_title(raw_title):
            return None
        sales_model = sanitize_text(str(item.get("SalesModelName") or ""), max_len=120) or None
        part_no = sanitize_text(str(item.get("PartNo") or ""), max_len=120) or None
        product_url = str(item.get("ProductURL") or "").strip()
        if not product_url.startswith("https://"):
            return None

        spec_html = str(item.get("ModelSpec") or "")
        specs = _extract_specs_from_text(spec_html)
        if not sales_model and not part_no and len(specs) < 2:
            return None

        fam_slug, fam_name, gen_year = extract_family_identity(raw_title, "ASUS")
        title_parts = [raw_title]
        if sales_model and sales_model.lower() not in raw_title.lower():
            title_parts.append(sales_model)
        title = " ".join(title_parts)[:300]

        img_url: str | None = None
        img_list = item.get("ImageList")
        if isinstance(img_list, list) and img_list:
            first = img_list[0]
            if isinstance(first, dict) and str(first.get("ImageURL") or "").startswith("https://"):
                img_url = str(first["ImageURL"])
            elif isinstance(first, str) and first.startswith("https://"):
                img_url = first
        elif str(item.get("ProductImage") or "").startswith("https://"):
            img_url = str(item["ProductImage"])

        # Extract genuine ASUS eStore price only when actually present (> 0)
        offer: ExtractedOffer | None = None
        raw_price = str(item.get("Price") or "").replace("₹", "").replace(",", "").strip()
        if raw_price:
            try:
                p_dec = Decimal(raw_price)
                if p_dec > 0:
                    offer = ExtractedOffer(
                        seller_url=product_url,
                        selling_price=p_dec,
                        currency="INR",
                        availability="in_stock",
                        is_family_level_price=(sales_model is None and part_no is None),
                    )
            except InvalidOperation:
                pass

        return DiscoveredCandidatePayload(
            source_key="asus_india_catalog",
            source_url=product_url,
            title=title,
            brand="ASUS",
            category_slug="laptops-workstations",
            model_number=sales_model or part_no,
            sku=part_no or sales_model,
            region_code="IN",
            specifications=specs,
            raw_evidence={"sales_model": sales_model, "part_no": part_no, "family_name": fam_name},
            evidence_type="manufacturer_official",
            extractor_used="json_api",
            source_type="manufacturer_public",
            extraction_confidence=Decimal("0.940"),
            offer=offer,
            seller_name="ASUS India Official Store" if offer else None,
            seller_domain="in.store.asus.com" if offer else None,
            family_slug=fam_slug,
            family_name=fam_name,
            generation_year=gen_year,
            image_url=img_url,
            identity_status="verified" if (sales_model or part_no) else "uncertain",
        )

    async def discover(self, source: DiscoverySource, intent: DiscoveryIntent) -> SourceDiscoveryBatch:
        _ = source
        start = time.monotonic()
        # Only skip when user explicitly requested a competing non-ASUS brand
        if intent.brand and intent.brand.lower() != "asus":
            return SourceDiscoveryBatch(
                source_key=self.source_key,
                status="no_product_exists",
                reason=f"Skipped ASUS India API for brand={intent.brand}.",
                latency_ms=int((time.monotonic() - start) * 1000),
            )
        # Choose budget/intent-appropriate ASUS line; cap to 2 items on generic multi-brand queries
        # so ASUS's public JSON API never drowns out OEMs without a public catalog API.
        is_budget_mid = intent.budget_max_inr is not None and intent.budget_max_inr <= Decimal("105000")
        if intent.product_family:
            search_key = intent.product_family
        elif "gaming" in intent.use_cases:
            search_key = "TUF Gaming" if is_budget_mid else "ROG Strix"
        elif is_budget_mid or "coding" in intent.use_cases:
            search_key = "Vivobook"
        elif "lightweight" in intent.feature_preferences or "good_display" in intent.feature_preferences:
            search_key = "Zenbook OLED"
        else:
            search_key = "Vivobook"
        effective_limit = self._max_items if (intent.brand or intent.product_family) else min(6, self._max_items)
        sys_code = "rog" if any(k in search_key.lower() for k in ("rog", "zephyrus", "strix")) else "asus"
        client = self._client()
        try:
            resp = await client.request(
                "GET",
                "https://odinapi.asus.com/recent-data/apiv2/SearchResult",
                params={
                    "SystemCode": sys_code,
                    "WebsiteCode": "in",
                    "SearchKey": search_key,
                    "SearchType": "products",
                    "Pages": "1",
                    "PageSize": str(effective_limit),
                    "Sort": "Latest",
                },
                headers={"User-Agent": settings.discovery_bot_user_agent},
                allowed_content_types=("application/json",),
                allow_404=True,
            )
            elapsed = int((time.monotonic() - start) * 1000)
            if resp.status_code != 200:
                return SourceDiscoveryBatch(
                    source_key=self.source_key,
                    status="source_unavailable",
                    failure_classification="source_unavailable",
                    reason=f"ASUS India API returned HTTP {resp.status_code}.",
                    latency_ms=elapsed,
                )
            data = json.loads(resp.body.decode("utf-8", errors="replace"))
            items = (data.get("Result") or {}).get("List") or []
            cands: list[DiscoveredCandidatePayload] = []
            for row in items[:effective_limit]:
                if isinstance(row, dict):
                    c = self.parse_asus_item(row)
                    if c is not None:
                        cands.append(c)
            return SourceDiscoveryBatch(
                source_key=self.source_key,
                status="succeeded" if cands else "no_product_exists",
                candidates=cands,
                discovered_urls=[c.source_url for c in cands],
                reason=None if cands else "No matching ASUS India laptop SKUs returned.",
                latency_ms=elapsed,
            )
        except SafeHttpError as exc:
            return SourceDiscoveryBatch(
                source_key=self.source_key,
                status="source_unavailable",
                failure_classification=exc.code,
                reason=str(exc),
                latency_ms=int((time.monotonic() - start) * 1000),
            )
        except Exception as exc:
            return SourceDiscoveryBatch(
                source_key=self.source_key,
                status="extraction_failed",
                failure_classification="extraction_failed",
                reason=type(exc).__name__,
                latency_ms=int((time.monotonic() - start) * 1000),
            )


_INR_PRICE_RE = re.compile(
    r"(?:₹|Rs\.?|INR)\s*(\d{1,2}(?:,\d{2}){0,2},\d{3}|\d{1,3}(?:,\d{3})+|\d{5,7})(?:\.\d{1,2})?",
    re.I,
)
_PRICE_EMI_OR_DISCOUNT_RE = re.compile(
    r"(?:\bemi\b|/\s*mo(?:nth)?\b|/\s*m\b|\bper\s+mo(?:nth)?\b|\bmonthly\b|"
    r"\binstall?ment\b|\bcashback\b|\bdiscount\b|\bexchange\b|\bsave\b|\boff\b|"
    r"\bworth\b|\bup\s*to\b|\bbank\s+offer\b|\bcoupon\b|\btrade[-\s]?in\b|"
    r"\bbonus\b|\bflat\b|\bno\s+cost\b|\bx\s*(?:3|6|9|12|18|24)\b|"
    r"\bfor\s+(?:3|6|9|12|18|24)\s*(?:mo|month))",
    re.I,
)
_REFURBISHED_OR_EMI_RE = re.compile(
    r"(?:\brefurbished\b|\brenewed\b|\bused\b|\bpre[-\s]?owned\b|\bsecond\s+hand\b|"
    r"\bopen\s+box\b|\bdemo\s+unit\b|\bunboxed\b|\bgrade\s+[abc]\b|\bcertified\s+pre\b|"
    r"\bemi\b|\bexchange\b|/\s*mo(?:nth)?\b|\bkeyboard\s+cover\b|\bscreen\s+guard\b|"
    r"\bsleeve\b|\bvinyl\s+skin\b|\blaptop\s+bag\b|\bbackpack\b|"
    r"\breplacement\s+battery\b|\breplacement\s+charger\b|\breplacement\s+adapter\b)",
    re.I,
)
_NON_PRODUCT_URL_RE = re.compile(
    r"(?:/s\?|/resource-center/|/bg/|/blog/|/news/|/deals/|/offers/|"
    r"/compare/|/buying-guide/|/reviews/|/c/[^/]+$)",
    re.I,
)


def is_non_product_url(url: str | None) -> bool:
    """Return True if URL points to a search page, blog, editorial guide, or deals hub."""
    raw = (url or "").strip()
    if not raw:
        return True
    low = raw.lower()
    if "/search?" in low and "ibp=oshop" not in low:
        return True
    return bool(_NON_PRODUCT_URL_RE.search(low))


def _extract_inr_price_from_text(
    text: str,
    *,
    min_price: Decimal = Decimal("15000"),
    max_price: Decimal = Decimal("1000000"),
) -> Decimal | None:
    """Extract a realistic INR selling price, strictly skipping EMI/exchange/discount/cashback tokens."""
    if not text:
        return None
    clean = _strip_html(text)
    for m in _INR_PRICE_RE.finditer(clean):
        prefix = clean[max(0, m.start() - 45) : m.start()]
        suffix = clean[m.end() : m.end() + 45]
        # Allow "or ₹2,39,900" right after "No Cost EMI" by trimming prefix after last "or "
        if " or " in prefix.lower():
            prefix_check = prefix.lower().rsplit(" or ", 1)[-1]
        else:
            prefix_check = prefix
        # Trim suffix before " or " / " | " / ";" / " / " so next price isn't tainted by earlier text
        suffix_check = re.split(r"(?:\bor\b|\||;|\.)", suffix, maxsplit=1)[0]
        if _PRICE_EMI_OR_DISCOUNT_RE.search(prefix_check) or _PRICE_EMI_OR_DISCOUNT_RE.search(suffix_check):
            continue
        raw_num = m.group(1).replace(",", "").strip()
        try:
            val = Decimal(raw_num).quantize(Decimal("0.01"))
        except InvalidOperation:
            continue
        if min_price <= val <= max_price:
            return val
    return None


def _parse_india_shopping_items(
    items: list[dict[str, Any]],
    *,
    source_key: str,
    fallback_brand: str | None = None,
    require_laptop: bool = True,
    min_price_inr: Decimal = Decimal("15000"),
    category_slug: str = "laptops-workstations",
) -> list[DiscoveredCandidatePayload]:
    """Parse Google Shopping India items strictly allowing only Official Brands & Trusted Indian Retailers."""
    cands: list[DiscoveredCandidatePayload] = []
    seen_keys: set[tuple[str, str]] = set()
    for item in items:
        if not isinstance(item, dict):
            continue
        raw_title = _strip_html(str(item.get("title") or ""))
        if not raw_title:
            continue
        if item.get("second_hand_condition"):
            continue
        extensions = item.get("extensions") or []
        ext_text = " ".join(str(x) for x in extensions if x) if isinstance(extensions, list) else ""
        snippet = _strip_html(str(item.get("snippet") or ""))
        tag_text = _strip_html(str(item.get("tag") or ""))
        deliv_text = _strip_html(str(item.get("delivery") or ""))
        if require_laptop and _REFURBISHED_OR_EMI_RE.search(
            f"{raw_title} {ext_text} {snippet} {tag_text} {deliv_text}"
        ):
            continue
        if require_laptop and not _is_laptop_title(raw_title):
            continue
        source_url = str(item.get("link") or item.get("product_link") or "").strip()
        if not source_url.startswith("https://") or is_non_product_url(source_url):
            continue
        merchant = resolve_trusted_indian_merchant(
            seller_name=str(item.get("source") or "").strip() or None,
            url=source_url,
        )
        if merchant is None:
            continue

        dedup_k = (source_url, merchant["seller_domain"])
        if dedup_k in seen_keys:
            continue

        price_dec: Decimal | None = None
        ext_price = item.get("extracted_price")
        if ext_price is not None:
            try:
                cand_p = Decimal(str(ext_price)).quantize(Decimal("0.01"))
                if min_price_inr <= cand_p <= Decimal("1000000"):
                    price_dec = cand_p
            except InvalidOperation:
                price_dec = None
        if price_dec is None:
            price_dec = _extract_inr_price_from_text(
                str(item.get("price") or ""),
                min_price=min_price_inr,
            )
        if price_dec is None:
            continue

        title, _ = sanitize_untrusted_web_text(raw_title, max_len=300)
        brand = _detect_brand(title, fallback_brand)
        fam_slug, fam_name, gen_year = (
            extract_family_identity(title, brand) if require_laptop else (None, None, None)
        )

        combined_text = f"{title} {ext_text} {snippet}"
        specs = _extract_specs_from_text(combined_text)
        if require_laptop:
            from app.modules.discovery.open_world.notebookcheck_price import (
                is_plausible_laptop_price_inr,
            )

            if not is_plausible_laptop_price_inr(price_dec, title=title, specs_text=combined_text):
                continue

        m_code = _MODEL_CODE_RE.search(title)
        model_number = m_code.group(1).upper() if m_code else None
        raw_img = str(item.get("thumbnail") or item.get("imageUrl") or "").strip()
        img_url = raw_img if raw_img.startswith("https://") else None

        is_official = merchant["source_trust_tier"] == "official_brand_store"
        seen_keys.add(dedup_k)
        cands.append(
            DiscoveredCandidatePayload(
                source_key=source_key,
                source_url=source_url,
                title=title,
                brand=brand,
                category_slug=category_slug,
                model_number=model_number,
                sku=model_number,
                region_code="IN",
                specifications=specs,
                raw_evidence={
                    "merchant": merchant["seller_name"],
                    "family_name": fam_name,
                    "source_trust_tier": merchant["source_trust_tier"],
                },
                evidence_type=merchant["evidence_type"],
                extractor_used="json_api",
                source_type="manufacturer_public" if is_official else "official_api",
                extraction_confidence=Decimal("0.900") if is_official else Decimal("0.860"),
                offer=ExtractedOffer(
                    seller_url=source_url,
                    selling_price=price_dec,
                    currency="INR",
                    availability="in_stock",
                    is_family_level_price=False,
                    raw_price_text=str(item.get("price") or f"₹{price_dec}"),
                ),
                seller_name=merchant["seller_name"],
                seller_domain=merchant["seller_domain"],
                family_slug=fam_slug,
                family_name=fam_name,
                generation_year=gen_year,
                image_url=img_url,
                identity_status="verified" if model_number else "uncertain",
            )
        )
    return cands


_NON_PRODUCT_LANDING_RE = re.compile(
    r"(?:^|\b)(?:shop\s+hp\.com|specs\s*\|\s*samsung|back\s+to\s+school|laptop\s+deals|"
    r"best\s+laptops?\b|compare\s+laptops?|all\s+laptops?|buy\s+laptops?\s+online|"
    r"the\s+most\s+intelligent\s+and|store\s+india\s*$)(?:\b|$)",
    re.I,
)


def _is_non_product_landing_page(title: str) -> bool:
    clean = (title or "").strip()
    if not clean or len(clean) < 6:
        return True
    if _NON_PRODUCT_LANDING_RE.search(clean):
        # Allow if it contains an explicit SKU/model code (e.g. 83D2001GIN, UX8406MA)
        if not _MODEL_CODE_RE.search(clean):
            return True
    return False


class ExaOfficialSearchAdapter:
    """Live Exa Search API adapter restricted strictly to Official Brands & Trusted Indian Retailers."""

    source_key = "exa_search_api"

    def __init__(
        self,
        *,
        transport: httpx.AsyncBaseTransport | None = None,
        resolver: DnsResolver | None = None,
        api_key: str | None = None,
        max_results: int = 6,
    ) -> None:
        self._transport = transport
        self._resolver = resolver
        self._api_key = api_key
        self._max_results = max_results

    def _effective_api_key(self) -> str:
        return (self._api_key if self._api_key is not None else settings.exa_api_key).strip()

    @staticmethod
    def parse_exa_results(
        payload: dict[str, Any],
        *,
        fallback_brand: str | None = None,
        require_laptop: bool = True,
        min_price_inr: Decimal = Decimal("15000"),
        category_slug: str = "laptops-workstations",
    ) -> list[DiscoveredCandidatePayload]:
        results = payload.get("results") or []
        cands: list[DiscoveredCandidatePayload] = []
        seen_urls: set[str] = set()
        for row in results:
            if not isinstance(row, dict):
                continue
            source_url = str(row.get("url") or "").strip()
            if not source_url.startswith("https://") or source_url in seen_urls or is_non_product_url(source_url):
                continue
            merchant = resolve_trusted_indian_merchant(url=source_url)
            if merchant is None:
                continue
            raw_title = _strip_html(str(row.get("title") or ""))
            text_body = _strip_html(str(row.get("text") or row.get("snippet") or ""))
            if not raw_title or _is_non_product_landing_page(raw_title):
                continue
            if require_laptop and not _is_laptop_title(f"{raw_title} {text_body}"):
                continue
            title, _ = sanitize_untrusted_web_text(raw_title, max_len=300)
            brand = _detect_brand(title, fallback_brand)
            fam_slug, fam_name, gen_year = (
                extract_family_identity(title, brand) if require_laptop else (None, None, None)
            )
            combined = f"{title} {text_body}"
            specs = _extract_specs_from_text(combined)
            m_code = _MODEL_CODE_RE.search(combined)
            model_number = m_code.group(1).upper() if m_code else None
            if require_laptop and len(specs) < 2 and not (model_number and specs):
                continue
            price_dec = _extract_inr_price_from_text(combined, min_price=min_price_inr)
            if price_dec is not None and require_laptop:
                from app.modules.discovery.open_world.notebookcheck_price import (
                    is_plausible_laptop_price_inr,
                )

                if not is_plausible_laptop_price_inr(price_dec, title=title, specs_text=combined):
                    price_dec = None
            offer = (
                ExtractedOffer(
                    seller_url=source_url,
                    selling_price=price_dec,
                    currency="INR",
                    availability="in_stock",
                    is_family_level_price=False,
                    raw_price_text=f"₹{price_dec}",
                )
                if price_dec is not None
                else None
            )
            is_official = merchant["source_trust_tier"] == "official_brand_store"
            seen_urls.add(source_url)
            cands.append(
                DiscoveredCandidatePayload(
                    source_key="exa_search_api",
                    source_url=source_url,
                    title=title,
                    brand=brand,
                    category_slug=category_slug,
                    model_number=model_number,
                    sku=model_number,
                    region_code="IN",
                    specifications=specs,
                    raw_evidence={
                        "merchant": merchant["seller_name"],
                        "family_name": fam_name,
                        "source_trust_tier": merchant["source_trust_tier"],
                        "text_excerpt": text_body[:600],
                    },
                    evidence_type=merchant["evidence_type"],
                    extractor_used="json_api",
                    source_type="manufacturer_public" if is_official else "official_api",
                    extraction_confidence=Decimal("0.890") if is_official else Decimal("0.830"),
                    offer=offer,
                    seller_name=merchant["seller_name"] if offer else None,
                    seller_domain=merchant["seller_domain"] if offer else None,
                    family_slug=fam_slug,
                    family_name=fam_name,
                    generation_year=gen_year,
                    identity_status="verified" if model_number else "uncertain",
                )
            )
        return cands

    async def discover(self, source: DiscoverySource, intent: DiscoveryIntent) -> SourceDiscoveryBatch:
        _ = source
        api_key = self._effective_api_key()
        if not api_key:
            return SourceDiscoveryBatch(
                source_key=self.source_key,
                status="approval_required",
                failure_classification="approval_required",
                reason=(
                    "Set EXA_API_KEY in .env to enable live official brand & "
                    "Indian retailer search via Exa API."
                ),
            )
        start = time.monotonic()
        client = SafeHttpClient(
            provider_key=self.source_key,
            allowed_hosts=("api.exa.ai",),
            read_timeout=10.0,
            max_bytes=1_572_864,
            max_retries=0,
            secrets_to_scrub=[api_key],
            transport=self._transport,
            resolver=self._resolver,
        )
        search_terms = _select_search_terms(intent, max_terms=2)
        cands: list[DiscoveredCandidatePayload] = []
        seen_urls: set[str] = set()
        last_err: str | None = None
        for term in search_terms:
            try:
                resp = await client.request(
                    "POST",
                    "https://api.exa.ai/search",
                    json_body={
                        "query": f"{term} laptop specifications price India",
                        "numResults": self._max_results,
                        "includeDomains": list(TAVILY_TRUSTED_INDIA_DOMAINS),
                        "excludeDomains": [
                            "notebookcheck.net",
                            "www.notebookcheck.net",
                            "vishalperipherals.com",
                            "www.vishalperipherals.com",
                            "primeabgb.com",
                            "www.primeabgb.com",
                            "mdcomputers.in",
                            "vedantcomputers.com",
                            "www.vedantcomputers.com",
                        ],
                        "contents": {"text": {"maxCharacters": 2000}},
                    },
                    headers={
                        "x-api-key": api_key,
                        "User-Agent": settings.discovery_bot_user_agent,
                    },
                    allowed_content_types=("application/json",),
                    allow_404=True,
                )
                if resp.status_code != 200:
                    last_err = f"Exa API returned HTTP {resp.status_code}."
                    continue
                payload = json.loads(resp.body.decode("utf-8", errors="replace"))
                for c in self.parse_exa_results(payload, fallback_brand=intent.brand):
                    if c.source_url not in seen_urls:
                        seen_urls.add(c.source_url)
                        cands.append(c)
            except SafeHttpError as exc:
                last_err = str(exc)
            except Exception as exc:
                last_err = type(exc).__name__

        elapsed = int((time.monotonic() - start) * 1000)
        return SourceDiscoveryBatch(
            source_key=self.source_key,
            status="succeeded" if cands else ("source_unavailable" if last_err else "no_product_exists"),
            candidates=cands,
            discovered_urls=list(seen_urls),
            failure_classification="source_unavailable" if (last_err and not cands) else None,
            reason=None if cands else (last_err or "No matching trusted Exa results found."),
            latency_ms=elapsed,
        )


class TavilyOfficialSearchAdapter:
    """Live Tavily Search API adapter restricted strictly to Official Brands & Trusted Indian Retailers."""

    source_key = "tavily_search_api"

    def __init__(
        self,
        *,
        transport: httpx.AsyncBaseTransport | None = None,
        resolver: DnsResolver | None = None,
        api_key: str | None = None,
        max_results: int = 8,
    ) -> None:
        self._transport = transport
        self._resolver = resolver
        self._api_key = api_key
        self._max_results = max_results

    def _effective_api_key(self) -> str:
        return (self._api_key if self._api_key is not None else settings.tavily_api_key).strip()

    @staticmethod
    def parse_tavily_results(
        payload: dict[str, Any],
        *,
        fallback_brand: str | None = None,
    ) -> list[DiscoveredCandidatePayload]:
        results = payload.get("results") or []
        cands: list[DiscoveredCandidatePayload] = []
        seen_urls: set[str] = set()
        for row in results:
            if not isinstance(row, dict):
                continue
            source_url = str(row.get("url") or "").strip()
            if not source_url.startswith("https://") or source_url in seen_urls or is_non_product_url(source_url):
                continue
            merchant = resolve_trusted_indian_merchant(url=source_url)
            if merchant is None:
                continue
            raw_title = _strip_html(str(row.get("title") or ""))
            content = _strip_html(str(row.get("content") or ""))
            if (
                not raw_title
                or _is_non_product_landing_page(raw_title)
                or not _is_laptop_title(f"{raw_title} {content}")
            ):
                continue
            title, _ = sanitize_untrusted_web_text(raw_title, max_len=300)
            brand = _detect_brand(title, fallback_brand)
            fam_slug, fam_name, gen_year = extract_family_identity(title, brand)
            combined = f"{title} {content}"
            specs = _extract_specs_from_text(combined)
            m_code = _MODEL_CODE_RE.search(combined)
            model_number = m_code.group(1).upper() if m_code else None
            if len(specs) < 2 and not (model_number and specs):
                continue
            price_dec = _extract_inr_price_from_text(combined)
            if price_dec is not None:
                from app.modules.discovery.open_world.notebookcheck_price import (
                    is_plausible_laptop_price_inr,
                )

                if not is_plausible_laptop_price_inr(price_dec, title=title, specs_text=combined):
                    price_dec = None
            offer = (
                ExtractedOffer(
                    seller_url=source_url,
                    selling_price=price_dec,
                    currency="INR",
                    availability="in_stock",
                    is_family_level_price=False,
                    raw_price_text=f"₹{price_dec}",
                )
                if price_dec is not None
                else None
            )
            is_official = merchant["source_trust_tier"] == "official_brand_store"
            seen_urls.add(source_url)
            cands.append(
                DiscoveredCandidatePayload(
                    source_key="tavily_search_api",
                    source_url=source_url,
                    title=title,
                    brand=brand,
                    category_slug="laptops-workstations",
                    model_number=model_number,
                    sku=model_number,
                    region_code="IN",
                    specifications=specs,
                    raw_evidence={
                        "merchant": merchant["seller_name"],
                        "family_name": fam_name,
                        "source_trust_tier": merchant["source_trust_tier"],
                    },
                    evidence_type=merchant["evidence_type"],
                    extractor_used="json_api",
                    source_type="manufacturer_public" if is_official else "official_api",
                    extraction_confidence=Decimal("0.880") if is_official else Decimal("0.820"),
                    offer=offer,
                    seller_name=merchant["seller_name"] if offer else None,
                    seller_domain=merchant["seller_domain"] if offer else None,
                    family_slug=fam_slug,
                    family_name=fam_name,
                    generation_year=gen_year,
                    identity_status="verified" if model_number else "uncertain",
                )
            )
        return cands

    async def discover(self, source: DiscoverySource, intent: DiscoveryIntent) -> SourceDiscoveryBatch:
        _ = source
        api_key = self._effective_api_key()
        if not api_key:
            return SourceDiscoveryBatch(
                source_key=self.source_key,
                status="approval_required",
                failure_classification="approval_required",
                reason=(
                    "Set TAVILY_API_KEY in .env to enable live official brand & "
                    "Indian retailer search via Tavily API."
                ),
            )
        start = time.monotonic()
        client = SafeHttpClient(
            provider_key=self.source_key,
            allowed_hosts=("api.tavily.com",),
            read_timeout=8.0,
            max_bytes=1_048_576,
            max_retries=0,
            secrets_to_scrub=[api_key],
            transport=self._transport,
            resolver=self._resolver,
        )
        search_terms = _select_search_terms(intent, max_terms=2)
        cands: list[DiscoveredCandidatePayload] = []
        seen_urls: set[str] = set()
        last_err: str | None = None
        for term in search_terms:
            try:
                resp = await client.request(
                    "POST",
                    "https://api.tavily.com/search",
                    json_body={
                        "api_key": api_key,
                        "query": f"{term} laptop specifications price India INR",
                        "search_depth": "basic",
                        "max_results": self._max_results,
                        "include_answer": False,
                        "include_raw_content": False,
                        "include_domains": list(TAVILY_TRUSTED_INDIA_DOMAINS),
                        "exclude_domains": [
                            "notebookcheck.net",
                            "www.notebookcheck.net",
                            "vishalperipherals.com",
                            "www.vishalperipherals.com",
                            "primeabgb.com",
                            "www.primeabgb.com",
                            "mdcomputers.in",
                            "vedantcomputers.com",
                            "www.vedantcomputers.com",
                        ],
                    },
                    headers={"User-Agent": settings.discovery_bot_user_agent},
                    allowed_content_types=("application/json",),
                    allow_404=True,
                )
                if resp.status_code != 200:
                    last_err = f"Tavily API returned HTTP {resp.status_code}."
                    continue
                payload = json.loads(resp.body.decode("utf-8", errors="replace"))
                for c in self.parse_tavily_results(payload, fallback_brand=intent.brand):
                    if c.source_url not in seen_urls:
                        seen_urls.add(c.source_url)
                        cands.append(c)
            except SafeHttpError as exc:
                last_err = str(exc)
            except Exception as exc:
                last_err = type(exc).__name__

        elapsed = int((time.monotonic() - start) * 1000)
        return SourceDiscoveryBatch(
            source_key=self.source_key,
            status="succeeded" if cands else ("source_unavailable" if last_err else "no_product_exists"),
            candidates=cands,
            discovered_urls=list(seen_urls),
            failure_classification="source_unavailable" if (last_err and not cands) else None,
            reason=None if cands else (last_err or "No matching trusted Tavily results found."),
            latency_ms=elapsed,
        )


class SerpApiIndiaShoppingAdapter:
    """Live Google Shopping India adapter via SerpAPI, strictly allowing trusted merchants only."""

    source_key = "serpapi_shopping_in"

    def __init__(
        self,
        *,
        transport: httpx.AsyncBaseTransport | None = None,
        resolver: DnsResolver | None = None,
        api_key: str | None = None,
    ) -> None:
        self._transport = transport
        self._resolver = resolver
        self._api_key = api_key

    def _effective_api_key(self) -> str:
        return (self._api_key if self._api_key is not None else settings.serpapi_api_key).strip()

    @staticmethod
    def parse_shopping_results(
        payload: dict[str, Any],
        *,
        fallback_brand: str | None = None,
    ) -> list[DiscoveredCandidatePayload]:
        items = payload.get("shopping_results") or []
        return _parse_india_shopping_items(
            items,
            source_key="serpapi_shopping_in",
            fallback_brand=fallback_brand,
        )

    async def discover(self, source: DiscoverySource, intent: DiscoveryIntent) -> SourceDiscoveryBatch:
        _ = source
        api_key = self._effective_api_key()
        if not api_key:
            return SourceDiscoveryBatch(
                source_key=self.source_key,
                status="approval_required",
                failure_classification="approval_required",
                reason=(
                    "Set SERPAPI_API_KEY in .env to enable live Google Shopping India "
                    "pricing via SerpAPI."
                ),
            )
        start = time.monotonic()
        client = SafeHttpClient(
            provider_key=self.source_key,
            allowed_hosts=("serpapi.com",),
            read_timeout=8.0,
            max_bytes=1_048_576,
            max_retries=0,
            secrets_to_scrub=[api_key],
            transport=self._transport,
            resolver=self._resolver,
        )
        search_terms = _select_search_terms(intent, max_terms=2)
        cands: list[DiscoveredCandidatePayload] = []
        seen_urls: set[str] = set()
        last_err: str | None = None
        for term in search_terms:
            try:
                resp = await client.request(
                    "GET",
                    "https://serpapi.com/search.json",
                    params={
                        "engine": "google_shopping",
                        "q": f"{term} laptop",
                        "gl": "in",
                        "hl": "en",
                        "google_domain": "google.co.in",
                        "num": "15",
                        "api_key": api_key,
                    },
                    headers={"User-Agent": settings.discovery_bot_user_agent},
                    allowed_content_types=("application/json",),
                    allow_404=True,
                )
                if resp.status_code != 200:
                    last_err = f"SerpAPI returned HTTP {resp.status_code}."
                    continue
                payload = json.loads(resp.body.decode("utf-8", errors="replace"))
                for c in self.parse_shopping_results(payload, fallback_brand=intent.brand):
                    if c.source_url not in seen_urls:
                        seen_urls.add(c.source_url)
                        cands.append(c)
            except SafeHttpError as exc:
                last_err = str(exc)
            except Exception as exc:
                last_err = type(exc).__name__

        elapsed = int((time.monotonic() - start) * 1000)
        return SourceDiscoveryBatch(
            source_key=self.source_key,
            status="succeeded" if cands else ("source_unavailable" if last_err else "no_product_exists"),
            candidates=cands,
            discovered_urls=list(seen_urls),
            failure_classification="source_unavailable" if (last_err and not cands) else None,
            reason=None if cands else (last_err or "No matching trusted SerpAPI Shopping India offers found."),
            latency_ms=elapsed,
        )


class SerperIndiaShoppingAdapter:
    """Live Google Shopping India adapter via Serper.dev, strictly allowing trusted merchants only."""

    source_key = "serper_shopping_in"

    def __init__(
        self,
        *,
        transport: httpx.AsyncBaseTransport | None = None,
        resolver: DnsResolver | None = None,
        api_key: str | None = None,
    ) -> None:
        self._transport = transport
        self._resolver = resolver
        self._api_key = api_key

    def _effective_api_key(self) -> str:
        return (self._api_key if self._api_key is not None else settings.serper_api_key).strip()

    @staticmethod
    def parse_shopping_results(
        payload: dict[str, Any],
        *,
        fallback_brand: str | None = None,
    ) -> list[DiscoveredCandidatePayload]:
        items = payload.get("shopping") or []
        return _parse_india_shopping_items(
            items,
            source_key="serper_shopping_in",
            fallback_brand=fallback_brand,
        )

    async def discover(self, source: DiscoverySource, intent: DiscoveryIntent) -> SourceDiscoveryBatch:
        _ = source
        api_key = self._effective_api_key()
        if not api_key:
            return SourceDiscoveryBatch(
                source_key=self.source_key,
                status="approval_required",
                failure_classification="approval_required",
                reason=(
                    "Set SERPER_API_KEY in .env to enable live Google Shopping India "
                    "pricing via Serper.dev."
                ),
            )
        start = time.monotonic()
        client = SafeHttpClient(
            provider_key=self.source_key,
            allowed_hosts=("google.serper.dev",),
            read_timeout=8.0,
            max_bytes=1_048_576,
            max_retries=0,
            secrets_to_scrub=[api_key],
            transport=self._transport,
            resolver=self._resolver,
        )
        search_terms = _select_search_terms(intent, max_terms=2)
        cands: list[DiscoveredCandidatePayload] = []
        seen_urls: set[str] = set()
        last_err: str | None = None
        for term in search_terms:
            try:
                resp = await client.request(
                    "POST",
                    "https://google.serper.dev/shopping",
                    json_body={"q": f"{term} laptop", "gl": "in", "hl": "en", "num": 15},
                    headers={
                        "X-API-KEY": api_key,
                        "User-Agent": settings.discovery_bot_user_agent,
                    },
                    allowed_content_types=("application/json",),
                    allow_404=True,
                )
                if resp.status_code != 200:
                    last_err = f"Serper.dev returned HTTP {resp.status_code}."
                    continue
                payload = json.loads(resp.body.decode("utf-8", errors="replace"))
                for c in self.parse_shopping_results(payload, fallback_brand=intent.brand):
                    if c.source_url not in seen_urls:
                        seen_urls.add(c.source_url)
                        cands.append(c)
            except SafeHttpError as exc:
                last_err = str(exc)
            except Exception as exc:
                last_err = type(exc).__name__

        elapsed = int((time.monotonic() - start) * 1000)
        return SourceDiscoveryBatch(
            source_key=self.source_key,
            status="succeeded" if cands else ("source_unavailable" if last_err else "no_product_exists"),
            candidates=cands,
            discovered_urls=list(seen_urls),
            failure_classification="source_unavailable" if (last_err and not cands) else None,
            reason=None if cands else (last_err or "No matching trusted Serper.dev Shopping India offers found."),
            latency_ms=elapsed,
        )


class AppleIndiaStoreAdapter:
    """Official Apple India Store adapter (`robots.txt` permits `/in/shop/buy-mac/*`).

    Extracts official MacBook Air & MacBook Pro configurations, specs, and INR prices
    directly from Apple's Schema.org JSON-LD and `productSelectionData` bootstrap JSON.
    """

    source_key = "apple_india"
    _BUY_PAGES: tuple[str, ...] = (
        "https://www.apple.com/in/shop/buy-mac/macbook-air",
        "https://www.apple.com/in/shop/buy-mac/macbook-pro",
    )

    def __init__(
        self,
        *,
        transport: httpx.AsyncBaseTransport | None = None,
        resolver: DnsResolver | None = None,
    ) -> None:
        self._transport = transport
        self._resolver = resolver

    def _client(self) -> SafeHttpClient:
        return SafeHttpClient(
            provider_key=self.source_key,
            allowed_hosts=("www.apple.com",),
            read_timeout=8.0,
            max_bytes=2_097_152,
            max_retries=1,
            transport=self._transport,
            resolver=self._resolver,
        )

    @staticmethod
    def _screen_inches_label(raw_size: str, family_name: str) -> str:
        low = raw_size.lower()
        is_pro = "pro" in family_name.lower()
        if "13" in low:
            return "13.6 in"
        if "15" in low:
            return "15.3 in"
        if "14" in low:
            return "14.2 in"
        if "16" in low:
            return "16.2 in"
        return "14.2 in" if is_pro else "13.6 in"

    @staticmethod
    def _parse_chip_from_part(part_no: str, default_chip: str = "Apple Silicon") -> tuple[str, int | None]:
        year_m = re.search(r"(202[3-9])", part_no)
        gen_year = int(year_m.group(1)) if year_m else None
        up = part_no.upper()
        if "M5PRO" in up and "M5MAX" in up:
            return "Apple M5 Pro / Max", gen_year
        if "M4PRO" in up and "M4MAX" in up:
            return "Apple M4 Pro / Max", gen_year
        chip_m = re.search(r"(?:^|[^A-Z0-9])(M[1-6](?:[\s_-]?(?:PRO|MAX|ULTRA))?)(?:[^A-Z0-9]|$)", up)
        if chip_m:
            raw = re.sub(r"[\s_-]+", " ", chip_m.group(1)).strip()
            raw = re.sub(r"^(M\d)(PRO|MAX|ULTRA)$", r"\1 \2", raw)
            raw = raw.replace("PRO", "Pro").replace("MAX", "Max").replace("ULTRA", "Ultra")
            return f"Apple {raw}", gen_year
        return default_chip, gen_year

    @staticmethod
    def parse_apple_buy_page(
        page_html: str,
        *,
        source_url: str,
    ) -> list[DiscoveredCandidatePayload]:
        """Parse official Apple India Mac buy page HTML into distinct config candidates."""
        product_ld: dict[str, Any] = {}
        for raw_b in re.findall(
            r'<script[^>]+type="application/ld\+json"[^>]*>(.*?)</script>',
            page_html,
            re.S | re.I,
        ):
            try:
                obj = json.loads(raw_b)
                if isinstance(obj, dict) and obj.get("@type") == "Product":
                    product_ld = obj
                    break
            except Exception:
                continue

        base_name = re.sub(r"\s+", " ", str(product_ld.get("name") or "")).replace("\u00a0", " ").strip()
        if not base_name:
            base_name = "MacBook Pro" if "macbook-pro" in source_url.lower() else "MacBook Air"
        if "macbook" not in base_name.lower():
            return []

        image_url: str | None = None
        ld_img = product_ld.get("image")
        if isinstance(ld_img, str) and ld_img.startswith("https://"):
            image_url = ld_img
        elif isinstance(ld_img, list) and ld_img and isinstance(ld_img[0], str) and ld_img[0].startswith("https://"):
            image_url = ld_img[0]

        low_price_inr: Decimal | None = None
        offers_ld = product_ld.get("offers")
        offer_items = offers_ld if isinstance(offers_ld, list) else ([offers_ld] if isinstance(offers_ld, dict) else [])
        for off_obj in offer_items:
            if not isinstance(off_obj, dict):
                continue
            ccy = str(off_obj.get("priceCurrency") or "").upper()
            raw_lp = off_obj.get("lowPrice") if off_obj.get("lowPrice") is not None else off_obj.get("price")
            if ccy == "INR" and raw_lp is not None:
                try:
                    val = Decimal(str(raw_lp)).quantize(Decimal("0.01"))
                    if val > 0:
                        low_price_inr = val
                        break
                except InvalidOperation:
                    continue

        is_pro = "pro" in base_name.lower()
        panel_type = "Mini-LED" if is_pro else "IPS"
        default_res = "3024 X 1964" if is_pro else "2560 X 1664"
        default_hz = "120 Hz" if is_pro else "60 Hz"
        default_nits = "1000 nits" if is_pro else "500 nits"

        psd_products: list[dict[str, Any]] = []
        idx = page_html.find("productSelectionData:")
        if idx != -1:
            brace = page_html.find("{", idx)
            if brace != -1:
                try:
                    psd, _ = json.JSONDecoder().raw_decode(page_html, brace)
                    if isinstance(psd, dict) and isinstance(psd.get("products"), list):
                        psd_products = [p for p in psd["products"] if isinstance(p, dict)]
                except Exception:
                    psd_products = []

        candidates: list[DiscoveredCandidatePayload] = []
        seen_configs: set[tuple[str, str, str]] = set()

        for prod in psd_products:
            dims = prod.get("dimensions") or {}
            if not isinstance(dims, dict):
                continue
            part_no = str(prod.get("aosContainerPartNumber") or prod.get("btrOrFdPartNumber") or "").strip()
            screen_raw = str(dims.get("chassis-dimensionScreensize") or dims.get("dimensionScreensize") or "").strip()
            cores_raw = str(dims.get("processor-cpuCoreCount-gpuCoreCount") or "").strip()
            chip_label, gen_year = AppleIndiaStoreAdapter._parse_chip_from_part(part_no)
            size_digit_m = re.search(r"(13|14|15|16)", screen_raw)
            if not size_digit_m:
                size_digit_m = re.search(r"(?:^|[^0-9])(13|14|15|16)(?:_?INCH)", part_no, re.I)
            size_key = size_digit_m.group(1) if size_digit_m else ("14" if is_pro else "13")
            dedup_key = (base_name.lower(), size_key, f"{chip_label}:{cores_raw}".lower())
            if dedup_key in seen_configs:
                continue
            seen_configs.add(dedup_key)

            inches = AppleIndiaStoreAdapter._screen_inches_label(size_key, base_name)
            fam_name = f"Apple {base_name} {size_key}"
            fam_slug = slugify(fam_name, max_len=140)
            cpu_text = chip_label
            gpu_text = f"{chip_label} Integrated GPU"
            if "-" in cores_raw:
                cpu_c, gpu_c = cores_raw.split("-", 1)
                if cpu_c.isdigit() and gpu_c.isdigit():
                    cpu_text = f"{chip_label} ({cpu_c}-core CPU / {gpu_c}-core GPU)"
                    gpu_text = f"{chip_label} {gpu_c}-core GPU"

            specs: dict[str, str] = {
                "cpu": cpu_text,
                "gpu": gpu_text,
                "display_inches": inches,
                "panel_type": panel_type,
                "resolution": "3456 X 2234" if (is_pro and size_key == "16") else ("2880 X 1864" if size_key == "15" else default_res),
                "refresh_hz": default_hz,
                "brightness_nits": default_nits,
                "os": "macOS",
            }
            ram_dim = str(dims.get("dimensionMemory") or "").strip()
            stor_dim = str(dims.get("dimensionCapacity") or "").strip()
            if ram_dim and re.search(r"\d+\s*gb", ram_dim, re.I):
                specs["ram_gb"] = ram_dim.upper()
            if stor_dim and re.search(r"\d+\s*(?:gb|tb)", stor_dim, re.I):
                specs["storage_gb"] = stor_dim.upper()

            title_bits = [fam_name, chip_label.replace("Apple ", "")]
            if cores_raw and "-" in cores_raw:
                cpu_c, gpu_c = cores_raw.split("-", 1)
                if cpu_c.isdigit() and gpu_c.isdigit():
                    title_bits.append(f"{cpu_c}c/{gpu_c}g")
            if gen_year:
                title_bits.append(f"({gen_year})")
            title = " ".join(title_bits)[:300]

            # Attach official Apple India base INR price ONLY when confirmed in JSON-LD
            offer: ExtractedOffer | None = None
            if low_price_inr is not None:
                offer = ExtractedOffer(
                    seller_url=source_url,
                    selling_price=low_price_inr,
                    currency="INR",
                    availability="in_stock",
                    is_family_level_price=False,
                    raw_price_text=f"₹{low_price_inr} (Apple India Official Store starting price)",
                )

            core_tag = f"-{cores_raw.replace('-', 'C')}" if cores_raw else ""
            sku_code = re.sub(
                r"[^A-Z0-9_-]",
                "",
                f"APL-{base_name.replace(' ', '')[:6]}-{size_key}-{chip_label.replace('Apple ', '').replace(' ', '').replace('/', '')}{core_tag}".upper(),
            )[:64]
            candidates.append(
                DiscoveredCandidatePayload(
                    source_key="apple_india",
                    source_url=source_url,
                    title=title,
                    brand="Apple",
                    category_slug="laptops-workstations",
                    model_number=sku_code,
                    sku=sku_code,
                    region_code="IN",
                    specifications=specs,
                    raw_evidence={
                        "apple_part": part_no,
                        "family_name": fam_name,
                        "price_note": "Official Apple India Store starting INR price from JSON-LD AggregateOffer.",
                    },
                    evidence_type="manufacturer_official",
                    extractor_used="json_ld",
                    source_type="manufacturer_public",
                    extraction_confidence=Decimal("0.940"),
                    offer=offer,
                    seller_name="Apple India Official Store" if offer else None,
                    seller_domain="www.apple.com" if offer else None,
                    family_slug=fam_slug,
                    family_name=fam_name,
                    generation_year=gen_year,
                    image_url=image_url,
                    identity_status="verified",
                )
            )

        # Fallback if Apple page lacked productSelectionData but had valid Product JSON-LD
        if not candidates and low_price_inr is not None:
            fam_name = f"Apple {base_name}"
            fam_slug = slugify(fam_name, max_len=140)
            sku_code = f"APL-{re.sub(r'[^A-Z0-9]', '', base_name.upper())}-IN"
            candidates.append(
                DiscoveredCandidatePayload(
                    source_key="apple_india",
                    source_url=source_url,
                    title=fam_name,
                    brand="Apple",
                    category_slug="laptops-workstations",
                    model_number=sku_code,
                    sku=sku_code,
                    region_code="IN",
                    specifications={
                        "panel_type": panel_type,
                        "os": "macOS",
                    },
                    raw_evidence={"family_name": fam_name},
                    evidence_type="manufacturer_official",
                    extractor_used="json_ld",
                    source_type="manufacturer_public",
                    extraction_confidence=Decimal("0.900"),
                    offer=ExtractedOffer(
                        seller_url=source_url,
                        selling_price=low_price_inr,
                        currency="INR",
                        availability="in_stock",
                        is_family_level_price=False,
                        raw_price_text=f"₹{low_price_inr} (Apple India Official Store)",
                    ),
                    seller_name="Apple India Official Store",
                    seller_domain="www.apple.com",
                    family_slug=fam_slug,
                    family_name=fam_name,
                    image_url=image_url,
                    identity_status="verified",
                )
            )

        return candidates[:6]

    async def discover(self, source: DiscoverySource, intent: DiscoveryIntent) -> SourceDiscoveryBatch:
        _ = source
        start = time.monotonic()
        if intent.brand and intent.brand.lower() != "apple":
            return SourceDiscoveryBatch(
                source_key=self.source_key,
                status="no_product_exists",
                reason=f"Skipped Apple India Official Store for brand={intent.brand}.",
                latency_ms=int((time.monotonic() - start) * 1000),
            )
        client = self._client()
        cands: list[DiscoveredCandidatePayload] = []
        urls_used: list[str] = []
        last_err: str | None = None
        for buy_url in self._BUY_PAGES:
            try:
                resp = await client.request(
                    "GET",
                    buy_url,
                    headers={"User-Agent": settings.discovery_bot_user_agent},
                    allowed_content_types=("text/html", "application/xhtml+xml"),
                    allow_404=True,
                )
                if resp.status_code != 200:
                    last_err = f"Apple India Store returned HTTP {resp.status_code}."
                    continue
                urls_used.append(buy_url)
                parsed = self.parse_apple_buy_page(
                    resp.body.decode("utf-8", errors="replace"),
                    source_url=buy_url,
                )
                cands.extend(parsed)
            except SafeHttpError as exc:
                last_err = str(exc)
            except Exception as exc:
                last_err = type(exc).__name__

        elapsed = int((time.monotonic() - start) * 1000)
        return SourceDiscoveryBatch(
            source_key=self.source_key,
            status="succeeded" if cands else ("source_unavailable" if last_err else "no_product_exists"),
            candidates=cands,
            discovered_urls=urls_used,
            failure_classification="source_unavailable" if (last_err and not cands) else None,
            reason=None if cands else (last_err or "No matching Apple India Official Store configs found."),
            latency_ms=elapsed,
        )

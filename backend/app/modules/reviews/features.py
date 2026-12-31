"""Deterministic, shared feature-engineering pipeline for S5 Review Authenticity ML.

Used identically during offline training (`ml/reviews/train_authenticity_model.py`)
and online inference (`app/modules/reviews/service.py`) to guarantee zero train/serve skew.

Only signals legitimately present in a single review text (+ optional rating / verified flag)
are computed. Unavailable behavioral signals (e.g., reviewer history, review burst timing,
cross-reviewer graph, account age) are explicitly disclosed in `UNAVAILABLE_SINGLE_TEXT_SIGNALS`.
"""

from __future__ import annotations

import math
import re
from collections import Counter
from typing import Any

FEATURE_NAMES: tuple[str, ...] = (
    "char_count",
    "word_count",
    "avg_word_len",
    "sentence_count",
    "avg_sentence_len_words",
    "unique_word_ratio",
    "stopword_ratio",
    "digit_ratio",
    "uppercase_ratio",
    "exclamation_count",
    "question_count",
    "punctuation_density",
    "first_person_ratio",
    "superlative_hype_count",
    "technical_specificity_count",
    "contrast_caveat_count",
    "max_repeated_bigram_freq",
    "rating_normalized",
)

FEATURE_DESCRIPTIONS: dict[str, str] = {
    "char_count": "Total character length of the review text",
    "word_count": "Total alphanumeric word count",
    "avg_word_len": "Average character length per word",
    "sentence_count": "Number of sentence delimiters (. ! ?)",
    "avg_sentence_len_words": "Average words per sentence",
    "unique_word_ratio": "Type-token ratio (lexical diversity)",
    "stopword_ratio": "Fraction of common English function words",
    "digit_ratio": "Fraction of numeric characters (measurements, versions, specs)",
    "uppercase_ratio": "Fraction of uppercase letters among alphabetic characters",
    "exclamation_count": "Count of exclamation marks (!)",
    "question_count": "Count of question marks (?)",
    "punctuation_density": "Punctuation characters per total character",
    "first_person_ratio": "First-person pronoun usage (I, my, me, mine, we, our)",
    "superlative_hype_count": "Generic promotional / hype phrases detected",
    "technical_specificity_count": "Concrete engineering / durability / hardware terms",
    "contrast_caveat_count": "Balanced tradeoff / caveat markers (but, however, issue, etc.)",
    "max_repeated_bigram_freq": "Highest repetition count of any two-word phrase",
    "rating_normalized": "Normalized star rating in [0, 1] (0.5 if absent)",
}

UNAVAILABLE_SINGLE_TEXT_SIGNALS: tuple[str, ...] = (
    "reviewer_account_age_and_velocity",
    "temporal_review_burst_cluster",
    "cross_product_reviewer_similarity_graph",
    "platform_cryptographic_purchase_verification",
    "incentivized_refund_or_coupon_metadata",
)

_WORD_RE = re.compile(r"[a-zA-Z0-9']+")
_SENT_RE = re.compile(r"[.!?]+")
_PUNCT_RE = re.compile(r"[^\w\s]")

_STOPWORDS = frozenset(
    {
        "a", "an", "and", "are", "as", "at", "be", "but", "by", "for", "from", "has", "have",
        "he", "in", "is", "it", "its", "of", "on", "that", "the", "this", "to", "was", "were",
        "will", "with", "you", "your", "they", "them", "very", "so", "not", "no", "or",
    }
)

_FIRST_PERSON = frozenset({"i", "me", "my", "mine", "myself", "we", "our", "ours", "us"})

_HYPE_PHRASES = (
    "best product ever",
    "must buy",
    "life changing",
    "mind blowing",
    "100% recommend",
    "buy without thinking",
    "paisa vasool",
    "awesome product",
    "superb quality",
    "nice product",
    "very good product",
    "would definitely recommend",
    "great product",
    "highly recommend",
    "love this",
    "works great",
)

_SPECIFIC_TERMS = (
    "battery", "thermal", "fan", "hinge", "screen", "display", "keyboard", "port",
    "charger", "usb", "hdmi", "ram", "ssd", "bios", "driver", "linux", "ubuntu",
    "matlab", "cad", "solidworks", "voltage", "accuracy", "calibration", "probe",
    "warranty", "service", "months", "weeks", "semester", "lab", "hours", "minutes",
    "cable", "button", "switch", "material", "plastic", "metal", "weight", "size",
    "manual", "replacement", "defect", "repair", "install", "setup",
)

_CAVEAT_RE = re.compile(
    r"\b(but|however|although|though|except|con|cons|downside|issue|issues|minor|weak|unfortunately|drawback)\b"
)


def extract_review_features(
    text: str,
    *,
    rating: int | None = None,
) -> list[float]:
    """Extract the 18 ordered float features for one review text."""
    stripped = text.strip()
    char_count = len(stripped)
    lowered = stripped.lower()
    words = _WORD_RE.findall(lowered)
    word_count = len(words)

    if word_count == 0 or char_count == 0:
        return [0.0] * (len(FEATURE_NAMES) - 1) + [0.5 if rating is None else (rating - 1) / 4.0]

    avg_word_len = sum(len(w) for w in words) / word_count
    sentences = [s for s in _SENT_RE.split(stripped) if s.strip()]
    sentence_count = max(1, len(sentences))
    avg_sentence_len_words = word_count / sentence_count
    unique_word_ratio = len(set(words)) / word_count
    stopword_ratio = sum(1 for w in words if w in _STOPWORDS) / word_count
    digit_ratio = sum(1 for ch in stripped if ch.isdigit()) / char_count

    alpha_chars = [ch for ch in stripped if ch.isalpha()]
    uppercase_ratio = (
        sum(1 for ch in alpha_chars if ch.isupper()) / len(alpha_chars) if alpha_chars else 0.0
    )
    exclamation_count = float(stripped.count("!"))
    question_count = float(stripped.count("?"))
    punctuation_density = len(_PUNCT_RE.findall(stripped)) / char_count
    first_person_ratio = sum(1 for w in words if w in _FIRST_PERSON) / word_count

    superlative_hype_count = float(sum(1 for p in _HYPE_PHRASES if p in lowered))
    technical_specificity_count = float(sum(1 for t in _SPECIFIC_TERMS if t in lowered))
    contrast_caveat_count = float(len(_CAVEAT_RE.findall(lowered)))

    if word_count >= 2:
        bigrams = zip(words, words[1:], strict=False)
        max_repeated_bigram_freq = float(max(Counter(bigrams).values()))
    else:
        max_repeated_bigram_freq = 0.0

    rating_normalized = 0.5 if rating is None else (max(1, min(5, rating)) - 1) / 4.0

    values = [
        float(char_count),
        float(word_count),
        round(avg_word_len, 6),
        float(sentence_count),
        round(avg_sentence_len_words, 6),
        round(unique_word_ratio, 6),
        round(stopword_ratio, 6),
        round(digit_ratio, 6),
        round(uppercase_ratio, 6),
        exclamation_count,
        question_count,
        round(punctuation_density, 6),
        round(first_person_ratio, 6),
        superlative_hype_count,
        technical_specificity_count,
        contrast_caveat_count,
        max_repeated_bigram_freq,
        round(rating_normalized, 6),
    ]
    return [0.0 if not math.isfinite(v) else v for v in values]


def normalize_review_for_dedup(text: str) -> str:
    """Canonical lowercase whitespace-collapsed key for leakage-free deduplication."""
    return " ".join(text.strip().lower().split())


# Explicit independence disclaimers stripped before sponsor/affiliate detection
# so genuine independent reviewers saying "not sponsored" are NEVER flagged.
_INDEPENDENCE_DISCLAIMER_RE = re.compile(
    r"\b("
    r"not\s+(?:a\s+)?sponsored|unpaid|not\s+paid|no\s+affiliate\s+links?|"
    r"not\s+affiliated|no\s+sponsorship|without\s+sponsorship|"
    r"bought\s+(?:this\s+|it\s+)?with\s+my\s+own\s+money|"
    r"purchased\s+(?:this\s+|it\s+)?with\s+my\s+own\s+money|"
    r"paid\s+for\s+(?:this\s+|it\s+)?myself|"
    r"independent\s+review|not\s+incentivized|not\s+gifted|not\s+sent\s+for\s+review"
    r")\b",
    re.I,
)

_SPONSORED_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("sponsored disclosure", re.compile(r"\bsponsored\s+(?:by|post|video|content|review)\b", re.I)),
    ("paid partnership", re.compile(r"\bpaid\s+(?:partnership|promotion|review|collaboration)\b", re.I)),
    ("brand partnership", re.compile(r"\b(?:partnered\s+with|in\s+partnership\s+with|in\s+collaboration\s+with)\b", re.I)),
    ("brand ambassador", re.compile(r"\bbrand\s+(?:ambassador|partner)\b", re.I)),
    ("brought to you by", re.compile(r"\bbrought\s+to\s+you\s+by\b", re.I)),
    ("thanks for sponsoring", re.compile(r"\bthanks\s+to\s+.{1,40}\s+for\s+sponsoring\b", re.I)),
    ("sponsored hashtag", re.compile(r"(?:^|\s)#(?:ad|sponsored|paid|paidpartnership|brandpartner)\b", re.I)),
    ("advertorial", re.compile(r"\badvertorial\b", re.I)),
    ("standalone sponsored marker", re.compile(r"(?:^|[.!?\n]\s*)sponsored[!:]", re.I)),
)

_INCENTIVIZED_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    (
        "received free unit",
        re.compile(r"\breceived\s+(?:this|the)\s+(?:product|laptop|unit|device)\s+(?:for\s+)?free\b|\breceived\s+(?:it\s+)?for\s+free\b", re.I),
    ),
    (
        "sent for review",
        re.compile(r"\bsent\s+(?:to\s+)?me\s+(?:this|a|the)?\s*(?:unit|laptop|product|device)?\s*for\s+review\b", re.I),
    ),
    ("gifted by brand", re.compile(r"\bgifted\s+by\b", re.I)),
    (
        "complimentary unit",
        re.compile(r"\bcomplimentary\s+(?:unit|sample|product|laptop|device)\b", re.I),
    ),
    (
        "in exchange for review",
        re.compile(r"\bin\s+exchange\s+for\s+(?:an?\s+|my\s+)?(?:honest\s+|unbiased\s+)?review\b", re.I),
    ),
    ("review sample provided", re.compile(r"\breview\s+sample\s+provided\b|\bfree\s+sample\b", re.I)),
    (
        "provided by brand",
        re.compile(r"\b(?:provided|supplied)\s+by\s+the\s+(?:brand|manufacturer|company)\b|\bcourtesy\s+of\s+the\s+(?:brand|manufacturer)\b", re.I),
    ),
    ("amazon vine / incentivized", re.compile(r"\b(?:amazon\s+vine|vine\s+voice|incentivized\s+review|received\s+compensation)\b", re.I)),
)

_AFFILIATE_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("affiliate link", re.compile(r"\baffiliate\s+(?:link|links|commission)\b", re.I)),
    ("commission disclosure", re.compile(r"\bearn(?:s|ing)?\s+a\s+(?:small\s+)?commission\b", re.I)),
    (
        "promo/coupon/referral code",
        re.compile(
            r"\buse\s+(?:my\s+|this\s+)?(?:promo\s+|coupon\s+|discount\s+|referral\s+)?code\b|"
            r"\b(?:promo|coupon|discount)\s+code\b|\breferral\s+link\b",
            re.I,
        ),
    ),
    ("buy via my link", re.compile(r"\b(?:buy|shop|order)\s+(?:via|using|through)\s+my\s+link\b", re.I)),
    ("link in bio/description", re.compile(r"\blink\s+in\s+(?:my\s+)?(?:bio|description)\b", re.I)),
    ("creator storefront", re.compile(r"\bcheck\s+out\s+my\s+(?:store|amazon\s+storefront)\b", re.I)),
)

_AFFILIATE_URL_RE = re.compile(
    r"(?:https?://)?(?:www\.)?(?:amzn\.to/|fkrt\.it/|bit\.ly/|tinyurl\.com/)"
    r"|[?&](?:tag|affid|aff_id|ref_id)="
    r"|utm_campaign=sponsor",
    re.I,
)

_PROMO_CTA_PHRASES: tuple[str, ...] = (
    "buy now",
    "order now",
    "grab yours",
    "don't miss out",
    "hurry up",
    "limited time offer",
    "best deal ever",
    "10/10 must buy",
    "worth every single penny",
    "hands down the best",
    "go for it blindly",
    "blindly buy",
)


def detect_commercialized_review(
    title: str | None,
    body: str,
    *,
    source_url: str | None = None,
    rating: int | None = None,
) -> dict[str, Any]:
    """Deterministically detect sponsored, incentivized, affiliate, or promotional spam reviews.

    Explicit independence disclaimers (e.g. "not sponsored", "no affiliate links",
    "bought with my own money") are stripped before matching so genuine reviewers
    who disclose independence are never falsely flagged.
    """
    raw_text = f"{title or ''} {body or ''}".strip()
    cleaned_text = _INDEPENDENCE_DISCLAIMER_RE.sub(" ", raw_text)
    lowered = cleaned_text.lower()
    url_haystack = f"{source_url or ''} {raw_text}"

    sponsored_hits = [label for label, pat in _SPONSORED_PATTERNS if pat.search(cleaned_text)]
    incentivized_hits = [label for label, pat in _INCENTIVIZED_PATTERNS if pat.search(cleaned_text)]
    affiliate_hits = [label for label, pat in _AFFILIATE_PATTERNS if pat.search(cleaned_text)]
    if _AFFILIATE_URL_RE.search(url_haystack):
        affiliate_hits.append("affiliate/shortened referral URL")

    promo_cta_hits = [p for p in _PROMO_CTA_PHRASES if p in lowered]
    hype_hits = [p for p in _HYPE_PHRASES if p in lowered]
    spec_count = sum(1 for t in _SPECIFIC_TERMS if t in lowered)
    caveat_count = len(_CAVEAT_RE.findall(lowered))

    is_promo_spam = (
        spec_count == 0
        and caveat_count == 0
        and (
            len(promo_cta_hits) >= 2
            or (len(promo_cta_hits) >= 1 and len(hype_hits) >= 2)
            or len(hype_hits) >= 3
        )
    )

    signals: list[str] = []
    category = "genuine"
    score = 0.0

    if sponsored_hits:
        category = "sponsored"
        score = min(0.99, 0.92 + 0.02 * (len(sponsored_hits) - 1))
        signals.extend(sponsored_hits)
    if incentivized_hits:
        if category == "genuine":
            category = "incentivized"
            score = min(0.98, 0.88 + 0.02 * (len(incentivized_hits) - 1))
        signals.extend(incentivized_hits)
    if affiliate_hits:
        if category == "genuine":
            category = "affiliate"
            score = min(0.97, 0.86 + 0.02 * (len(affiliate_hits) - 1))
        signals.extend(affiliate_hits)
    if is_promo_spam:
        if category == "genuine":
            category = "promotional_spam"
            score = min(0.92, 0.68 + 0.05 * (len(promo_cta_hits) + len(hype_hits) - 2))
        signals.append(
            f"promotional hype without technical specifics ({', '.join((promo_cta_hits + hype_hits)[:4])})"
        )

    is_comm = category != "genuine"
    if not is_comm and (promo_cta_hits or hype_hits) and spec_count == 0:
        # Mild non-blocking promotional tone noted in score only
        score = min(0.45, 0.15 * len(promo_cta_hits) + 0.08 * len(hype_hits))

    return {
        "is_commercialized": is_comm,
        "commercialized_score": round(score, 4),
        "commercialized_category": category,
        "commercialized_signals": list(dict.fromkeys(signals)),
    }

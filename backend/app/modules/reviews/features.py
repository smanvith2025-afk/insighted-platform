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

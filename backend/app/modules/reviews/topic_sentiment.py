"""Deterministic 12-topic sentiment extraction, near-duplicate dedup & config-match tagging."""

from __future__ import annotations

import hashlib
import re
from collections import Counter
from dataclasses import dataclass, field
from typing import Any

TOPICS: tuple[str, ...] = (
    "display",
    "performance",
    "battery",
    "thermals",
    "fan_noise",
    "keyboard",
    "build_quality",
    "portability",
    "gaming",
    "programming",
    "reliability",
    "customer_support",
)

_TOPIC_KEYWORDS: dict[str, tuple[str, ...]] = {
    "display": (
        "display", "screen", "oled", "ips", "brightness", "color",
        "colour", "hz", "refresh", "hdr", "glare",
    ),
    "performance": (
        "performance", "fast", "speed", "cpu", "gpu", "benchmark",
        "compile", "compiling", "ram", "snappy", "slow", "lag",
    ),
    "battery": ("battery", "battery life", "charge", "charging", "unplugged", "hours", "whr", "drain"),
    "thermals": (
        "thermal", "thermals", "hot", "heat", "temperature", "throttle",
        "throttling", "warm", "cool", "cooling",
    ),
    "fan_noise": ("fan", "fans", "loud", "quiet", "silent", "noise", "whine", "coil whine", "whoosh"),
    "keyboard": ("keyboard", "typing", "keys", "trackpad", "touchpad", "key travel", "backlight"),
    "build_quality": (
        "build", "chassis", "aluminum", "aluminium", "hinge", "flex",
        "solid", "plastic", "premium", "sturdy",
    ),
    "portability": ("light", "lightweight", "heavy", "weight", "portable", "compact", "thin", "carry", "backpack"),
    "gaming": ("gaming", "game", "games", "fps", "rtx", "frame rate", "dlss", "cyberpunk", "valorant"),
    "programming": (
        "programming", "coding", "code", "linux", "ubuntu", "docker",
        "dev", "developer", "ide", "wsl", "vscode", "compile",
    ),
    "reliability": (
        "reliable", "reliability", "issue", "issues", "bug", "bugs",
        "failed", "failure", "dead", "defect", "liquid metal", "driver",
    ),
    "customer_support": (
        "warranty", "support", "service center", "rma", "repair",
        "replacement", "customer service", "speakers", "speaker", "webcam", "camera", "ports", "thunderbolt",
    ),
}

_POSITIVE_WORDS: frozenset[str] = frozenset(
    {
        "great", "good", "excellent", "amazing", "awesome", "fantastic", "solid", "crisp",
        "bright", "vivid", "fast", "smooth", "quiet", "silent", "cool", "light", "lightweight",
        "portable", "love", "loved", "impressive", "reliable", "sturdy", "premium", "best",
        "comfortable", "sharp", "long", "decent", "happy", "wonderful", "clean", "superb",
    }
)

_NEGATIVE_WORDS: frozenset[str] = frozenset(
    {
        "bad", "poor", "terrible", "awful", "worst", "loud", "noisy", "hot", "overheat",
        "overheating", "throttle", "throttling", "heavy", "bulky", "dim", "washed", "slow",
        "laggy", "short", "drain", "drains", "issue", "issues", "problem", "problems", "bug",
        "bugs", "broken", "failed", "failure", "flex", "wobbly", "coil", "whine", "hate",
        "disappointed", "annoying", "mediocre", "weak", "unreliable", "defect", "defective",
    }
)

_NEGATION_WORDS: frozenset[str] = frozenset(
    {"not", "no", "never", "hardly", "barely", "without", "isn't", "don't", "doesn't", "won't"}
)
_SPLIT_CLAUSE_RE = re.compile(r"[.!?;\n]+|,\s+(?:but|however|although|yet|though)\s+", re.I)


def normalize_for_dedup(text: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"[^a-z0-9\s]", " ", text.lower())).strip()


def compute_content_hash(text: str) -> str:
    return hashlib.sha256(normalize_for_dedup(text).encode("utf-8")).hexdigest()


def _word_shingles(text: str, k: int = 5) -> set[str]:
    words = normalize_for_dedup(text).split()
    if len(words) < k:
        return {" ".join(words)} if words else set()
    return {" ".join(words[i : i + k]) for i in range(len(words) - k + 1)}


def assign_dedup_clusters(texts: list[str], *, threshold: float = 0.72) -> list[str]:
    """Group exact and near-duplicate/syndicated reviews into shared cluster hashes."""
    clusters: list[tuple[set[str], str]] = []
    out_hashes: list[str] = []
    for txt in texts:
        chash = compute_content_hash(txt)
        sh = _word_shingles(txt, k=5)
        matched_cluster: str | None = None
        for existing_sh, existing_hash in clusters:
            if not sh or not existing_sh:
                continue
            inter = len(sh & existing_sh)
            if inter == 0:
                continue
            jaccard = inter / len(sh | existing_sh)
            if jaccard >= threshold:
                matched_cluster = existing_hash
                break
        if matched_cluster is None:
            matched_cluster = chash
            clusters.append((sh, chash))
        out_hashes.append(matched_cluster)
    return out_hashes


def classify_config_match_detailed(
    review_text: str,
    *,
    family_name: str | None = None,
    model_number: str | None,
    sku: str | None,
    gpu: str | None,
    generation_year: int | None,
) -> str:
    """Return 4-tier match: `exact_configuration` | `closely_related` | `family_level` | `unresolved`."""
    low = review_text.lower()
    if model_number and len(model_number) >= 5 and model_number.lower() in low:
        return "exact_configuration"
    if sku and len(sku) >= 6 and sku.lower() in low:
        return "exact_configuration"

    # Explicit conflicting GPU guard (e.g., target RTX 5070 vs review covering RTX 4060)
    rev_gpus = {m.replace(" ", "") for m in re.findall(r"rtx\s*\d{4}(?:\s*ti)?", low)}
    if gpu:
        t_gpu_m = re.search(r"rtx\s*\d{4}(?:\s*ti)?", gpu.lower())
        if t_gpu_m:
            t_gpu = t_gpu_m.group(0).replace(" ", "")
            if rev_gpus and t_gpu not in rev_gpus:
                return "family_level"
            if t_gpu in rev_gpus:
                if not generation_year or str(generation_year) in low:
                    return "exact_configuration"
                return "closely_related"

    if (
        generation_year
        and str(generation_year) in low
        and (not family_name or any(tok in low for tok in family_name.lower().split() if len(tok) >= 3))
    ):
        return "closely_related"

    if family_name:
        fam_tokens = [tok for tok in re.findall(r"[a-z0-9]+", family_name.lower()) if len(tok) >= 3]
        if fam_tokens and sum(1 for tok in fam_tokens if tok in low) >= min(2, len(fam_tokens)):
            return "family_level"
        return "unresolved"
    return "family_level"


def classify_config_match(
    review_text: str,
    *,
    model_number: str | None,
    sku: str | None,
    gpu: str | None,
    generation_year: int | None,
) -> str:
    """DB-constraint-safe 2-tier match: `exact_configuration` vs `family_level`."""
    detail = classify_config_match_detailed(
        review_text,
        family_name=None,
        model_number=model_number,
        sku=sku,
        gpu=gpu,
        generation_year=generation_year,
    )
    return "exact_configuration" if detail == "exact_configuration" else "family_level"


def score_clause_polarity(clause: str) -> str:
    """Return 'positive', 'negative', or 'mixed'/'neutral' with simple negation flip."""
    tokens = re.findall(r"[a-z']+", clause.lower())
    pos = 0
    neg = 0
    for idx, tok in enumerate(tokens):
        window = tokens[max(0, idx - 2) : idx]
        negated = any(w in _NEGATION_WORDS for w in window)
        if tok in _POSITIVE_WORDS:
            if negated:
                neg += 1
            else:
                pos += 1
        elif tok in _NEGATIVE_WORDS:
            if negated:
                pos += 1
            else:
                neg += 1
    if pos > 0 and neg == 0:
        return "positive"
    if neg > 0 and pos == 0:
        return "negative"
    if pos > 0 and neg > 0:
        return "mixed"
    return "neutral"


@dataclass
class TopicAggregate:
    topic: str
    positive_count: int = 0
    negative_count: int = 0
    mixed_count: int = 0
    praise_phrases: Counter[str] = field(default_factory=Counter)
    complaint_phrases: Counter[str] = field(default_factory=Counter)
    sample_excerpts: list[dict[str, str]] = field(default_factory=list)

    def to_record(self) -> dict[str, Any]:
        return {
            "topic": self.topic,
            "positive_count": self.positive_count,
            "negative_count": self.negative_count,
            "mixed_count": self.mixed_count,
            "recurring_praise": [p for p, _ in self.praise_phrases.most_common(4)],
            "recurring_complaints": [c for c, _ in self.complaint_phrases.most_common(4)],
            "sample_excerpts": self.sample_excerpts[:3],
        }


def extract_topic_sentiments(
    reviews: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    """Aggregate 12-topic sentiment across deduplicated review dicts (`body`, `source_url`, `source_label`)."""
    aggs: dict[str, TopicAggregate] = {t: TopicAggregate(topic=t) for t in TOPICS}
    for rev in reviews:
        body = str(rev.get("body") or "")
        src_url = str(rev.get("source_url") or "")
        src_label = str(rev.get("source_label") or "Owner review")
        clauses = [c.strip() for c in _SPLIT_CLAUSE_RE.split(body) if len(c.strip()) >= 12]
        seen_topic_in_rev: set[str] = set()
        for clause in clauses:
            low = clause.lower()
            pol = score_clause_polarity(clause)
            if pol == "neutral":
                continue
            for topic in TOPICS:
                if any(re.search(rf"(?<!\w){re.escape(kw)}(?!\w)", low) for kw in _TOPIC_KEYWORDS[topic]):
                    agg = aggs[topic]
                    if topic not in seen_topic_in_rev:
                        seen_topic_in_rev.add(topic)
                        if pol == "positive":
                            agg.positive_count += 1
                        elif pol == "negative":
                            agg.negative_count += 1
                        else:
                            agg.mixed_count += 1
                    snippet = clause[:180].strip()
                    if pol == "positive":
                        agg.praise_phrases[snippet] += 1
                    elif pol == "negative":
                        agg.complaint_phrases[snippet] += 1
                    if len(agg.sample_excerpts) < 3 and snippet:
                        agg.sample_excerpts.append(
                            {"text": snippet, "polarity": pol, "source": src_label, "url": src_url}
                        )
    return [
        agg.to_record()
        for agg in aggs.values()
        if (agg.positive_count + agg.negative_count + agg.mixed_count) > 0
    ]

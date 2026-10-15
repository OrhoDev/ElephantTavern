"""BGM mood tags aligned with ``derive_music_mood`` (combat / social / downtime)."""

from __future__ import annotations

from typing import Any, Iterable, List

MUSIC_MOOD_TAGS: frozenset[str] = frozenset({"combat", "social", "downtime"})
MUSIC_MOOD_TAG_ORDER: tuple[str, ...] = ("combat", "social", "downtime")


def normalize_track_mood_tags(tags: Iterable[Any] | None) -> List[str]:
    """Keep only engine mood tags, lowercase, stable order."""
    seen: set[str] = set()
    out: List[str] = []
    for raw in tags or []:
        t = str(raw or "").strip().lower()
        if t not in MUSIC_MOOD_TAGS or t in seen:
            continue
        seen.add(t)
        out.append(t)
    order = {name: i for i, name in enumerate(MUSIC_MOOD_TAG_ORDER)}
    out.sort(key=lambda x: order.get(x, 99))
    return out

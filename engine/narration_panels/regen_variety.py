"""Same-turn regen: wording first, a different beat only after several tries.

Index 0 is the original reply. Live Regenerate counts from 1. The next
clicks stay on the same narrator instruction (a little warmer, new
seed) so a swipe can reword the same result. From ``REGEN_BEAT_THRESHOLD``
on, the fourth click, one open line asks for another turn of events.

The beat is rendered inside ``<turn_frame>``, after ``</history>``, so
the cacheable prefix stays put. A wording regen does not leave the
compact social frame; the nonce is for sampling and occupancy, not a
new instruction.

Turn the experiment off with ``REGEN_BEAT_EXPERIMENT = False``, or by
setting context ``_regen_beat_experiment`` to false.
"""

from __future__ import annotations

from typing import Any, Mapping

from engine.narration_panels.pacing import raised_regen_narration_temperature

# Default on so a regen of the same turn can be tried. Flip this to disable.
REGEN_BEAT_EXPERIMENT = True

# Fourth Regenerate click (live attempts count from 1). Earlier clicks
# are wording passes: same instruction, hotter draw, new seed.
REGEN_BEAT_THRESHOLD = 4

# It does not say what: "the NPC refuses" broke every scene where nobody was asked anything.
REGEN_BEAT_LINE = (
    "The player asked for another version of this beat several times. Let it go another way than the most "
    "obvious one: a different choice, reaction or turn that fits these people and this moment."
)

_SEED_MOD = 2_147_483_647
_SEED_STRIDE = 1_000_003


def experiment_enabled(context: Mapping[str, Any] | None = None) -> bool:
    """Module default, unless this context set ``_regen_beat_experiment``."""
    if isinstance(context, Mapping) and "_regen_beat_experiment" in context:
        return bool(context.get("_regen_beat_experiment"))
    return bool(REGEN_BEAT_EXPERIMENT)


def _as_index(regen_index: Any) -> int:
    try:
        return max(0, int(regen_index))
    except (TypeError, ValueError):
        return 0


def regen_seed_for_index(base_seed: Any, regen_index: Any) -> int:
    """Seed for this regen index. Index 0 keeps ``base_seed``; later indexes move it."""
    try:
        base = int(base_seed)
    except (TypeError, ValueError):
        base = 1
    base = base % _SEED_MOD
    if base <= 0:
        base = 1
    idx = _as_index(regen_index)
    if idx <= 0:
        return base
    mixed = (base + idx * _SEED_STRIDE) % _SEED_MOD
    return mixed if mixed > 0 else 1


def regen_nonce_for(seed: int, regen_index: Any) -> str:
    """Empty at index 0. Later indexes use ``{seed}-{index}`` (same shape as play regen)."""
    idx = _as_index(regen_index)
    if idx <= 0:
        return ""
    return f"{int(seed)}-{idx}"


def select_regen_beat(regen_index: Any, *, enabled: bool = True) -> str:
    """Alternate beat line, or empty when the experiment is off or still under the threshold."""
    if not enabled:
        return ""
    idx = _as_index(regen_index)
    if idx < REGEN_BEAT_THRESHOLD:
        return ""
    return REGEN_BEAT_LINE + "\n"


def regen_beat_for_context(context: Mapping[str, Any] | None) -> str:
    """Beat line for assembly. Reads ``_regen_index``; does not infer it from the nonce."""
    if not isinstance(context, Mapping):
        return ""
    from engine.secrets import TELLING_NOW_KEY
    from engine.skill_rolls import ROLL_KEY

    # The player's note, a decided roll and a secret being told already say how it goes.
    if any(context.get(key) for key in ("_player_ooc", ROLL_KEY, TELLING_NOW_KEY)):
        return ""
    return select_regen_beat(
        context.get("_regen_index"),
        enabled=experiment_enabled(context),
    )


def regen_draw_params(
    base_temperature: Any,
    base_seed: Any,
    regen_index: Any,
) -> dict[str, Any]:
    """Temperature, seed, nonce, and beat for one regen index. Pure."""
    idx = _as_index(regen_index)
    seed = regen_seed_for_index(base_seed, idx)
    return {
        "regen_index": idx,
        "temperature": raised_regen_narration_temperature(base_temperature, idx),
        "seed": seed,
        "nonce": regen_nonce_for(seed, idx),
        "beat": select_regen_beat(idx, enabled=True),
    }


def apply_regen_draw(
    context: dict,
    *,
    base_temperature: Any,
    base_seed: Any,
    regen_index: Any,
) -> dict[str, Any]:
    """Stamp regen index, nonce, seed, and temperature onto ``context``.

    When the experiment is off, returns the draw with an empty beat and
    does not stamp, so the caller can keep the older random regen path.
    """
    params = regen_draw_params(base_temperature, base_seed, regen_index)
    if not experiment_enabled(context):
        params["beat"] = ""
        return params
    context["_regen_index"] = params["regen_index"]
    if params["nonce"]:
        context["_regen_nonce"] = params["nonce"]
    else:
        context.pop("_regen_nonce", None)
    inf = context.get("inference")
    if not isinstance(inf, dict):
        inf = {}
        context["inference"] = inf
    inf["seed"] = params["seed"]
    inf["narration_temperature"] = params["temperature"]
    return params

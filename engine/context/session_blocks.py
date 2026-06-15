def session_atmosphere_block(context) -> str:
    """Player-set weather / temperature labels from session customization."""
    sp = context.get("session_prefs") if isinstance(context.get("session_prefs"), dict) else {}
    weather = str(sp.get("weather") or "").strip()
    temp = str(sp.get("temp") or "").strip()
    if not weather and not temp:
        return ""
    lines = []
    if weather:
        lines.append(f"Weather: {weather}")
    if temp:
        lines.append(f"Temperature: {temp}")
    return "<session_atmosphere>\n" + "\n".join(lines) + "\n</session_atmosphere>\n"


def narration_length_hint(context) -> str:
    """Map session verbosity + response_length to a narrator directive."""
    sp = context.get("session_prefs") if isinstance(context.get("session_prefs"), dict) else {}
    pref = str(sp.get("narration_verbosity") or "").strip().lower()
    rl = str(context.get("response_length") or "medium").strip().lower()
    if pref not in {"brief", "normal", "vivid"}:
        pref = {"short": "brief", "medium": "normal", "long": "vivid"}.get(rl, "normal")
    return {
        "brief": "Narration length: brief — at least 2–4 tight sentences in <narration>; still resolve the beat fully.",
        "normal": "Narration length: standard — one full paragraph (roughly 4–8 sentences); complete the beat before closing </narration>.",
        "vivid": "Narration length: vivid — a rich paragraph with sensory detail and emotional texture; still close </narration> promptly.",
    }.get(pref, "Narration length: standard — one full paragraph (roughly 4–8 sentences).")


def global_inventory_prompt_block(context) -> str:
    systems = context.get("systems") or {}
    if systems.get("inventory", True) is False:
        return ""
    if not bool(context.get("use_inventory", True)):
        return ""
    rp_style = str(context.get("rp_style") or "balanced").strip().lower()
    if rp_style in {"romance", "slice", "slice_of_life"}:
        return ""
    inv = context.get("global_inventory") or []
    if not inv:
        return ""
    parts = []
    for it in inv[:30]:
        if isinstance(it, dict):
            nm = str(it.get("name") or it.get("id") or "?")
            qty = int(it.get("qty", 1) or 1)
            parts.append(f"{nm} ×{qty}" if qty != 1 else nm)
        else:
            parts.append(str(it))
    rendered = ", ".join(parts) if parts else "none"
    return f"""<global_inventory>
{rendered}
</global_inventory>
"""

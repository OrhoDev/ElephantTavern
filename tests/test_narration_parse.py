from engine.pipeline import _extract_narration_from_response, wrap_narration_prose


def test_extract_narration_strips_trailing_stream_error():
    raw = (
        "<narration>\nRen stands in the kitchen.\n</narration>\n"
        "[Stream Error: list index out of range]"
    )
    text, diag = _extract_narration_from_response(raw)
    assert text == "Ren stands in the kitchen."
    assert diag == {}


def test_extract_narration_surfaces_rate_limit_error():
    raw = "ERROR: Rate Limit. Resets in 46.83s."
    text, diag = _extract_narration_from_response(raw)
    assert "Rate Limit" in text
    assert diag.get("error") == "provider_error"


def test_extract_narration_plain_prose():
    text, diag = _extract_narration_from_response("Ren stands in the kitchen.")
    assert text == "Ren stands in the kitchen."
    assert diag.get("source") == "plain_prose"


def test_extract_narration_plain_prose_strips_auxiliary_tags():
    raw = "Jordan nods.\n<scene_update>quiet</scene_update>"
    text, diag = _extract_narration_from_response(raw)
    assert text == "Jordan nods."
    assert diag.get("source") == "plain_prose"


def test_extract_narration_strips_orphan_output_close():
    raw = (
        "Mira answers from the stall.\n"
        "<Mira Ashford>He'll be at that bench before the bell.</Mira Ashford>\n"
        "</output>"
    )
    text, diag = _extract_narration_from_response(raw)
    assert "</output>" not in text
    assert "Mira answers from the stall." in text
    assert diag.get("source") == "plain_prose"


def test_extract_narration_strips_echoed_resolved_npc_actions():
    raw = (
        "<narration>\n"
        "<resolved_npc_actions>- Ren Carver: stays put.</resolved_npc_actions> "
        "Ren stays by the counter.\n"
        "</narration>"
    )
    text, diag = _extract_narration_from_response(raw)
    assert "resolved_npc_actions" not in text
    assert "Ren stays by the counter." in text
    assert diag == {}


def test_extract_narration_empty_response():
    text, diag = _extract_narration_from_response("   ")
    assert text == "(No narration block returned.)"
    assert diag.get("error") == "empty_narration"


def test_extract_narration_all_providers_failed_is_provider_error():
    raw = "[All providers failed for task 'narrator']"
    text, diag = _extract_narration_from_response(raw)
    assert "All providers failed" in text
    assert diag.get("error") == "provider_error"


def test_apply_extract_does_not_adopt_provider_error_as_tagged_prose():
    from types import SimpleNamespace

    from engine.pipeline.turn_narration_stage import NarrationStages

    class _Host(NarrationStages):
        pass

    host = _Host()
    raw = (
        "[All providers failed for task 'narrator']\n"
        "Skipped: anthropic (not configured); openai (not configured); "
        + ("Kesh stamps the chit. " * 12)
    )
    host.tc = SimpleNamespace(
        response=raw,
        diagnostics={},
        narration_segments=None,
        narration_document=None,
        final_output="",
        context={},
    )
    parse = host._apply_narration_extract_from_response()
    assert parse.get("error") == "provider_error"
    assert host.tc.diagnostics.get("narration_structured") is None


def test_wrap_narration_prose():
    assert wrap_narration_prose("Hello.") == "<narration>\nHello.\n</narration>"

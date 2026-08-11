"""Analyst LLM call reduction tests."""

from engine.analyst import execute_analyst_pipeline, run_bulk_validator
from engine.pipeline import _should_skip_analyst


def test_analyst_not_skipped_by_pipeline_heuristics():
    """Social/fast-path turns still reach the analyst; it self-gates internally."""
    skip, reason = _should_skip_analyst({"analyst": True})
    assert skip is False
    assert reason == "analyst_enabled"


def test_analyst_one_extractor_plus_one_bulk_validator():
  calls = []

  def ask_fn(prompt, system="", **kw):
      calls.append("extract" if "Extract durable" in prompt else "validate")
      if "Extract durable" in prompt:
          return (
              '{"changes": ['
              '{"type": "attribute", "entity": "Mira", "attribute": "status.mood", "new_value": "calm", "confidence": 0.7},'
              '{"type": "relation", "subject": "Mira", "predicate": "trusts", "object": "Jack", "confidence": 0.7}'
              "]}",
              0,
              0,
              "",
          )
      return '{"validations": [{"id": 0, "status": "clean"}, {"id": 1, "status": "clean"}]}', 0, 0, ""

  ctx = {
      "scene": "Tavern",
      "characters": [{"name": "Mira"}, {"name": "Jack"}],
      "turn_count": 2,
      "memory_session_id": "1",
  }
  out = execute_analyst_pipeline("Mira smiles at Jack.", ctx, ask_fn, persist_changes=False)
  assert out.get("status") == "success"
  assert calls == ["extract", "validate"]

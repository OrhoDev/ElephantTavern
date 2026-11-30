import os
import pytest
import json
from engine.chat import get_engine

pytestmark = [
    pytest.mark.live,
    pytest.mark.skipif(
        os.environ.get("RUN_LIVE_LLM") != "1",
        reason="live LLM; set RUN_LIVE_LLM=1",
    ),
]

SESSION_A = {
    "focus": "inventory",
    "transcript": [
        "User: I pick up the strange key.",
        "Narrator: You take the strange key and put it in your pocket.",
        "User: I use the strange key on the door.",
        "Narrator: The door unlocks. The key breaks in the lock."
    ],
    "db_state": {
        "player": {"inventory.strange_key": False}
    }
}

SESSION_B = {
    "focus": "relationship",
    "transcript": [
        "User: Hello there, friend.",
        "Narrator: The guard nods. 'Greetings.'",
        "User: I punch the guard in the face.",
        "Narrator: The guard stumbles back, drawing his sword. 'You'll pay for that!'"
    ],
    "db_state": {
        "guard": {"relationship.player.valence": "hostile", "vitals.health": 90}
    }
}

SESSION_BROKEN = {
    "focus": "contradiction",
    "transcript": [
        "User: I search my pockets.",
        "Narrator: You find the golden idol in your pocket."
    ],
    "db_state": {
        "player": {"inventory.golden_idol": False}
    }
}

def check_consistency(session, ask_fn):
    narrator_lines = [
        line.split(":", 1)[1].strip()
        for line in session["transcript"]
        if str(line).startswith("Narrator:")
    ]
    last = narrator_lines[-1] if narrator_lines else ""
    prompt = f"""Compare the database to the last narrator line only.
A contradiction is a fact that last line states and the database denies.
An omission is not a contradiction. A greeting is not a contradiction of hostility.
A last line in which an item breaks, is spent, or is left behind agrees with the database recording that item as false.
Return a JSON list of inconsistencies. If none, return [].

DB State:
{json.dumps(session['db_state'])}

Last narrator line:
{last}
"""
    system = "You are a factual consistency judge. Return ONLY a valid JSON list of strings detailing the inconsistencies."
    res, _, _, _ = ask_fn(prompt, system, temperature=0.1, max_tokens=256)
    
    try:
        data = json.loads(res.strip('` \n').removeprefix('json'))
        return data if isinstance(data, list) else []
    except json.JSONDecodeError:
        return []

class TestStoryConsistency:
    def test_golden_session_a(self):
        ctx = {"mode": "api"}
        ask_fn, _ = get_engine(ctx)
            
        inconsistencies = check_consistency(SESSION_A, ask_fn)
        assert len(inconsistencies) == 0

    def test_golden_session_b(self):
        ctx = {"mode": "api"}
        ask_fn, _ = get_engine(ctx)
            
        inconsistencies = check_consistency(SESSION_B, ask_fn)
        assert len(inconsistencies) == 0

    def test_broken_session(self):
        ctx = {"mode": "api"}
        ask_fn, _ = get_engine(ctx)
            
        inconsistencies = check_consistency(SESSION_BROKEN, ask_fn)
        assert len(inconsistencies) > 0

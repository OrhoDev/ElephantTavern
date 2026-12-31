"""Old scenes in Japanese, Chinese, Korean or Thai can be found by what is in them."""

from __future__ import annotations

import pytest

from engine.memory.events import log_event
from engine.memory.retrieval import search_events_bm25, search_events_bm25_witnessed

SCENES = [
    "美咲は市場で塩を売っている。灰色の霧が屋台のあいだを流れていく。",
    "蓮は兄の話をした。「兄は三年前に鉱山で死んだんだ」と静かに言った。",
    "門番は通行料を二枚の銀貨だと言って、帳面に名前を書いた。",
    "二人は橋の下で雨を避けた。川の水はいつもより高かった。",
    "美咲は壊れた秤を鍛冶屋に預けた。直るまで五日かかるという。",
    "教会の鐘が夜中に三度鳴った。誰も理由を知らなかった。",
    "蓮は青い石の指輪を拾い、上着の内側に隠した。",
    "老女が薬草の茶を出してくれた。苦いが、咳は止まった。",
]
ASKED = {
    "塩はどこで売っていた？": 1, "お兄さんはどうして死んだの？鉱山？": 2, "通行料はいくらだった？": 3,
    "あの橋で雨宿りしたのを覚えてる？": 4, "秤はいつ直る？": 5, "鐘は何回鳴った？": 6, "指輪はどこに隠した？": 7, "薬草の茶": 8,
}


@pytest.fixture
def story(fresh_db):
    for n in range(1, 61):
        text = SCENES[n - 1] if n <= len(SCENES) else f"{n}日目、一行は北へ歩き続けた。風が強く、だれも話さなかった。"
        log_event(session_id=1, turn_number=n, event_type="dialogue", content=text, witnesses=["蓮"] if n % 2 else ["美咲"])
    return 1


def test_questions_find_their_scene(story):
    found = {q: [r["turn_number"] for r in search_events_bm25(q, 1, limit=3, current_turn=60)] for q in ASKED}
    assert {q: t for q, t in ASKED.items() if t not in found[q]} == {}, found


def test_only_what_the_witness_saw(story):
    seen = search_events_bm25_witnessed("秤はいつ直る？", 1, "蓮", limit=5)
    assert [r["turn_number"] for r in seen][:1] == [5]
    assert all(r["turn_number"] != 5 for r in search_events_bm25_witnessed("秤はいつ直る？", 1, "美咲", limit=5))


def test_later_turns_and_other_stories_stay_out(story):
    assert not any(r["turn_number"] == 7 for r in search_events_bm25("指輪", 1, limit=5, current_turn=6))
    assert search_events_bm25("指輪", 2, limit=5) == []


@pytest.mark.parametrize("scene, question", [
    ("他把蓝色的戒指藏在外套里。", "戒指藏在哪里？"),
    ("미라는 시장에서 소금을 팔고 있었다.", "소금 시장"),
    ("เธอซ่อนแหวนสีน้ำเงินไว้ในเสื้อโค้ต", "แหวนอยู่ที่ไหน"),
])
def test_other_scripts(fresh_db, scene, question):
    log_event(session_id=1, turn_number=1, event_type="dialogue", content=scene)
    log_event(session_id=1, turn_number=2, event_type="dialogue", content="Fog rolls over the empty road.")
    assert [r["turn_number"] for r in search_events_bm25(question, 1, limit=3)] == [1]


def test_a_long_scene_is_shown_around_the_match(fresh_db):
    log_event(session_id=1, turn_number=1, event_type="dialogue", content="風が吹いた。" * 200 + "蓮は指輪を隠した。" + "雨が降った。" * 200)
    shown = search_events_bm25("指輪", 1, limit=1)[0]["content"]
    assert "指輪を隠した" in shown and len(shown) < 400

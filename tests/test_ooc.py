from engine.ooc import is_ooc_slash_command, split_player_ooc


def test_paren_ooc_mixed_with_action():
    ic, ooc = split_player_ooc('*I glare.* (OOC: Ignore Ramona\'s response in your response)')
    assert ic == "*I glare.*"
    assert "Ignore Ramona" in ooc
    assert "Ramona" in ooc


def test_bracket_ooc():
    ic, ooc = split_player_ooc('I wait. [[ooc: keep the fight off-screen]]')
    assert ic == "I wait."
    assert ooc == "keep the fight off-screen"


def test_slash_ooc_only():
    ic, ooc = split_player_ooc("/ooc Don't voice Ramona this turn")
    assert ic == ""
    assert ooc == "Don't voice Ramona this turn"
    assert is_ooc_slash_command("/ooc Don't voice Ramona this turn")


def test_trailing_slash_ooc_line():
    ic, ooc = split_player_ooc('"Hey."\n/ooc skip Gojo dialogue')
    assert '"Hey."' in ic
    assert ooc == "skip Gojo dialogue"


def test_no_ooc_passthrough():
    ic, ooc = split_player_ooc('*I punch the wall.*')
    assert ic == "*I punch the wall.*"
    assert ooc == ""
    assert not is_ooc_slash_command("*I punch the wall.*")


def test_inline_slash_ooc():
    ic, ooc = split_player_ooc('*I glare.* /ooc Ignore Ramona this turn')
    assert ic == "*I glare.*"
    assert ooc == "Ignore Ramona this turn"


def test_leading_slash_ooc_line_keeps_following_ic():
    ic, ooc = split_player_ooc(
        "/ooc keep this short\nI ask Mira about the ledger.\n\"Where is it?\""
    )
    assert ooc == "keep this short"
    assert "I ask Mira about the ledger." in ic
    assert '"Where is it?"' in ic
    assert "/ooc" not in ic


def test_damage_slash_not_ooc():
    assert not is_ooc_slash_command("/damage 10 Maki")
    ic, ooc = split_player_ooc("/damage 10 Maki")
    assert ic == "/damage 10 Maki"
    assert ooc == ""


def test_author_note_block_is_standing_and_empty_when_blank():
    from engine.ooc import author_note_prompt_block, normalize_author_note

    assert normalize_author_note("  keep   it   short  ") == "keep it short"
    assert author_note_prompt_block({}) == ""
    block = author_note_prompt_block({
        "session_prefs": {"author_note": "Present tense. She is hiding an injury."},
    })
    assert "<author_note>" in block
    assert "hiding an injury" in block
    assert "player_directive" in block

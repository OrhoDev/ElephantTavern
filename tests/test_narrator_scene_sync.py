"""Place commit helpers — safety-net prose inference is retired."""

from engine.location import extractions_committed_location


def test_extractions_committed_location_detects_attribute():
    rows = [
        {
            "type": "attribute",
            "attribute": "location.current",
            "committed": True,
        }
    ]
    assert extractions_committed_location(rows) is True
    assert extractions_committed_location([]) is False

"""Library bulk-import helpers for techniques, items, and status effects."""

import os

from engine.library_ops import (
    delete_technique,
    import_items_entries,
    import_status_entries,
    import_techniques_entries,
)


def test_import_techniques_object_and_array():
    suffix = os.urandom(4).hex()
    tid_a = f"import-a-{suffix}"
    tid_b = f"import-b-{suffix}"
    try:
        out = import_techniques_entries({
            tid_a: {"name": f"A {suffix}", "description": "one"},
        })
        assert tid_a in out["imported"]

        out2 = import_techniques_entries([
            {"id": tid_b, "name": f"B {suffix}", "tags": ["test"]},
        ])
        assert tid_b in out2["imported"]

        out3 = import_techniques_entries({tid_a: {"name": "dup"}}, skip_existing=True)
        assert tid_a in out3["skipped"]
    finally:
        for tid in (tid_a, tid_b):
            try:
                delete_technique(tid, force=True)
            except KeyError:
                pass


def test_import_items_skip_existing():
    suffix = os.urandom(4).hex()
    tid = f"import-item-{suffix}"
    try:
        from engine.library_ops import create_item

        create_item({"id": tid, "name": f"Item {suffix}"})
        out = import_items_entries({tid: {"name": "Replacement", "slot": "gear"}}, skip_existing=True)
        assert out["imported"] == []
        assert tid in out["skipped"]
    finally:
        try:
            from engine.library_ops import delete_item

            delete_item(tid, force=True)
        except KeyError:
            pass


def test_import_status_entries_with_mechanics():
    suffix = os.urandom(4).hex()
    sid = f"import-status-{suffix}"
    try:
        from engine.library_ops import get_status_effect

        out = import_status_entries({
            sid: {
                "name": f"Dazed {suffix}",
                "description": "Cannot act clearly.",
                "tags": ["control"],
                "mechanics": {
                    "block_techniques": True,
                    "duration_default": 2,
                    "auto_expire": True,
                },
            },
        })
        assert sid in out["imported"]
        entry = get_status_effect(sid)
        assert entry is not None
        assert entry["mechanics"]["block_techniques"]
        out2 = import_status_entries({sid: {"name": "dup"}}, skip_existing=True)
        assert sid in out2["skipped"]
    finally:
        try:
            from engine.library_ops import delete_status_effect

            delete_status_effect(sid)
        except KeyError:
            pass

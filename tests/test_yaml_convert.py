"""Studio YAML/JSON convert helpers."""

import json

from fastapi.testclient import TestClient

from api import app

client = TestClient(app)


def test_yaml_to_json_accepts_json_object():
    payload = {"yaml_string": json.dumps({"name": "Maki", "personality": "Blunt."})}
    r = client.post("/api/convert/yaml-to-json", json=payload)
    assert r.status_code == 200
    assert r.json()["json_data"]["name"] == "Maki"


def test_json_to_yaml_roundtrip():
    obj = {"name": "Test", "tags": ["npc"]}
    r = client.post("/api/convert/json-to-yaml", json={"json_data": obj})
    assert r.status_code == 200
    yaml_text = r.json()["yaml_string"]
    r2 = client.post("/api/convert/yaml-to-json", json={"yaml_string": yaml_text})
    assert r2.status_code == 200
    assert r2.json()["json_data"]["name"] == "Test"

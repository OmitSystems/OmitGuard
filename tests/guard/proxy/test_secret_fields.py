import json

import pytest

from omit_guard import api
from omit_guard.proxy import scrub

from .conftest import msg


@pytest.fixture(autouse=True)
def _real_redactor(guard_env):
    api.set_redactor(None)


def clean(result, key="secret-fields"):
    return scrub(msg(id=1, result=result), session_key=key, listed_tools=set())


def test_value_under_a_secret_field_is_hidden_whole():
    out = clean({"rows": [{"user": "colmh", "password": "winter time", "pin": 1, "db_password": 12345678}]})
    row = out["result"]["rows"][0]
    assert row["password"].startswith("<SECRET_") and row["db_password"].startswith("<SECRET_")
    assert row["user"] == "colmh" and row["pin"] == 1


def test_name_beside_value_and_lists():
    out = json.dumps(clean({"env": [{"name": "DB_PASSWORD", "value": "winter"}, {"Name": "DB_PASSWORD", "Value": "winter"}], "passwords": 1, "secret": ["summer"]}))
    assert "winter" not in out and "summer" not in out


def test_json_inside_a_text_part():
    out = json.dumps(clean({"content": [{"type": "text", "text": json.dumps({"password": "winter"})}]}))
    assert "winter" not in out


def test_protocol_and_schema_values_stay():
    assert clean({"password": {"type": "string"}, "max_tokens": 4096, "token": "string"})["result"] == {
        "password": {"type": "string"}, "max_tokens": 4096, "token": "string"}
    note = msg(method="notifications/progress", params={"progressToken": "a1b2c3d4e5f6a7b8c9d0", "progress": 1})
    assert scrub(note, session_key="k", listed_tools=set())["params"]["progressToken"] == "a1b2c3d4e5f6a7b8c9d0"


def test_equal_values_elsewhere_stay_as_they_were():
    rows = {"password": "user1", "user1": "x", "total": 12345, "db_password": 12345, "must_change_password": 0, "count": 0}
    out = clean(rows)["result"]
    assert out["password"].startswith("<SECRET_") and out["db_password"].startswith("<SECRET_")
    assert (out["user1"], out["total"], out["must_change_password"], out["count"]) == ("x", 12345, 0, 0)

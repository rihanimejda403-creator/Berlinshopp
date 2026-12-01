import dataclasses
from pathlib import Path

import pytest

from berlin_nights.config import load_settings
from berlin_nights.db import Database


@pytest.fixture
def settings(monkeypatch, tmp_path):
    for key in ("POSTER_BOT_TOKEN", "GATEKEEPER_BOT_TOKEN", "CHANNEL_ID", "MARKET_CHAT_ID",
                "ADMIN_IDS", "ADMIN_CHAT_ID", "AUTO_APPROVE", "DRY_RUN", "REQUIRE_SELFIE"):
        monkeypatch.delenv(key, raising=False)
    s = load_settings(tmp_path / "missing.env")
    return dataclasses.replace(
        s, poster_token="1:test", gatekeeper_token="2:test", channel_id=-1001,
        market_chat_id=-1002, admin_ids=frozenset({111}), admin_chat_id=None,
        gatekeeper_username="test_gate_bot", channel_signature="Berlin Nights",
        db_path=tmp_path / "t.db")


@pytest.fixture
def db(tmp_path):
    d = Database(tmp_path / "t.db")
    yield d
    d.close()


@pytest.fixture
def fixtures():
    return Path(__file__).parent / "fixtures"

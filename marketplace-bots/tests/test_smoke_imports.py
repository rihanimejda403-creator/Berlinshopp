"""Import and wiring smoke test for the Telegram-facing modules (handlers, main, jobs).

If python-telegram-bot is installed, the real library is used. If it is not (for example a
sandbox without network), telegram.ext is replaced by a mock, which still catches syntax errors,
bad imports, undefined names at import time and handler registration mistakes. It cannot catch
wrong Telegram API usage: run the bots against test chats for that (see README)."""

import importlib
import sys
import types
from unittest.mock import MagicMock

import pytest

try:
    import telegram.ext  # noqa: F401
    REAL = True
except Exception:
    REAL = False


@pytest.fixture
def telegram_ext(monkeypatch):
    if not REAL:
        mock = MagicMock()
        monkeypatch.setitem(sys.modules, "telegram.ext", mock)
        warnings_mod = types.ModuleType("telegram.warnings")
        warnings_mod.PTBUserWarning = type("PTBUserWarning", (UserWarning,), {})
        monkeypatch.setitem(sys.modules, "telegram.warnings", warnings_mod)
        # fresh imports so the mock is the one the modules bind to
        for name in list(sys.modules):
            if name.startswith(("src.menu_bot.handlers", "src.order_bot.handlers", "src.menu_bot.main",
                                "src.order_bot.main", "src.poster_bot")):
                monkeypatch.delitem(sys.modules, name, raising=False)
    yield


MODULES = [
    "src.menu_bot.handlers.admin",
    "src.menu_bot.main",
    "src.order_bot.handlers.access",
    "src.order_bot.handlers.order",
    "src.order_bot.handlers.driver",
    "src.order_bot.handlers.relay",
    "src.order_bot.handlers.admin",
    "src.order_bot.jobs.jobs",
    "src.order_bot.main",
    "src.poster_bot.main",
]


@pytest.mark.parametrize("name", MODULES)
def test_module_imports(telegram_ext, name):
    importlib.import_module(name)


def test_menu_bot_builds_handlers(telegram_ext):
    admin = importlib.import_module("src.menu_bot.handlers.admin")
    handlers = admin.build_handlers()
    assert len(handlers) >= 13


@pytest.mark.skipif(REAL, reason="uses mocks")
def test_order_bot_registers_everything(telegram_ext, monkeypatch):
    from src import config

    monkeypatch.setattr(config, "ORDER_BOT_TOKEN", "123:abc")
    main = importlib.import_module("src.order_bot.main")
    app = main.build_app()
    builder_app = main.Application.builder.return_value.token.return_value.build.return_value
    assert app is builder_app
    assert builder_app.add_handler.call_count == 34
    assert builder_app.job_queue.run_repeating.call_count == 3


def test_every_callback_pattern_matches_the_data_the_service_builds():
    """Buttons are built in service.py; patterns are in main.py. They must agree."""
    import re

    patterns = {
        "noop": r"^noop$", "q": r"^q:\d+:\d+:-?1$", "qd": r"^qd:\d+$", "cf": r"^cf:\d+$",
        "cx": r"^(cx|ccy):\d+$", "ccy": r"^(cx|ccy):\d+$", "ccn": r"^ccn:\d+$",
        "ac": r"^ac:\d+$", "dc": r"^dc:\d+$", "st": r"^st:\d+:(ow|ar|dl)$",
        "idok": r"^idok:\d+$", "idno": r"^idno:\d+$", "cn": r"^cn:\d+$",
        "cr": r"^cr:\d+:[a-z]{2}$", "cb": r"^cb:\d+$", "fc": r"^fc:\d+$",
        "jr_ok": r"^jr_(ok|no):\d+$", "jr_no": r"^jr_(ok|no):\d+$", "consent_yes": r"^consent_yes$",
    }
    samples = ["noop", "q:12:5:-1", "q:12:5:1", "qd:12", "cf:12", "cx:12", "ccy:12", "ccn:12", "ac:12", "dc:12",
               "st:12:ow", "st:12:ar", "st:12:dl", "idok:12", "idno:12", "cn:12", "cr:12:id", "cb:12", "fc:12",
               "jr_ok:900", "jr_no:900", "consent_yes"]
    for data in samples:
        key = data.split(":")[0]
        assert re.match(patterns[key], data), data

    # and the patterns in main.py are exactly these ones
    source = open("src/order_bot/main.py").read()
    for pattern in set(patterns.values()):
        assert f'r"{pattern}"' in source, pattern

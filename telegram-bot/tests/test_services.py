"""БД, конфиг кнопок, тексты карточек, классификация ошибок."""

from datetime import datetime, timezone
from zoneinfo import ZoneInfo

import pytest
from aiogram.exceptions import TelegramBadRequest
from aiogram.methods import DeleteMessage

from bot.db import STATUS_BANNED, STATUS_PENDING, Incident
from bot.services.buttons import ButtonsConfigError, ButtonsProvider, parse_buttons
from bot.services.telegram_safe import ErrorKind, classify
from bot.texts import message_link, render_card, truncate

# ---------------------------------------------------------------- БД


async def test_claim_post_once(db) -> None:
    assert await db.claim_post("post:1:1", -100, 5) is True
    assert await db.claim_post("post:1:1", -100, 5) is False
    await db.release_post("post:1:1")
    assert await db.claim_post("post:1:1", -100, 5) is True


async def _new_incident(db, **kw) -> int:
    data = dict(
        chat_id=-1001, message_id=1, user_id=2, username="u", full_name="U", detector="keyword",
        rule_name="18+", severity="high", matched_fragment="18+", matched_in="x", message_text="18+",
        message_link=None, is_edited=False, auto_deleted=False,
    )
    data.update(kw)
    return await db.create_incident(**data)


async def test_incident_claim_is_exclusive(db) -> None:
    iid = await _new_incident(db)
    assert await db.claim_incident(iid) is True
    assert await db.claim_incident(iid) is False  # второй админ одновременно
    await db.release_incident(iid)
    assert (await db.get_incident(iid)).status == STATUS_PENDING


async def test_resolve_and_stats(db) -> None:
    a = await _new_incident(db, message_id=1)
    await _new_incident(db, message_id=2, auto_deleted=True)
    await db.claim_incident(a)
    await db.resolve_incident(a, status=STATUS_BANNED, admin_id=9, admin_name="Админ")
    day, week = await db.stats()
    assert (day.total, day.banned, day.auto_deleted, day.pending) == (2, 1, 1, 1)
    assert week.total == 2
    assert await db.incident_exists(-1001, 1, "18+")
    assert not await db.incident_exists(-1001, 1, "другое")


async def test_processing_reset_on_restart(tmp_path) -> None:
    from bot.db import Database

    d = Database(tmp_path / "x.db")
    await d.connect()
    iid = await _new_incident(d)
    await d.claim_incident(iid)
    await d.close()
    await d.connect()
    assert (await d.get_incident(iid)).status == STATUS_PENDING
    await d.close()


# ---------------------------------------------------------------- кнопки


def test_parse_buttons_rows() -> None:
    cfg = parse_buttons(
        {
            "title": "Ссылки",
            "rows": [
                [{"text": "A", "url": "https://a"}, {"text": "B", "url": "tg://resolve?domain=x"}],
                {"text": "C", "url": "https://c"},  # ряд из одной кнопки без вложенного списка
            ],
        }
    )
    kb = cfg.keyboard()
    assert [[b.text for b in row] for row in kb.inline_keyboard] == [["A", "B"], ["C"]]


@pytest.mark.parametrize(
    "data",
    [
        {"rows": [[{"text": "A", "url": "ftp://x"}]]},
        {"rows": [[{"text": "", "url": "https://x"}]]},
        {"rows": "nope"},
        {"rows": [], "image": "missing.png"},
    ],
)
def test_parse_buttons_errors(data, tmp_path) -> None:
    with pytest.raises(ButtonsConfigError):
        parse_buttons(data, base_dir=tmp_path)


def test_buttons_provider_falls_back_to_last_good(tmp_path) -> None:
    p = tmp_path / "buttons.yaml"
    p.write_text('title: "T"\nrows:\n  - - text: "A"\n      url: "https://a"\n', encoding="utf-8")
    provider = ButtonsProvider(p)
    cfg, err = provider.get()
    assert err is None and cfg.title == "T"
    p.write_text("rows: [", encoding="utf-8")
    cfg2, err2 = provider.get()
    assert err2 and cfg2 is cfg
    # правка применяется без перезапуска
    p.write_text('title: "Новое"\nrows:\n  - - text: "A"\n      url: "https://a"\n', encoding="utf-8")
    assert provider.get()[0].title == "Новое"


def test_default_buttons_yaml_is_valid() -> None:
    from pathlib import Path

    provider = ButtonsProvider(Path(__file__).resolve().parent.parent / "config" / "buttons.yaml")
    cfg, err = provider.get()
    assert err is None and cfg.rows


# ---------------------------------------------------------------- тексты


def test_message_link() -> None:
    assert message_link(-1002222222222, 15) == "https://t.me/c/2222222222/15"
    assert message_link(-1002222222222, 15, "mygroup") == "https://t.me/mygroup/15"


def test_truncate() -> None:
    assert truncate("a" * 600) == "a" * 499 + "…"
    assert truncate("short") == "short"


def test_card_escapes_html() -> None:
    inc = Incident(
        id=1, created_at=datetime(2026, 1, 1, tzinfo=timezone.utc), chat_id=-1001, message_id=1, user_id=5,
        username="evil", full_name="<b>Хакер</b>", detector="keyword", rule_name="18+", severity="high",
        matched_fragment="18+", matched_in="исходный текст", message_text="<script>x</script> 18+" + "a" * 600,
        message_link="https://t.me/c/1/1", is_edited=False, auto_deleted=False, card_chat_id=None,
        card_message_id=None, status="pending", resolved_by_id=None, resolved_by_name=None, resolved_at=None,
        resolution_note=None,
    )
    text = render_card(inc, ZoneInfo("UTC"))
    assert "<script>" not in text and "&lt;script&gt;" in text
    assert "&lt;b&gt;Хакер&lt;/b&gt;" in text
    assert "@evil" in text and "<code>5</code>" in text


# ---------------------------------------------------------------- ошибки Telegram


@pytest.mark.parametrize(
    ("message", "kind"),
    [
        ("Bad Request: message to delete not found", ErrorKind.MESSAGE_GONE),
        ("Bad Request: not enough rights to restrict/unrestrict chat member", ErrorKind.NO_RIGHTS),
        ("Bad Request: need administrator rights in the channel chat", ErrorKind.NO_RIGHTS),
        ("Bad Request: user is an administrator of the chat", ErrorKind.TARGET_IS_ADMIN),
        ("Bad Request: chat not found", ErrorKind.CHAT_UNAVAILABLE),
        ("Bad Request: message is not modified", ErrorKind.NOT_MODIFIED),
    ],
)
def test_classify(message: str, kind: ErrorKind) -> None:
    exc = TelegramBadRequest(method=DeleteMessage(chat_id=1, message_id=1), message=message)
    assert classify(exc) is kind

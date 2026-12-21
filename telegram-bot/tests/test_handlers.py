"""Сквозные тесты обработчиков на фейковом Telegram API."""

from aiogram.methods import (
    AnswerCallbackQuery,
    BanChatMember,
    DeleteMessage,
    EditMessageText,
    SendMessage,
    SendPhoto,
)

from bot.db import STATUS_BANNED, STATUS_DELETED, STATUS_IGNORED, STATUS_PENDING
from bot.services.cards import Action, ModAction
from tests.conftest import ADMIN_CHAT, ADMIN_USER, CHANNEL, DISCUSSION, OWNER_USER, SPAMMER


def cards(h):
    return [m for m in h.session.of(SendMessage) if m.chat_id == ADMIN_CHAT and "Нарушение" in m.text]


def answers(h):
    return h.session.of(AnswerCallbackQuery)


# ---------------------------------------------------------------- модерация


async def test_violation_sends_card(harness) -> None:
    await harness.send("заходи, тут 1 8 + видео")
    [card] = cards(harness)
    assert "18+" in card.text
    assert "vasya" in card.text and str(SPAMMER) in card.text
    assert "https://t.me/c/2222222222/" in card.text
    texts = [b.text for row in card.reply_markup.inline_keyboard for b in row]
    assert texts == ["🔨 Забанить", "🗑 Удалить сообщение", "✅ Игнорировать"]
    # auto_delete у стартового правила выключен
    assert harness.session.of(DeleteMessage) == []


async def test_caption_is_checked(harness) -> None:
    await harness.send(None, caption="фото 18➕", photo=[{"file_id": "x", "file_unique_id": "y", "width": 1, "height": 1}])
    assert len(cards(harness)) == 1


async def test_clean_message_no_card(harness) -> None:
    await harness.send("встречаемся в 18:00")
    assert cards(harness) == []


async def test_admin_messages_skipped(harness) -> None:
    await harness.send("18+", user_id=ADMIN_USER)
    await harness.send("18+", user_id=OWNER_USER)
    assert cards(harness) == []


async def test_sender_chat_and_auto_forward_skipped(harness) -> None:
    await harness.send("18+", sender_chat={"id": CHANNEL, "type": "channel", "title": "Канал"})
    await harness.send(
        "18+ пост из канала",
        is_automatic_forward=True,
        sender_chat={"id": CHANNEL, "type": "channel", "title": "Канал"},
        forward_origin={"type": "channel", "chat": {"id": CHANNEL, "type": "channel", "title": "Канал"}, "message_id": 5, "date": 1},
    )
    assert cards(harness) == []


async def test_other_chats_not_moderated(harness) -> None:
    await harness.send("18+", chat_id=-1009999999999)
    assert cards(harness) == []


async def test_edited_message_checked_once(harness) -> None:
    msg = harness.message("привет", message_id=77)
    await harness.feed(message=msg)
    assert cards(harness) == []
    msg["text"] = "привет 18+"
    msg["edit_date"] = msg["date"] + 5
    await harness.feed(edited_message=msg)
    assert len(cards(harness)) == 1
    assert "отредактировано" in cards(harness)[0].text
    # повторное редактирование того же сообщения — без второй карточки
    msg["text"] = "привет 18+ ещё раз"
    await harness.feed(edited_message=msg)
    assert len(cards(harness)) == 1


async def test_auto_delete_rule(harness, keyword_detector) -> None:
    from bot.detectors.rules import parse_rules

    keyword_detector._rules = parse_rules({"rules": [{"name": "spam", "patterns": ["казино"], "auto_delete": True}]})
    await harness.send("лучшее КАЗИНО")
    [deleted] = harness.session.of(DeleteMessage)
    assert deleted.chat_id == DISCUSSION
    [card] = cards(harness)
    texts = [b.text for row in card.reply_markup.inline_keyboard for b in row]
    assert "🗑 Удалить сообщение" not in texts  # уже удалено
    assert "удалено автоматически" in card.text
    # бан не выполняется автоматически
    assert harness.session.of(BanChatMember) == []


async def test_command_cannot_bypass_moderation(harness) -> None:
    await harness.send("/id 18+ заходи")
    assert len(cards(harness)) == 1
    # и сама команда тоже отработала
    assert any("ID этого чата" in m.text for m in harness.session.of(SendMessage))


# ---------------------------------------------------------------- кнопки карточки


async def _incident(harness) -> int:
    await harness.send("18+ тут")
    return 1


async def test_non_admin_cannot_press(harness) -> None:
    iid = await _incident(harness)
    await harness.press(ModAction(action=Action.BAN, incident_id=iid).pack(), user_id=555)
    [ans] = answers(harness)
    assert ans.text == "Только для админов" and ans.show_alert
    assert harness.session.of(BanChatMember) == []
    assert (await harness.db.get_incident(iid)).status == STATUS_PENDING


async def test_ban_flow_and_repeat_press(harness) -> None:
    iid = await _incident(harness)
    await harness.press(ModAction(action=Action.BAN, incident_id=iid).pack())
    [ban] = harness.session.of(BanChatMember)
    assert ban.chat_id == DISCUSSION and ban.user_id == SPAMMER
    assert len(harness.session.of(DeleteMessage)) == 1
    inc = await harness.db.get_incident(iid)
    assert inc.status == STATUS_BANNED and inc.resolved_by_id == ADMIN_USER
    [edit] = harness.session.of(EditMessageText)
    assert edit.reply_markup is None and "забанен" in edit.text

    # повторное нажатие (любой кнопки) ничего не делает
    await harness.press(ModAction(action=Action.DELETE, incident_id=iid).pack())
    assert len(harness.session.of(BanChatMember)) == 1
    assert len(harness.session.of(DeleteMessage)) == 1
    assert "Уже обработано" in answers(harness)[-1].text


async def test_delete_flow_message_already_gone(harness) -> None:
    iid = await _incident(harness)
    harness.session.fail[DeleteMessage] = "Bad Request: message to delete not found"
    await harness.press(ModAction(action=Action.DELETE, incident_id=iid).pack())
    inc = await harness.db.get_incident(iid)
    assert inc.status == STATUS_DELETED
    assert "уже было удалено" in inc.resolution_note


async def test_delete_without_rights_keeps_card_active(harness) -> None:
    iid = await _incident(harness)
    harness.session.fail[DeleteMessage] = "Bad Request: message can't be deleted"
    await harness.press(ModAction(action=Action.DELETE, incident_id=iid).pack())
    assert (await harness.db.get_incident(iid)).status == STATUS_PENDING
    assert answers(harness)[-1].show_alert
    # админов предупредили в чате модерации
    assert any("Инцидент #1" in m.text for m in harness.session.of(SendMessage) if m.chat_id == ADMIN_CHAT)


async def test_ignore_flow(harness) -> None:
    iid = await _incident(harness)
    await harness.press(ModAction(action=Action.IGNORE, incident_id=iid).pack())
    assert (await harness.db.get_incident(iid)).status == STATUS_IGNORED
    assert harness.session.of(BanChatMember) == []
    assert "Проигнорировано" in harness.session.of(EditMessageText)[-1].text


async def test_cannot_ban_admin(harness) -> None:
    iid = await _incident(harness)
    harness.session.admins.add(SPAMMER)  # пользователь стал админом после нарушения
    await harness.press(ModAction(action=Action.BAN, incident_id=iid).pack())
    assert harness.session.of(BanChatMember) == []
    assert "банить нельзя" in answers(harness)[-1].text
    assert (await harness.db.get_incident(iid)).status == STATUS_PENDING


async def test_ban_target_admin_error_from_telegram(harness) -> None:
    iid = await _incident(harness)
    harness.session.fail[BanChatMember] = "Bad Request: user is an administrator of the chat"
    await harness.press(ModAction(action=Action.BAN, incident_id=iid).pack())
    assert "банить нельзя" in answers(harness)[-1].text
    assert (await harness.db.get_incident(iid)).status == STATUS_PENDING


# ---------------------------------------------------------------- кнопки под постами


def _auto_forward(harness, post_id: int, **extra):
    return harness.message(
        "Новый пост",
        is_automatic_forward=True,
        sender_chat={"id": CHANNEL, "type": "channel", "title": "Канал"},
        forward_origin={"type": "channel", "chat": {"id": CHANNEL, "type": "channel", "title": "Канал"}, "message_id": post_id, "date": 1},
        **extra,
    )


def _post_replies(harness):
    return [m for m in harness.session.of(SendMessage) if m.chat_id == DISCUSSION]


async def test_buttons_under_post_once(harness) -> None:
    msg = _auto_forward(harness, 10)
    await harness.feed(message=msg)
    await harness.feed(message=msg)  # тот же пост повторно
    [reply] = _post_replies(harness)
    assert reply.text == "Важные ссылки 👇"
    assert reply.reply_parameters.message_id == msg["message_id"]
    assert reply.reply_markup.inline_keyboard[0][0].url.startswith("https://")


async def test_album_gets_single_reply(harness) -> None:
    for i in range(3):
        await harness.feed(message=_auto_forward(harness, 20 + i, media_group_id="album1"))
    assert len(_post_replies(harness)) == 1


async def test_post_with_image(harness, tmp_path, settings) -> None:
    from bot.services.buttons import ButtonsProvider

    (tmp_path / "banner.png").write_bytes(b"\x89PNG fake")
    cfg = tmp_path / "buttons.yaml"
    cfg.write_text(
        'title: "Ссылки"\nimage: "banner.png"\nrows:\n  - - text: "Правила"\n      url: "https://example.com"\n',
        encoding="utf-8",
    )
    harness.dp["buttons"] = ButtonsProvider(cfg)
    await harness.feed(message=_auto_forward(harness, 30))
    [photo] = harness.session.of(SendPhoto)
    assert photo.caption == "Ссылки" and photo.chat_id == DISCUSSION
    assert _post_replies(harness) == []


async def test_post_image_failure_falls_back_to_text(harness, tmp_path) -> None:
    from bot.services.buttons import ButtonsProvider

    cfg = tmp_path / "buttons.yaml"
    cfg.write_text(
        'title: "Ссылки"\nimage: "https://example.com/x.jpg"\nrows:\n  - - text: "A"\n      url: "https://a.b"\n',
        encoding="utf-8",
    )
    harness.dp["buttons"] = ButtonsProvider(cfg)
    harness.session.fail[SendPhoto] = "Bad Request: wrong file identifier/HTTP URL specified"
    await harness.feed(message=_auto_forward(harness, 31))
    assert [m.text for m in _post_replies(harness)] == ["Ссылки"]


# ---------------------------------------------------------------- команды


async def test_id_command_everywhere(harness) -> None:
    await harness.send("/id", chat_id=555, chat_type="private", user_id=555)
    assert "<code>555</code>" in harness.session.of(SendMessage)[-1].text


async def test_admin_commands_permissions(harness) -> None:
    # обычный пользователь в личке
    await harness.send("/stats", chat_id=555, chat_type="private", user_id=555)
    assert harness.session.of(SendMessage)[-1].text == "Только для админов"
    # админ в группе обсуждения — подсказка, где работает команда
    await harness.send("/stats", user_id=ADMIN_USER)
    assert "Модерация" in harness.session.of(SendMessage)[-1].text
    # обычный пользователь в группе обсуждения — тишина
    before = len(harness.session.of(SendMessage))
    await harness.send("/stats", user_id=SPAMMER)
    assert len(harness.session.of(SendMessage)) == before


async def test_stats_and_test_commands(harness) -> None:
    await harness.send("18+")
    await harness.press(ModAction(action=Action.IGNORE, incident_id=1).pack())
    await harness.send("/stats", chat_id=ADMIN_CHAT, user_id=ADMIN_USER)
    stats = harness.session.of(SendMessage)[-1].text
    assert "За сутки" in stats and "Срабатываний: 1" in stats and "проигнорировано: 1" in stats

    sent_before = len(cards(harness))
    await harness.send("/test 1 8 плюс", chat_id=ADMIN_CHAT, user_id=ADMIN_USER)
    out = harness.session.of(SendMessage)[-1].text
    assert "18+" in out and "Сработало правил: 1" in out
    assert len(cards(harness)) == sent_before  # /test карточек не шлёт


async def test_reload_rules_command(harness) -> None:
    await harness.send("/reload_rules", chat_id=ADMIN_CHAT, user_id=ADMIN_USER)
    assert "Загружено: <b>1</b>" in harness.session.of(SendMessage)[-1].text


async def test_help_command(harness) -> None:
    from bot.texts import ADMIN_HELP_TEXT, USER_HELP_TEXT

    await harness.send("/help", chat_id=ADMIN_CHAT, user_id=ADMIN_USER)
    assert harness.session.of(SendMessage)[-1].text == ADMIN_HELP_TEXT
    await harness.send("/instructions", chat_id=ADMIN_USER, chat_type="private", user_id=ADMIN_USER)
    assert harness.session.of(SendMessage)[-1].text == ADMIN_HELP_TEXT
    await harness.send("/help", chat_id=555, chat_type="private", user_id=555)
    assert harness.session.of(SendMessage)[-1].text == USER_HELP_TEXT
    # обычный участник в группе обсуждения — бот молчит
    before = len(harness.session.of(SendMessage))
    await harness.send("/help", user_id=SPAMMER)
    assert len(harness.session.of(SendMessage)) == before

"""Тексты бота и рендер карточек нарушений (HTML)."""

from __future__ import annotations

from datetime import datetime
from html import escape
from zoneinfo import ZoneInfo

from bot.config import BOT_NAME
from bot.db import (
    STATUS_BANNED,
    STATUS_DELETED,
    STATUS_IGNORED,
    STATUS_PENDING,
    STATUS_PROCESSING,
    Incident,
    PeriodStats,
)

CARD_TEXT_LIMIT = 500

START_TEXT = (
    f"👋 Я <b>{BOT_NAME}</b> — помощник для группы обсуждения канала.\n\n"
    "• Добавляю «Важные ссылки» с кнопками под каждым новым постом.\n"
    "• Проверяю комментарии по правилам и присылаю карточки нарушений в чат «Модерация».\n"
    "• Баню и удаляю сообщения только по решению админов.\n\n"
    "Команды:\n"
    "/help — инструкция\n"
    "/id — ID этого чата и ваш ID (нужно для настройки)\n"
    "/reload_rules — перечитать правила (админы)\n"
    "/stats — статистика срабатываний (админы)\n"
    "/test &lt;текст&gt; — проверить текст по правилам (админы)"
)

USER_HELP_TEXT = (
    f"ℹ️ <b>{BOT_NAME}</b> следит за порядком в комментариях канала.\n\n"
    "• Под каждым постом бот публикует полезные ссылки.\n"
    "• Сообщения со спамом и запрещённым контентом проверяют модераторы.\n\n"
    "Вопросы по работе чата — администраторам канала."
)

ADMIN_HELP_TEXT = (
    f"📖 <b>Инструкция модератора {BOT_NAME}</b>\n\n"
    "<b>1. Карточки нарушений</b>\n"
    "Когда комментарий нарушает правило, сюда приходит карточка: автор, правило, совпавший фрагмент, "
    "текст и ссылка на сообщение. Кнопки:\n"
    "• 🔨 <b>Забанить</b> — бан в группе обсуждения + удаление сообщения;\n"
    "• 🗑 <b>Удалить сообщение</b> — только удалить;\n"
    "• ✅ <b>Игнорировать</b> — ложное срабатывание, ничего не делать.\n"
    "После нажатия кнопки исчезают, а в карточке пишется, кто и что сделал. "
    "Если у правила включено авто-удаление, сообщение уже удалено — остаётся решить, банить ли автора.\n\n"
    "<b>2. Кто модератор</b>\n"
    "Любой администратор или создатель группы обсуждения. Чтобы добавить модератора — сделайте его админом "
    "группы обсуждения (права могут быть любые) и добавьте в этот чат. Применяется в течение минуты. "
    "Админов бот не проверяет и не банит.\n\n"
    "<b>3. Команды</b> (здесь или в личке с ботом)\n"
    "/test <i>текст</i> — проверить текст по правилам, ничего не отправляя (или ответьте /test на сообщение)\n"
    "/stats — срабатывания и решения за сутки и неделю\n"
    "/reload_rules — перечитать правила после правки rules.yaml\n"
    "/id — ID чата и ваш ID\n\n"
    "<b>4. Правила</b> — файл <code>config/rules.yaml</code>\n"
    "Для каждого правила: название, паттерны (слово или <code>re:регулярка</code>), severity low/high, "
    "auto_delete, whitelist. Бот сам ловит обходы: «1 8 +», «18➕», «восемнадцать плюс», смесь латиницы "
    "и кириллицы, невидимые символы. После правки — /reload_rules, затем проверьте через /test.\n\n"
    "<b>5. Кнопки и картинка под постами</b> — файл <code>config/buttons.yaml</code>\n"
    "title — текст, rows — ряды кнопок (text + url), image — картинка (файл из config/images или ссылка). "
    "Применяется к следующему посту без перезапуска.\n\n"
    "<b>6. Если что-то не работает</b>\n"
    "При запуске бот присылает сюда отчёт самопроверки с предупреждениями. Боту в группе обсуждения нужны "
    "права «Удаление сообщений» и «Блокировка пользователей». Ошибки (нет прав, сообщение уже удалено и т.п.) "
    "бот пишет сюда и в лог."
)

ADMIN_ONLY = "Только для админов"
ADMIN_COMMAND_WRONG_CHAT = "Эта команда работает только в чате «Модерация» или в личке с ботом."

STATUS_TITLES = {
    STATUS_PENDING: "ожидает решения",
    STATUS_PROCESSING: "обрабатывается",
    STATUS_BANNED: "🔨 Пользователь забанен",
    STATUS_DELETED: "🗑 Сообщение удалено",
    STATUS_IGNORED: "✅ Проигнорировано",
}

SEVERITY_ICONS = {"high": "🔴", "low": "🟡"}


def truncate(text: str, limit: int = CARD_TEXT_LIMIT) -> str:
    text = text or ""
    return text if len(text) <= limit else text[: limit - 1].rstrip() + "…"


def user_mention(user_id: int | None, full_name: str | None) -> str:
    name = escape(full_name or "без имени")
    if user_id is None:
        return name
    return f'<a href="tg://user?id={user_id}">{name}</a>'


def message_link(chat_id: int, message_id: int, chat_username: str | None = None) -> str:
    """Ссылка на сообщение в супергруппе."""
    if chat_username:
        return f"https://t.me/{chat_username}/{message_id}"
    internal = str(chat_id)
    if internal.startswith("-100"):
        internal = internal[4:]
    else:
        internal = internal.lstrip("-")
    return f"https://t.me/c/{internal}/{message_id}"


def format_dt(dt: datetime | None, tz: ZoneInfo) -> str:
    if dt is None:
        return "—"
    return dt.astimezone(tz).strftime("%d.%m.%Y %H:%M")


def render_card(incident: Incident, tz: ZoneInfo) -> str:
    sev_icon = SEVERITY_ICONS.get(incident.severity, "⚪️")
    edited = " · ✏️ отредактировано" if incident.is_edited else ""
    author = user_mention(incident.user_id, incident.full_name)
    if incident.username:
        author += f" (@{escape(incident.username)})"
    author += f", id <code>{incident.user_id}</code>"

    lines = [
        f"🚨 <b>Нарушение #{incident.id}</b> · {sev_icon} {escape(incident.severity)}{edited}",
        "",
        f"<b>Автор:</b> {author}",
        f"<b>Правило:</b> {escape(incident.rule_name)}"
        + (f" <i>({escape(incident.detector)})</i>" if incident.detector != "keyword" else ""),
        f"<b>Совпадение:</b> <code>{escape(incident.matched_fragment or '')}</code>"
        + (f" — {escape(incident.matched_in)}" if incident.matched_in else ""),
    ]
    if incident.message_link:
        lines.append(f'<b>Сообщение:</b> <a href="{escape(incident.message_link)}">открыть</a>')
    if incident.auto_deleted:
        lines.append("<b>Авто-удаление:</b> 🗑 сообщение удалено автоматически")
    lines.append(f"<b>Время:</b> {format_dt(incident.created_at, tz)}")
    lines.append("")
    lines.append(f"<blockquote>{escape(truncate(incident.message_text or ''))}</blockquote>")

    if incident.status not in (STATUS_PENDING, STATUS_PROCESSING):
        lines.append("")
        lines.append("━━━━━━━━━━")
        by = user_mention(incident.resolved_by_id, incident.resolved_by_name)
        lines.append(f"<b>{STATUS_TITLES.get(incident.status, incident.status)}</b> — {by}, {format_dt(incident.resolved_at, tz)}")
        if incident.resolution_note:
            lines.append(f"<i>{escape(incident.resolution_note)}</i>")
    return "\n".join(lines)


def render_stats(day: PeriodStats, week: PeriodStats) -> str:
    def block(title: str, s: PeriodStats) -> str:
        return (
            f"<b>{title}</b>\n"
            f"Срабатываний: {s.total}\n"
            f"• авто-удалено: {s.auto_deleted}\n"
            f"• 🔨 банов: {s.banned}\n"
            f"• 🗑 удалений по кнопке: {s.deleted}\n"
            f"• ✅ проигнорировано: {s.ignored}\n"
            f"• ⏳ ждут решения: {s.pending}"
        )

    return "📊 <b>Статистика модерации</b>\n\n" + block("За сутки", day) + "\n\n" + block("За неделю", week)

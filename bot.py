import logging
import os
import sqlite3
from datetime import datetime, timezone

from dotenv import load_dotenv
from telegram import InlineKeyboardButton, InlineKeyboardMarkup, Message, ReplyKeyboardMarkup, Update
from telegram.ext import (
    Application,
    CallbackQueryHandler,
    CommandHandler,
    ContextTypes,
    MessageHandler,
    filters,
)

load_dotenv()

BOT_TOKEN = os.getenv("BOT_TOKEN", "").strip()
OWNER_ID_VALUE = os.getenv("OWNER_ID", "").strip()
DB_PATH = os.getenv("DB_PATH", "new_bot.sqlite3").strip()

TECH_ADMINS_VALUE = os.getenv("TECH_ADMINS", "").strip()
SCENARIO_ADMINS_VALUE = os.getenv("SCENARIO_ADMINS", "").strip()
GENERAL_ADMINS_VALUE = os.getenv("GENERAL_ADMINS", "").strip()

# Роли/должности для каждого ID (ID: "Название роли")
ROLE_MAP_VALUE = os.getenv("ROLE_MAP", "").strip()

logging.basicConfig(
    format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    level=logging.INFO,
)
logging.getLogger("httpx").setLevel(logging.WARNING)
logger = logging.getLogger(__name__)


def load_owner_id() -> int:
    if not BOT_TOKEN:
        raise RuntimeError("Заполни BOT_TOKEN в файле .env")
    try:
        return int(OWNER_ID_VALUE)
    except ValueError as exc:
        raise RuntimeError("Заполни числовой OWNER_ID в файле .env") from exc


OWNER_ID = load_owner_id()


def parse_ids(value: str, key: str) -> set[int]:
    if not value:
        return set()
    try:
        return {int(item.strip()) for item in value.split(",")}
    except ValueError as exc:
        raise RuntimeError(f"{key} должен содержать числовые ID через запятую") from exc


def parse_role_map(value: str) -> dict[int, str]:
    """Парсит ROLE_MAP в формате '123:Роль1,456:Роль2'"""
    roles = {}
    if not value:
        return roles
    for pair in value.split(","):
        pair = pair.strip()
        if ":" in pair:
            id_str, role = pair.split(":", 1)
            try:
                roles[int(id_str.strip())] = role.strip()
            except ValueError:
                pass
    return roles


# Ответственные по темам
TECH_ADMINS = parse_ids(TECH_ADMINS_VALUE, "TECH_ADMINS")
SCENARIO_ADMINS = parse_ids(SCENARIO_ADMINS_VALUE, "SCENARIO_ADMINS")
GENERAL_ADMINS = parse_ids(GENERAL_ADMINS_VALUE, "GENERAL_ADMINS")

# Все ответственные
ALL_RESPONSIBLE = TECH_ADMINS | SCENARIO_ADMINS | GENERAL_ADMINS | {OWNER_ID}

# Роли/должности
ROLE_MAP = parse_role_map(ROLE_MAP_VALUE)

# Темы обращений
TOPICS = {
    "tech": {
        "label": "🔧 Технический вопрос",
        "admins": TECH_ADMINS,
        "description": "Баги, ошибки, проблемы с работой, настройки",
    },
    "scenario": {
        "label": "📝 Сценарный вопрос",
        "admins": SCENARIO_ADMINS,
        "description": "Сюжет, диалоги, квесты, лор, механики",
    },
    "general": {
        "label": "❓ Просто вопрос",
        "admins": GENERAL_ADMINS,
        "description": "Остальное: идеи, предложения, общение",
    },
}

def get_role(user_id: int) -> str | None:
    """Возвращает роль/должность для ID"""
    return ROLE_MAP.get(user_id)


def format_admin_name(user_id: int, full_name: str) -> str:
    """Форматирует имя ответственного с ролью"""
    role = get_role(user_id)
    if role:
        return f"{full_name} ({role})"
    return full_name


WRITE_TEAM_BUTTON = "Написать команде"
CURRENT_BUTTON = "Текущие вопросы"
ANSWERED_BUTTON = "Отвеченные"

USER_KEYBOARD = ReplyKeyboardMarkup([[WRITE_TEAM_BUTTON]], resize_keyboard=True)
RESPONSIBLE_KEYBOARD = ReplyKeyboardMarkup(
    [[CURRENT_BUTTON, ANSWERED_BUTTON], [WRITE_TEAM_BUTTON]],
    resize_keyboard=True,
)


def is_responsible(user_id: int) -> bool:
    return user_id in ALL_RESPONSIBLE


def get_responsible_for_topic(topic_key: str) -> set[int]:
    return TOPICS.get(topic_key, {}).get("admins", set())


def connect_db() -> sqlite3.Connection:
    connection = sqlite3.connect(DB_PATH)
    connection.row_factory = sqlite3.Row
    return connection


def initialize_db() -> None:
    with connect_db() as connection:
        connection.execute(
            "CREATE TABLE IF NOT EXISTS users ("
            "user_id INTEGER PRIMARY KEY, chat_id INTEGER NOT NULL, "
            "first_name TEXT NOT NULL, last_name TEXT, username TEXT, "
            "created_at TEXT NOT NULL)"
        )
        connection.execute(
            "CREATE TABLE IF NOT EXISTS tickets ("
            "ticket_id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER NOT NULL, "
            "user_name TEXT NOT NULL, username TEXT, body TEXT NOT NULL, "
            "topic TEXT NOT NULL, status TEXT NOT NULL DEFAULT 'current', created_at TEXT NOT NULL, "
            "answer TEXT, answered_by INTEGER, answered_by_name TEXT, answered_at TEXT, "
            "media_type TEXT, source_message_id INTEGER)"
        )
        ticket_columns = {
            row["name"] for row in connection.execute("PRAGMA table_info(tickets)")
        }
        if "topic" not in ticket_columns:
            connection.execute("ALTER TABLE tickets ADD COLUMN topic TEXT DEFAULT 'general'")
        if "media_type" not in ticket_columns:
            connection.execute("ALTER TABLE tickets ADD COLUMN media_type TEXT")
        if "source_message_id" not in ticket_columns:
            connection.execute("ALTER TABLE tickets ADD COLUMN source_message_id INTEGER")
        connection.execute(
            "CREATE TABLE IF NOT EXISTS ticket_messages ("
            "admin_id INTEGER NOT NULL, message_id INTEGER NOT NULL, "
            "ticket_id INTEGER NOT NULL, PRIMARY KEY (admin_id, message_id))"
        )
        connection.execute(
            "CREATE TABLE IF NOT EXISTS admin_panels ("
            "admin_id INTEGER PRIMARY KEY, message_id INTEGER NOT NULL, section TEXT NOT NULL)"
        )


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def save_user(user) -> None:
    with connect_db() as connection:
        connection.execute(
            "INSERT INTO users (user_id, chat_id, first_name, last_name, username, created_at) "
            "VALUES (?, ?, ?, ?, ?, ?) "
            "ON CONFLICT(user_id) DO UPDATE SET chat_id=excluded.chat_id, "
            "first_name=excluded.first_name, last_name=excluded.last_name, "
            "username=excluded.username",
            (
                user.id,
                user.id,
                user.first_name or "",
                user.last_name,
                user.username,
                now_iso(),
            ),
        )


def get_keyboard_for_user(user_id: int) -> ReplyKeyboardMarkup:
    return RESPONSIBLE_KEYBOARD if is_responsible(user_id) else USER_KEYBOARD


def create_ticket(
    user, body: str, topic_key: str, media_type: str | None = None, source_message_id: int | None = None
) -> int:
    with connect_db() as connection:
        cursor = connection.execute(
            "INSERT INTO tickets "
            "(user_id, user_name, username, body, topic, created_at, media_type, source_message_id) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (
                user.id,
                " ".join(part for part in (user.first_name, user.last_name) if part),
                user.username,
                body,
                topic_key,
                now_iso(),
                media_type,
                source_message_id,
            ),
        )
        return int(cursor.lastrowid)


def get_ticket(ticket_id: int) -> sqlite3.Row | None:
    with connect_db() as connection:
        return connection.execute(
            "SELECT * FROM tickets WHERE ticket_id = ?", (ticket_id,)
        ).fetchone()


def list_tickets_for_user(user_id: int, status: str, limit: int = 20) -> list[sqlite3.Row]:
    responsible_topics = []
    for topic_key, topic_data in TOPICS.items():
        if user_id in topic_data["admins"] or user_id == OWNER_ID:
            responsible_topics.append(topic_key)

    if not responsible_topics and user_id != OWNER_ID:
        return []

    with connect_db() as connection:
        placeholders = ",".join("?" for _ in responsible_topics)
        if status == "current":
            query = f"""
                SELECT * FROM tickets
                WHERE status IN ('current', 'answering') AND topic IN ({placeholders})
                ORDER BY created_at LIMIT ?
            """
        else:
            query = f"""
                SELECT * FROM tickets
                WHERE status = 'answered' AND topic IN ({placeholders})
                ORDER BY answered_at DESC LIMIT ?
            """
        params = list(responsible_topics) + [limit]
        return connection.execute(query, params).fetchall()


def list_all_tickets(status: str, limit: int = 20) -> list[sqlite3.Row]:
    with connect_db() as connection:
        if status == "current":
            return connection.execute(
                "SELECT * FROM tickets WHERE status IN ('current', 'answering') "
                "ORDER BY created_at LIMIT ?",
                (limit,),
            ).fetchall()
        return connection.execute(
            "SELECT * FROM tickets WHERE status = 'answered' "
            "ORDER BY answered_at DESC LIMIT ?",
            (limit,),
        ).fetchall()


def add_ticket_message(admin_id: int, message_id: int, ticket_id: int) -> None:
    with connect_db() as connection:
        connection.execute(
            "INSERT OR REPLACE INTO ticket_messages (admin_id, message_id, ticket_id) "
            "VALUES (?, ?, ?)",
            (admin_id, message_id, ticket_id),
        )


async def start(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    user = update.effective_user
    save_user(user)
    if is_responsible(user.id):
        text = "Бот запущен. Вы в списке ответственных."
    else:
        text = "Привет! Нажми «Написать команде», чтобы задать вопрос."
    await update.effective_message.reply_text(text, reply_markup=get_keyboard_for_user(user.id))


def ticket_section_content(tickets: list[sqlite3.Row], title: str) -> tuple[str, InlineKeyboardMarkup | None]:
    if not tickets:
        return f"{title}: пока пусто.", None

    lines = [f"{title} (последние {len(tickets)}):"]
    buttons = []
    for row in tickets:
        topic_label = TOPICS.get(row["topic"], {}).get("label", row["topic"])
        username = f"@{row['username']}" if row["username"] else row["user_name"]
        preview = " ".join(row["body"].split())[:55]
        lines.append(f"#{row['ticket_id']} [{topic_label}] · {username}: {preview}")
        buttons.append(
            [
                InlineKeyboardButton(
                    f"Открыть #{row['ticket_id']}",
                    callback_data=f"ticket:{row['ticket_id']}:{row['topic']}",
                )
            ]
        )
    return "\n".join(lines)[:3900], InlineKeyboardMarkup(buttons)


async def show_ticket_section(
    update: Update, context: ContextTypes.DEFAULT_TYPE, status: str
) -> None:
    admin_id = update.effective_user.id
    if not is_responsible(admin_id):
        await update.effective_message.reply_text("Раздел доступен только ответственным.")
        return

    with connect_db() as connection:
        previous = connection.execute(
            "SELECT message_id FROM admin_panels WHERE admin_id = ?", (admin_id,)
        ).fetchone()
    if previous:
        try:
            await context.bot.delete_message(chat_id=admin_id, message_id=previous["message_id"])
        except Exception:
            pass

    if admin_id == OWNER_ID:
        tickets = list_all_tickets(status)
        title = "Все текущие вопросы" if status == "current" else "Все отвеченные вопросы"
    else:
        tickets = list_tickets_for_user(admin_id, status)
        title = "Мои текущие вопросы" if status == "current" else "Мои отвеченные вопросы"

    text, keyboard = ticket_section_content(tickets, title)
    panel = await update.effective_message.reply_text(text, reply_markup=keyboard)
    with connect_db() as connection:
        connection.execute(
            "INSERT OR REPLACE INTO admin_panels (admin_id, message_id, section) "
            "VALUES (?, ?, ?)",
            (admin_id, panel.message_id, status),
        )


async def ticket_panel_callback(
    update: Update, context: ContextTypes.DEFAULT_TYPE
) -> None:
    query = update.callback_query
    if not is_responsible(query.from_user.id):
        await query.answer("Раздел доступен только ответственным.", show_alert=True)
        return
    await query.answer()
    panel_message = query.message
    if panel_message is None:
        return

    if query.data.startswith("section:"):
        status = query.data.split(":", 1)[1]
        admin_id = query.from_user.id
        if admin_id == OWNER_ID:
            tickets = list_all_tickets(status)
            title = "Все текущие вопросы" if status == "current" else "Все отвеченные вопросы"
        else:
            tickets = list_tickets_for_user(admin_id, status)
            title = "Мои текущие вопросы" if status == "current" else "Мои отвеченные вопросы"
        text, keyboard = ticket_section_content(tickets, title)
        await query.edit_message_text(text, reply_markup=keyboard)
        with connect_db() as connection:
            connection.execute(
                "INSERT OR REPLACE INTO admin_panels (admin_id, message_id, section) "
                "VALUES (?, ?, ?)",
                (query.from_user.id, panel_message.message_id, status),
            )
        return

    # Обработка удаления (только для владельца)
    if query.data.startswith("delete_confirm:"):
        if query.from_user.id != OWNER_ID:
            await query.answer("Только владелец может удалять обращения.", show_alert=True)
            return
        ticket_id = int(query.data.split(":", 1)[1])
        ticket = get_ticket(ticket_id)
        if ticket is None:
            await query.edit_message_text("Вопрос не найден.")
            return
        # Показываем подтверждение
        confirm_keyboard = InlineKeyboardMarkup([
            [InlineKeyboardButton("✅ Да, удалить", callback_data=f"delete_execute:{ticket_id}")],
            [InlineKeyboardButton("❌ Отмена", callback_data=f"ticket:{ticket_id}:{ticket['topic']}")],
        ])
        await query.edit_message_text(
            f"⚠️ <b>Подтверждение удаления</b>\n\n"
            f"Вопрос #{ticket_id} [{TOPICS.get(ticket['topic'], {}).get('label', ticket['topic'])}]\n"
            f"От: {ticket['user_name']}\n\n"
            f"Удалить навсегда из истории?",
            reply_markup=confirm_keyboard,
            parse_mode="HTML",
        )
        return

    if query.data.startswith("delete_execute:"):
        if query.from_user.id != OWNER_ID:
            await query.answer("Только владелец может удалять обращения.", show_alert=True)
            return
        ticket_id = int(query.data.split(":", 1)[1])
        with connect_db() as connection:
            # Удаляем связанные сообщения админов
            connection.execute("DELETE FROM ticket_messages WHERE ticket_id = ?", (ticket_id,))
            # Удаляем сам тикет
            connection.execute("DELETE FROM tickets WHERE ticket_id = ?", (ticket_id,))
        await query.edit_message_text(f"✅ Вопрос #{ticket_id} удалён из истории.")
        # Обновляем панель списка
        admin_id = query.from_user.id
        tickets = list_all_tickets("answered")
        title = "Все отвеченные вопросы"
        text, keyboard = ticket_section_content(tickets, title)
        await query.message.reply_text(text, reply_markup=keyboard)
        return

    _, ticket_id_value, topic_key = query.data.split(":", 2)
    ticket = get_ticket(int(ticket_id_value))
    if ticket is None:
        await query.edit_message_text("Вопрос не найден.")
        return

    admin_id = query.from_user.id
    if admin_id != OWNER_ID and admin_id not in TOPICS.get(ticket["topic"], {}).get("admins", set()):
        await query.answer("У вас нет доступа к этому вопросу.", show_alert=True)
        return

    topic_label = TOPICS.get(ticket["topic"], {}).get("label", ticket["topic"])
    username = f"@{ticket['username']}" if ticket["username"] else ""
    user_display = ticket["user_name"]
    if username:
        user_display += f" ({username})"

    text = (
        f"Вопрос #{ticket['ticket_id']} [{topic_label}]\n"
        f"От: {user_display}\n"
        f"Статус: {ticket['status']}\n\n"
        f"{ticket['body']}"
    )
    if ticket["status"] == "answered":
        answered_by_display = format_admin_name(ticket["answered_by"], ticket["answered_by_name"])
        text += f"\n\nОтвет ({answered_by_display}):\n{ticket['answer']}"
    else:
        text += "\n\nЧтобы ответить, ответь функцией Telegram «Ответить» на это сообщение."

    # Кнопки для владельца: удаление (только для отвеченных)
    buttons = [[InlineKeyboardButton("Назад к списку", callback_data=f"section:{'current' if ticket['status'] != 'answered' else 'answered'}")]]
    if admin_id == OWNER_ID and ticket["status"] == "answered":
        buttons.insert(0, [InlineKeyboardButton("🗑 Удалить из истории", callback_data=f"delete_confirm:{ticket['ticket_id']}")])

    back_keyboard = InlineKeyboardMarkup(buttons)
    await query.edit_message_text(text[:4000], reply_markup=back_keyboard)
    add_ticket_message(query.from_user.id, panel_message.message_id, ticket["ticket_id"])
    if ticket["media_type"] and ticket["source_message_id"]:
        try:
            copied = await context.bot.copy_message(
                chat_id=query.from_user.id,
                from_chat_id=ticket["user_id"],
                message_id=ticket["source_message_id"],
            )
            add_ticket_message(
                query.from_user.id, copied.message_id, ticket["ticket_id"]
            )
        except Exception:
            await context.bot.send_message(
                chat_id=query.from_user.id,
                text="Не удалось повторно загрузить вложение к этому вопросу.",
            )


async def my_id(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    await update.effective_message.reply_text(
        f"Твой Telegram ID: {update.effective_user.id}"
    )


async def show_responsible(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not is_responsible(update.effective_user.id):
        await update.effective_message.reply_text("Команда доступна только ответственным.")
        return
    lines = ["Ответственные по темам:"]
    for key, data in TOPICS.items():
        lines.append(f"\n{data['label']}:")
        admins = sorted(data["admins"])
        if admins:
            for aid in admins:
                role = get_role(aid)
                name = f"ID {aid}"
                if role:
                    name += f" — {role}"
                lines.append(f"  • {name}")
        else:
            lines.append("  — не назначены —")
    if OWNER_ID:
        role = get_role(OWNER_ID)
        owner_line = f"\n👑 Владелец (видит всё): ID {OWNER_ID}"
        if role:
            owner_line += f" — {role}"
        lines.append(owner_line)
    await update.effective_message.reply_text("\n".join(lines))


async def help_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if is_responsible(update.effective_user.id):
        text = (
            "Кнопки: Текущие вопросы, Отвеченные.\n"
            "Чтобы ответить — открой вопрос и ответь через Reply на сообщении бота.\n"
            "/responsible — показать список ответственных по темам; /myid — свой ID."
        )
    else:
        text = "Нажми «Написать команде», выбери тему и отправь сообщение (текст, фото, видео, файл, голосовое)."
    await update.effective_message.reply_text(text, reply_markup=get_keyboard_for_user(update.effective_user.id))


async def show_current(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    await show_ticket_section(update, context, "current")


async def show_answered(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    await show_ticket_section(update, context, "answered")


async def begin_team_message(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    buttons = [
        [InlineKeyboardButton(data["label"], callback_data=f"topic:{key}")]
        for key, data in TOPICS.items()
    ]
    keyboard = InlineKeyboardMarkup(buttons)
    await update.effective_message.reply_text(
        "Выбери тему обращения:",
        reply_markup=keyboard,
    )


async def topic_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    await query.answer()
    topic_key = query.data.split(":", 1)[1]
    if topic_key not in TOPICS:
        await query.edit_message_text("Неизвестная тема.")
        return
    context.user_data["selected_topic"] = topic_key
    context.user_data["waiting_for_ticket"] = True
    topic_label = TOPICS[topic_key]["label"]
    await query.edit_message_text(
        f"Тема: {topic_label}\n\nНапиши сообщение (текст, фото, видео, файл, голосовое)."
    )


def extract_message_content(message: Message) -> tuple[str, str | None]:
    if message.photo:
        return message.caption or "Фото", "photo"
    if message.video:
        return message.caption or "Видео", "video"
    if message.document:
        filename = message.document.file_name or "файл"
        return message.caption or f"Файл: {filename}", "document"
    if message.voice:
        return message.caption or "Голосовое сообщение", "voice"
    if message.audio:
        return message.caption or "Аудиофайл", "audio"
    if message.video_note:
        return "Видеосообщение", "video_note"
    return (message.text or "").strip(), None


async def create_user_ticket(
    update: Update, context: ContextTypes.DEFAULT_TYPE
) -> None:
    user = update.effective_user
    message = update.effective_message
    body, media_type = extract_message_content(message)
    if not body:
        await message.reply_text("Пришли текст, фото, видео, файл или голосовое сообщение.")
        return

    topic_key = context.user_data.get("selected_topic", "general")
    topic_label = TOPICS.get(topic_key, {}).get("label", "Просто вопрос")

    ticket_id = create_ticket(
        user,
        body,
        topic_key,
        media_type,
        message.message_id if media_type else None,
    )

    responsible_ids = get_responsible_for_topic(topic_key)
    all_recipients = responsible_ids | {OWNER_ID}

    delivered = 0
    for admin_id in sorted(all_recipients):
        try:
            # Показываем имя пользователя БЕЗ ID
            username = f"@{user.username}" if user.username else ""
            user_display = user.full_name
            if username:
                user_display += f" ({username})"

            sent = await context.bot.send_message(
                chat_id=admin_id,
                text=(
                    f"Новый вопрос #{ticket_id} [{topic_label}]\n"
                    f"От: {user_display}\n\n"
                    f"{body[:3500]}\n\n"
                    "Ответь на это сообщение через Telegram Reply."
                ),
            )
            add_ticket_message(admin_id, sent.message_id, ticket_id)
            delivered += 1
            if media_type:
                try:
                    copied = await context.bot.copy_message(
                        chat_id=admin_id,
                        from_chat_id=user.id,
                        message_id=message.message_id,
                    )
                    add_ticket_message(admin_id, copied.message_id, ticket_id)
                except Exception:
                    logger.warning("Не удалось скопировать вложение админу %s", admin_id)
        except Exception:
            logger.warning("Не удалось доставить вопрос админу %s", admin_id)

    context.user_data.pop("waiting_for_ticket", None)
    context.user_data.pop("selected_topic", None)

    if delivered:
        await update.effective_message.reply_text(
            f"Вопрос #{ticket_id} [{topic_label}] добавлен и доставлен {delivered} ответственным."
        )
    else:
        await update.effective_message.reply_text(
            f"Вопрос #{ticket_id} сохранён, но доставка не удалась."
        )


async def answer_ticket(
    update: Update, context: ContextTypes.DEFAULT_TYPE, ticket_id: int, answer: str
) -> None:
    admin = update.effective_user
    with connect_db() as connection:
        ticket = connection.execute(
            "SELECT * FROM tickets WHERE ticket_id = ?", (ticket_id,)
        ).fetchone()
        if ticket is None:
            await update.effective_message.reply_text("Вопрос не найден.")
            return
        if admin.id != OWNER_ID and admin.id not in TOPICS.get(ticket["topic"], {}).get("admins", set()):
            await update.effective_message.reply_text("У вас нет прав отвечать на эту тему.")
            return
        if ticket["status"] != "current":
            await update.effective_message.reply_text(
                f"На этот вопрос уже ответил {ticket['answered_by_name'] or 'другой ответственный'}."
            )
            return
        # Сохраняем имя ответственного С РОЛЬЮ
        answered_by_display = format_admin_name(admin.id, admin.full_name)
        changed = connection.execute(
            "UPDATE tickets SET status='answering', answer=?, answered_by=?, "
            "answered_by_name=?, answered_at=? "
            "WHERE ticket_id=? AND status='current'",
            (answer, admin.id, answered_by_display, now_iso(), ticket_id),
        ).rowcount
        if changed != 1:
            await update.effective_message.reply_text("Другой ответственный уже отвечает на вопрос.")
            return

    try:
        await context.bot.send_message(
            chat_id=ticket["user_id"],
            text=f"Ответ от {format_admin_name(admin.id, admin.full_name)} на вопрос #{ticket_id}:\n\n{answer}",
        )
    except Exception:
        with connect_db() as connection:
            connection.execute(
                "UPDATE tickets SET status='current', answer=NULL, answered_by=NULL, "
                "answered_by_name=NULL, answered_at=NULL "
                "WHERE ticket_id=? AND status='answering'",
                (ticket_id,),
            )
        await update.effective_message.reply_text("Не удалось доставить ответ пользователю.")
        return

    with connect_db() as connection:
        connection.execute(
            "UPDATE tickets SET status='answered' WHERE ticket_id=? AND status='answering'",
            (ticket_id,),
        )
    await update.effective_message.reply_text(
        f"Ответ на вопрос #{ticket_id} отправлен. Вопрос перемещён в «Отвеченные»."
    )


async def handle_text(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    message = update.effective_message
    user = update.effective_user
    if message is None or user is None:
        return

    if is_responsible(user.id) and message.reply_to_message:
        with connect_db() as connection:
            link = connection.execute(
                "SELECT ticket_id FROM ticket_messages WHERE admin_id=? AND message_id=?",
                (user.id, message.reply_to_message.message_id),
            ).fetchone()
        if link is not None:
            if not message.text:
                await message.reply_text("Ответ на вопрос пока нужно отправить текстом.")
                return
            await answer_ticket(update, context, link["ticket_id"], message.text.strip())
            return

    if context.user_data.pop("waiting_for_ticket", False):
        await create_user_ticket(update, context)
        return

    if is_responsible(user.id):
        await message.reply_text(
            "Используй кнопки разделов. Чтобы ответить — открой вопрос и ответь через Reply."
        )
    else:
        await message.reply_text(
            "Нажми «Написать команде», чтобы отправить вопрос.",
            reply_markup=USER_KEYBOARD,
        )


def main() -> None:
    initialize_db()
    application = Application.builder().token(BOT_TOKEN).build()
    application.add_handler(CommandHandler("start", start))
    application.add_handler(CommandHandler("myid", my_id))
    application.add_handler(CommandHandler("responsible", show_responsible))
    application.add_handler(CommandHandler("help", help_command))
    application.add_handler(CommandHandler("current", show_current))
    application.add_handler(CommandHandler("answered", show_answered))
    application.add_handler(CallbackQueryHandler(topic_callback, pattern=r"^topic:"))
    application.add_handler(CallbackQueryHandler(ticket_panel_callback, pattern=r"^(ticket|section|delete_confirm|delete_execute):"))
    application.add_handler(
        MessageHandler(filters.Regex(f"^{WRITE_TEAM_BUTTON}$"), begin_team_message)
    )
    application.add_handler(
        MessageHandler(filters.Regex(f"^{CURRENT_BUTTON}$"), show_current)
    )
    application.add_handler(
        MessageHandler(filters.Regex(f"^{ANSWERED_BUTTON}$"), show_answered)
    )
    application.add_handler(
        MessageHandler(
            (
                filters.TEXT
                | filters.PHOTO
                | filters.VIDEO
                | filters.Document.ALL
                | filters.VOICE
                | filters.AUDIO
                | filters.VIDEO_NOTE
            )
            & ~filters.COMMAND,
            handle_text,
        )
    )
    logger.info("Бот запущен")
    application.run_polling()


if __name__ == "__main__":
    main()
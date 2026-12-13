# Support Ticket Bot

A feature-rich Telegram bot for managing support tickets with topic-based routing, role-based access control, and rich media support. Built with `python-telegram-bot` and SQLite.

---

## Features

| Feature | Description |
|---------|-------------|
| **Topic-based routing** | Three categories: Technical 🔧, Scenario 📝, General ❓ — each with its own responsible team |
| **Role-based access** | Owner (full access), per-topic admins, role display in responses |
| **Rich media support** | Text, photos, videos, documents, voice messages, audio, video notes |
| **Reply-to-answer workflow** | Admins answer by replying to the notification message — no commands needed |
| **Persistent storage** | SQLite database with automatic schema migrations |
| **Inline navigation** | Clean inline keyboards for browsing current/answered tickets |
| **Docker ready** | Multi-stage build, non-root user, healthchecks, resource limits |
| **Environment configuration** | All settings via `.env` file |

---

## Quick Start

### 1. Prerequisites

- Python 3.10+
- A Telegram bot token from [@BotFather](https://t.me/BotFather)
- Your numeric Telegram ID (get it via [@userinfobot](https://t.me/userinfobot) or `/myid` command)

### 2. Configuration

Copy the example environment file and fill in your values:

```bash
cp .env.example .env
```

```env
# Required
BOT_TOKEN=your_bot_token_from_BotFather
OWNER_ID=your_numeric_telegram_id

# Topic admins (comma-separated numeric IDs)
TECH_ADMINS=123456789,987654321
SCENARIO_ADMINS=111222333
GENERAL_ADMINS=444555666,777888999

# Optional: roles shown in answers (format: ID:Role,ID:Role)
ROLE_MAP=123456789:Tech Lead,987654321:Developer,111222333:Writer,444555666:Support

# Database path (default: new_bot.sqlite3)
DB_PATH=new_bot.sqlite3
```

> **Note**: The Owner sees all tickets across all topics. Topic admins only see tickets for their assigned topic.

### 3. Local Development

```bash
# Create virtual environment
python -m venv .venv

# Install dependencies
.venv/bin/pip install -r requirements.txt  # Linux/macOS
.venv\Scripts\pip.exe install -r requirements.txt  # Windows

# Run the bot
.venv/bin/python bot.py  # Linux/macOS
.venv\Scripts\python.exe bot.py  # Windows
```

### 4. Docker Deployment

```bash
# Build and start
docker compose up -d --build

# View logs
docker compose logs -f

# Stop
docker compose down
```

The Docker setup includes:
- Non-root user (`botuser`, UID 1000)
- Persistent volume for SQLite database (`bot-data`)
- Health checks every 30s
- Memory limits (300MB max / 100MB reserved)
- Structured JSON logging with rotation

---

## User Flow

```mermaid
sequenceDiagram
    participant User
    participant Bot
    participant Admin

    User->>Bot: /start
    Bot->>User: Welcome + "Write to Team" button
    User->>Bot: Press "Write to Team"
    Bot->>User: Topic selection (inline keyboard)
    User->>Bot: Select topic (e.g., Technical)
    Bot->>User: "Write your message..."
    User->>Bot: Send text/photo/video/file/voice
    Bot->>Bot: Save ticket to SQLite
    Bot->>Admin: Forward to all topic admins + Owner
    Admin->>Bot: Reply to notification (Telegram Reply)
    Bot->>Bot: Save answer, mark ticket "answered"
    Bot->>User: Deliver formatted answer
```

---

## Admin Workflow

1. **Receive notification** — New ticket arrives as a message with inline "Open #ID" button
2. **Open ticket** — Tap "Open #ID" to view full details (topic, user, message, media)
3. **Answer** — Use Telegram's **Reply** feature on the notification or opened ticket message
4. **Done** — Ticket moves to "Answered" section; user receives the response

### Admin Keyboards

| User Type | Buttons |
|-----------|---------|
| Regular user | `Write to Team` |
| Topic admin / Owner | `Current Questions`, `Answered`, `Write to Team` |

### Inline Navigation

- **Ticket list** — Shows last 20 tickets with topic badge, username, preview
- **Open ticket** — Full message, media preview, "Back to list" button
- **Owner only** — Delete answered tickets from history (with confirmation)

---

## Commands

| Command | Description | Access |
|---------|-------------|--------|
| `/start` | Register & show main menu | Everyone |
| `/myid` | Show your numeric Telegram ID | Everyone |
| `/help` | Role-specific help text | Everyone |
| `/current` | Open current tickets panel | Admins + Owner |
| `/answered` | Open answered tickets panel | Admins + Owner |
| `/responsible` | List all admins by topic with roles | Admins + Owner |

---

## Database Schema

```sql
-- Users who have started the bot
CREATE TABLE users (
    user_id    INTEGER PRIMARY KEY,
    chat_id    INTEGER NOT NULL,
    first_name TEXT    NOT NULL,
    last_name  TEXT,
    username   TEXT,
    created_at TEXT    NOT NULL
);

-- Support tickets
CREATE TABLE tickets (
    ticket_id          INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id            INTEGER NOT NULL,
    user_name          TEXT    NOT NULL,
    username           TEXT,
    body               TEXT    NOT NULL,
    topic              TEXT    NOT NULL,        -- 'tech', 'scenario', 'general'
    status             TEXT    NOT NULL DEFAULT 'current',  -- 'current', 'answering', 'answered'
    created_at         TEXT    NOT NULL,
    answer             TEXT,
    answered_by        INTEGER,
    answered_by_name   TEXT,                   -- includes role if configured
    answered_at        TEXT,
    media_type         TEXT,                   -- 'photo', 'video', 'document', 'voice', 'audio', 'video_note'
    source_message_id  INTEGER                 -- original message ID for media copy
);

-- Mapping: admin message_id → ticket_id (for Reply-to-answer)
CREATE TABLE ticket_messages (
    admin_id   INTEGER NOT NULL,
    message_id INTEGER NOT NULL,
    ticket_id  INTEGER NOT NULL,
    PRIMARY KEY (admin_id, message_id)
);

-- Persistent inline panel message IDs per admin
CREATE TABLE admin_panels (
    admin_id   INTEGER PRIMARY KEY,
    message_id INTEGER NOT NULL,
    section    TEXT    NOT NULL               -- 'current' or 'answered'
);
```

Schema migrations run automatically on startup (`ALTER TABLE` for new columns).

---

## Environment Variables Reference

| Variable | Required | Default | Description |
|----------|----------|---------|-------------|
| `BOT_TOKEN` | ✅ | — | Bot token from @BotFather |
| `OWNER_ID` | ✅ | — | Your numeric Telegram ID (full access) |
| `TECH_ADMINS` | ❌ | `""` | Comma-separated IDs for Technical topic |
| `SCENARIO_ADMINS` | ❌ | `""` | Comma-separated IDs for Scenario topic |
| `GENERAL_ADMINS` | ❌ | `""` | Comma-separated IDs for General topic |
| `ROLE_MAP` | ❌ | `""` | Format: `ID:Role,ID:Role` — shown in answers |
| `DB_PATH` | ❌ | `new_bot.sqlite3` | SQLite database file path |

---

## Project Structure

```
NewTelegramBot/
├── bot.py              # Main application (~780 lines)
├── requirements.txt    # python-telegram-bot>=22,<23 + python-dotenv
├── .env.example        # Configuration template
├── .env                # Your actual config (gitignored)
├── Dockerfile          # Multi-stage, non-root, healthcheck
├── docker-compose.yml  # Volume, limits, logging, healthcheck
├── .dockerignore
├── .gitignore
└── new_bot.sqlite3     # Created at runtime (gitignored)
```

---

## Tech Stack

- **Runtime**: Python 3.10+
- **Framework**: [python-telegram-bot](https://github.com/python-telegram-bot/python-telegram-bot) v22 (async)
- **Config**: `python-dotenv`
- **Database**: SQLite (stdlib)
- **Container**: Docker / Docker Compose

---

## License

MIT License — feel free to use, modify, and distribute.

---

## Acknowledgements

- [python-telegram-bot](https://github.com/python-telegram-bot/python-telegram-bot) — excellent async Telegram Bot API wrapper
- [SQLite](https://sqlite.org/) — zero-configuration, reliable embedded database

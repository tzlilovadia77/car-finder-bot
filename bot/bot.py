"""בוט טלגרם למציאת רכב לפי צרכי לקוח.

הלקוח כותב פסקה חופשית, Claude מחלץ ממנה דרישות חובה ורשות,
הבוט שואל רק על חובה שחסרה, עונה על שאלות בעברית פשוטה, ושומר פרופיל JSON.
"""
import asyncio
import json
import logging
import os
import time
import urllib.request
from pathlib import Path

from anthropic import AsyncAnthropic
from dotenv import load_dotenv
from telegram import Update
from telegram.ext import (Application, CommandHandler, ContextTypes,
                          MessageHandler, filters)

HERE = Path(__file__).parent
load_dotenv(HERE / ".env")

TELEGRAM_TOKEN = os.environ.get("TELEGRAM_BOT_TOKEN", "")
MODEL = os.environ.get("CLAUDE_MODEL", "claude-haiku-5-5")
PROFILES = HERE / "profiles"
PROFILES.mkdir(exist_ok=True)

logging.basicConfig(level=logging.INFO)
# אל תדפיס כתובות בקשה: בטלגרם הטוקן נמצא בתוך הכתובת
logging.getLogger("httpx").setLevel(logging.WARNING)
log = logging.getLogger("carbot")

client = AsyncAnthropic()  # קורא את ANTHROPIC_API_KEY מהסביבה

# ---------------- הגדרת השדות ----------------
MANDATORY = {
    "budget_max": "מה התקציב המקסימלי שלך לקניית הרכב (בש\"ח)?",
    "vehicle_type": "איזה סוג רכב אתה מחפש? (למשל: קטן לעיר, משפחתי, ג'יפ, מיניוואן). "
                    "אם לא בטוח, שאל אותי ואסביר.",
    "gearbox": "הילוכים אוטומטיים או ידניים? אם לא בטוח, שאל אותי ואסביר.",
}
MANDATORY_LABELS = {"budget_max": "תקציב", "vehicle_type": "סוג רכב", "gearbox": "הילוכים"}
OPTIONAL_LABELS = {
    "seats": "מספר מושבים",
    "min_year": "שנתון מינימלי",
    "max_km": "קילומטראז מקסימלי",
    "brands": "יצרנים מועדפים",
    "models": "דגמים מועדפים",
    "size": "גודל רכב",
    "fuel": "סוג דלק",
    "color": "צבע",
    "notes": "הערות נוספות",
}
GEARBOX_HE = {"automatic": "אוטומטי", "manual": "ידני"}

EXTRACT_TOOL = {
    "name": "update_profile",
    "description": "עדכון הדרישות של הלקוח לפי ההודעה האחרונה שלו.",
    "input_schema": {
        "type": "object",
        "properties": {
            "budget_max": {"type": ["number", "null"],
                           "description": "תקציב מקסימלי בש\"ח כמספר מלא (150 אלף = 150000). null אם לא נאמר."},
            "vehicle_type": {"type": ["string", "null"],
                             "description": "סוג הרכב כפי שהלקוח תיאר (קטן, משפחתי, ג'יפ, מיניוואן, טנדר...). null אם לא נאמר."},
            "gearbox": {"type": ["string", "null"], "enum": ["automatic", "manual", None]},
            "seats": {"type": ["integer", "null"]},
            "min_year": {"type": ["integer", "null"]},
            "max_km": {"type": ["integer", "null"]},
            "brands": {"type": ["array", "null"], "items": {"type": "string"}},
            "models": {"type": ["array", "null"], "items": {"type": "string"}},
            "size": {"type": ["string", "null"]},
            "fuel": {"type": ["string", "null"]},
            "color": {"type": ["string", "null"]},
            "notes": {"type": ["string", "null"],
                      "description": "כל דרישה אחרת שלא מתאימה לשדות (למשל: חיסכוני, תא מטען גדול)."},
            "user_asked_question": {"type": "boolean",
                                    "description": "האם הלקוח שאל שאלה או ביקש הסבר/עזרה."},
            "answer": {"type": ["string", "null"],
                       "description": "אם הלקוח שאל שאלה: תשובה קצרה בעברית פשוטה בלי מונחים מקצועיים. אחרת null."},
            "confirms_summary": {"type": "boolean",
                                 "description": "true רק אם הבוט כבר שלח סיכום והלקוח אישר אותו."},
        },
        "required": ["user_asked_question", "confirms_summary"],
    },
}

SYSTEM = """אתה עוזר בבוט טלגרם שאוסף דרישות של אדם שרוצה לקנות רכב. הלקוח לא מבין ברכבים.
תפקידך כאן: לחלץ דרישות מההודעה האחרונה בלבד, דרך הכלי update_profile.
- מלא רק שדות שההודעה אומרת במפורש או משתמעת מהם בבירור; כל השאר null.
- אל תמציא ערכים. אם הלקוח מתקן משהו שאמר קודם, החזר את הערך החדש.
- אם הלקוח שואל שאלה (למשל "מה ההבדל בין אוטומט לידני?"), כתוב ב-answer תשובה קצרה (עד 4 משפטים)
  בעברית פשוטה, ברורה, בלי ז'רגון, ובלי להמליץ על מוצר או מכירה ספציפיים.
- מושבים/גודל/דלק וכו' הם דרישות רשות; לעולם אל תתעקש עליהן."""

# ---------------- שמירת מצב ----------------
SESSIONS_FILE = HERE / "sessions.json"
# אחרי כמה שעות בלי תשובה מהלקוח שיחה שלא אושרה נחשבת נטושה (אפשר לשנות ב-.env)
ABANDON_HOURS = float(os.environ.get("ABANDON_HOURS", "24"))


def load_sessions() -> dict:
    try:
        raw = json.loads(SESSIONS_FILE.read_text(encoding="utf-8"))
        return {int(k): v for k, v in raw.items()}
    except Exception:
        return {}


def save_sessions() -> None:
    try:
        SESSIONS_FILE.write_text(json.dumps(sessions, ensure_ascii=False), encoding="utf-8")
    except Exception as e:
        log.warning("Could not save sessions: %s", type(e).__name__)


sessions: dict[int, dict] = load_sessions()


def blank() -> dict:
    return {"profile": {}, "summary_sent": False, "last_question": None,
            "messages": [], "confirmed": False, "abandoned": False, "last_activity": 0.0}


def profile_path(chat_id: int) -> Path:
    return PROFILES / f"{chat_id}.json"


def get_session(chat_id: int) -> dict:
    if chat_id not in sessions:
        sessions[chat_id] = blank()
    return sessions[chat_id]


def missing_mandatory(profile: dict) -> list[str]:
    return [k for k in MANDATORY if profile.get(k) in (None, "", [])]


def merge(profile: dict, extracted: dict) -> None:
    """ערכים חדשים (לא null) דורסים ישנים. רשימות מתווספות."""
    for key in list(MANDATORY) + list(OPTIONAL_LABELS):
        val = extracted.get(key)
        if val in (None, "", []):
            continue
        if key in ("brands", "models"):
            profile[key] = sorted(set(profile.get(key, [])) | set(val))
        elif key == "notes" and profile.get("notes"):
            if val not in profile["notes"]:
                profile["notes"] += "; " + val
        else:
            profile[key] = val


def format_summary(profile: dict) -> str:
    lines = ["הנה מה שהבנתי:", "", "חובה:"]
    lines.append(f"• תקציב מקסימלי: {int(profile['budget_max']):,} ₪")
    lines.append(f"• סוג רכב: {profile['vehicle_type']}")
    lines.append(f"• הילוכים: {GEARBOX_HE.get(profile['gearbox'], profile['gearbox'])}")
    extras = []
    for key, label in OPTIONAL_LABELS.items():
        val = profile.get(key)
        if val in (None, "", []):
            continue
        if isinstance(val, list):
            val = ", ".join(val)
        extras.append(f"• {label}: {val}")
    if extras:
        lines += ["", "רשות:"] + extras
    lines += ["", "הכל נכון? כתוב \"מאושר\", או כתוב מה לשנות/להוסיף."]
    return "\n".join(lines)


# ---------------- שיחה עם Claude ----------------
async def extract(session: dict, text: str) -> dict:
    context = {
        "דרישות שכבר נאספו": session["profile"],
        "השאלה האחרונה שהבוט שאל": session["last_question"],
        "הבוט כבר שלח סיכום ללקוח": session["summary_sent"],
    }
    msg = await client.messages.create(
        model=MODEL,
        max_tokens=800,
        system=SYSTEM,
        tools=[EXTRACT_TOOL],
        tool_choice={"type": "tool", "name": "update_profile"},
        messages=[{
            "role": "user",
            "content": f"הקשר:\n{json.dumps(context, ensure_ascii=False)}\n\nהודעת הלקוח:\n{text}",
        }],
    )
    for block in msg.content:
        if block.type == "tool_use":
            return block.input
    return {"user_asked_question": False, "confirms_summary": False}


# ---------------- Google Sheets (דרך Apps Script) ----------------
SHEETS_URL = os.environ.get("SHEETS_WEBHOOK_URL", "")
SHEETS_SECRET = os.environ.get("SHEETS_SECRET", "")


def _post_sheet(payload: dict) -> None:
    req = urllib.request.Request(
        SHEETS_URL,
        data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
        headers={"Content-Type": "application/json; charset=utf-8"},
    )
    with urllib.request.urlopen(req, timeout=30) as resp:
        resp.read()


async def sync_sheet(chat_id: int, session: dict, last_message: str) -> None:
    """שולח את מצב הלקוח לטבלה. כשל בשליחה לא מפיל את הבוט."""
    if not SHEETS_URL:
        return
    profile = session["profile"]
    missing = missing_mandatory(profile)
    if session.get("confirmed"):
        status = "מאושר"
    elif session.get("abandoned"):
        status = "נטושה"
    elif missing:
        status = "חסר מידע חובה"
    else:
        status = "ממתין לאישור"
    payload = {
        "secret": SHEETS_SECRET,
        "chat_id": str(chat_id),
        "status": status,
        "missing": [MANDATORY_LABELS[k] for k in missing],
        "last_message": last_message,
        "all_messages": " | ".join(session.get("messages", []))[-2000:],
        "profile": {**profile, "gearbox": GEARBOX_HE.get(profile.get("gearbox"), profile.get("gearbox"))},
    }
    try:
        await asyncio.to_thread(_post_sheet, payload)
    except Exception as e:  # לא מדפיסים את הכתובת: היא חצי-סודית
        log.warning("Sheets sync failed: %s", type(e).__name__)


# ---------------- טלגרם ----------------
WELCOME = (
    "שלום! 👋 אני כאן לעזור לך למצוא רכב מתאים.\n"
    "ספר לי במילים שלך איזה רכב אתה מחפש: תקציב, מה אתה צריך ממנו, וכל דבר שחשוב לך. "
    "אין צורך להבין ברכבים, אפשר גם לשאול אותי כל שאלה.\n"
    "לפתוח מחדש: /reset"
)


async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    sessions[update.effective_chat.id] = blank()
    await update.message.reply_text(WELCOME)


async def reset(update: Update, context: ContextTypes.DEFAULT_TYPE):
    sessions[update.effective_chat.id] = blank()
    await update.message.reply_text("התחלנו מחדש. ספר לי איזה רכב אתה מחפש.")


async def on_message(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await handle_message(update)
    session = get_session(update.effective_chat.id)
    save_sessions()
    await sync_sheet(update.effective_chat.id, session, update.message.text)


async def abandon_watcher():
    """שיחה שלא אושרה והלקוח שתק ABANDON_HOURS שעות נשמרת כנטושה. בודק כל חצי דקה."""
    while True:
        await asyncio.sleep(30)
        now = time.time()
        for chat_id, s in list(sessions.items()):
            if (s.get("messages") and not s.get("confirmed") and not s.get("abandoned")
                    and now - s.get("last_activity", now) > ABANDON_HOURS * 3600):
                s["abandoned"] = True
                save_sessions()
                await sync_sheet(chat_id, s, s["messages"][-1])


async def post_init(app: Application):
    app.bot_data["watcher"] = asyncio.create_task(abandon_watcher())


async def handle_message(update: Update):
    chat_id = update.effective_chat.id
    session = get_session(chat_id)
    text = update.message.text
    session.setdefault("messages", []).append(text)
    session["last_activity"] = time.time()
    session["abandoned"] = False          # הלקוח חזר: אותה שורה תתעדכן

    try:
        data = await extract(session, text)
    except Exception:
        log.exception("Claude call failed")
        await update.message.reply_text("משהו השתבש אצלי, אפשר לנסות שוב בעוד רגע?")
        return

    profile = session["profile"]
    before = json.dumps(profile, sort_keys=True)
    merge(profile, data)
    changed = json.dumps(profile, sort_keys=True) != before
    if changed:
        session["confirmed"] = False

    if data.get("answer"):
        await update.message.reply_text(data["answer"])

    missing = missing_mandatory(profile)
    if missing:
        session["summary_sent"] = False
        key = missing[0]
        session["last_question"] = MANDATORY[key]
        prefix = "" if (changed or data.get("answer")) else "לא הצלחתי להבין. "
        await update.message.reply_text(prefix + MANDATORY[key])
        return

    # כל דרישות החובה קיימות
    if data.get("confirms_summary") and session["summary_sent"] and not changed:
        profile_path(chat_id).write_text(
            json.dumps(profile, ensure_ascii=False, indent=2), encoding="utf-8")
        session["last_question"] = None
        session["confirmed"] = True
        await update.message.reply_text(
            "מעולה, שמרתי את הדרישות! ✅ בשלב הבא נחפש עבורך רכבים מתאימים.\n"
            "אפשר להוסיף או לשנות דברים בכל עת, או /reset להתחלה חדשה.")
        return

    if data.get("user_asked_question") and not changed and session["summary_sent"]:
        return  # ענינו על שאלה; הסיכום כבר אצל הלקוח

    session["summary_sent"] = True
    session["last_question"] = "הבוט שאל אם הסיכום נכון"
    await update.message.reply_text(format_summary(profile))


def main():
    if not TELEGRAM_TOKEN:
        raise SystemExit("חסר TELEGRAM_BOT_TOKEN בקובץ bot/.env")
    if not os.environ.get("ANTHROPIC_API_KEY"):
        raise SystemExit("חסר ANTHROPIC_API_KEY בקובץ bot/.env")
    app = Application.builder().token(TELEGRAM_TOKEN).post_init(post_init).build()
    app.add_handler(CommandHandler("start", start))
    app.add_handler(CommandHandler("reset", reset))
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, on_message))
    log.info("Bot is running. Press Ctrl+C to stop.")
    app.run_polling()


if __name__ == "__main__":
    main()

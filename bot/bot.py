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
# שדות החובה לפי תוכנית הצוות: תקציב, סוג רכב, סוג הנעה
MANDATORY = {
    "budget_max": "מה התקציב המקסימלי שלך לקניית הרכב (בש\"ח)?",
    "vehicle_type": "איזה סוג רכב מתאים לך? קטן, משפחתי, סדאן או SUV. "
                    "אם לא בטוח, שאל אותי ואסביר.",
    "fuel": "איזה סוג הנעה? בנזין, היברידי, פלאג-אין, חשמלי או דיזל. "
            "אם לא בטוח, שאל אותי ואסביר.",
    "gearbox": "איזה הילוכים אתה מעדיף? אוטומטי או ידני. "
               "אם לא בטוח, שאל אותי ואסביר.",
}
MANDATORY_LABELS = {"budget_max": "תקציב", "vehicle_type": "סוג רכב", "fuel": "סוג הנעה",
                    "gearbox": "הילוכים"}
OPTIONAL_LABELS = {
    "seats": "מספר מושבים",
    "min_year": "שנתון מינימלי",
    "max_km": "קילומטראז מקסימלי",
    "brands": "יצרנים מועדפים",
    "models": "דגמים מועדפים",
    "size": "גודל רכב",
    "color": "צבע",
    "notes": "הערות נוספות",
}
GEARBOX_HE = {"automatic": "אוטומטי", "manual": "ידני"}

# ---------------- כללים קבועים (קוד, לא מודל) ----------------
# הרשימות והטווחים לפי מסמך התיאום עם תהליך 4. אותו כתיב בדיוק.
CAR_TYPES = ["קטן", "משפחתי", "סדאן", "SUV"]
FUELS = ["בנזין", "היברידי", "פלאג-אין", "חשמלי", "דיזל"]
BUDGET_MIN, BUDGET_MAX = 20000, 1000000
YEAR_MIN = 2000
REJECT_MSG = {
    "budget_max": f"התקציב צריך להיות בין {BUDGET_MIN:,} ל-{BUDGET_MAX:,} ₪.",
    "vehicle_type": "סוג הרכב צריך להיות אחד מ: " + ", ".join(CAR_TYPES) + ".",
    "fuel": "סוג ההנעה צריך להיות אחד מ: " + ", ".join(FUELS) + ".",
    "min_year": f"השנתון צריך להיות בין {YEAR_MIN} לשנה הנוכחית.",
    "max_km": "הקילומטראז צריך להיות מספר חיובי.",
    "seats": "מספר המושבים צריך להיות בין 2 ל-9.",
}


def valid(key: str, val) -> bool:
    """הבדיקה הקבועה אחרי שלב ה-AI: רק ערך שעובר אותה נשמר."""
    is_num = isinstance(val, (int, float)) and not isinstance(val, bool)
    if key == "budget_max":
        return is_num and BUDGET_MIN <= val <= BUDGET_MAX
    if key == "vehicle_type":
        return val in CAR_TYPES
    if key == "fuel":
        return val in FUELS
    if key == "min_year":
        return is_num and YEAR_MIN <= val <= time.localtime().tm_year
    if key == "max_km":
        return is_num and val > 0
    if key == "seats":
        return is_num and 2 <= val <= 9
    if key == "gearbox":
        return val in GEARBOX_HE
    return True

EXTRACT_TOOL = {
    "name": "update_profile",
    "description": "עדכון הדרישות של הלקוח לפי ההודעה האחרונה שלו.",
    "input_schema": {
        "type": "object",
        "properties": {
            "budget_max": {"type": ["number", "null"],
                           "description": "תקציב מקסימלי בש\"ח כמספר מלא (150 אלף = 150000). null אם לא נאמר."},
            "vehicle_type": {"type": ["string", "null"],
                             "description": "סוג הרכב, רק אחד מ: קטן, משפחתי, סדאן, SUV "
                                            "(ג'יפ/קרוסאובר/שטח = SUV, מיניוואן/סטיישן = משפחתי, רכב עירוני = קטן). "
                                            "null אם לא נאמר או לא ברור."},
            "gearbox": {"type": ["string", "null"], "enum": ["automatic", "manual", None]},
            "seats": {"type": ["integer", "null"]},
            "min_year": {"type": ["integer", "null"]},
            "max_km": {"type": ["integer", "null"]},
            "brands": {"type": ["array", "null"], "items": {"type": "string"}},
            "replace_brands_models": {"type": "boolean",
                                      "description": "true רק אם הלקוח מחליף יצרנים/דגמים שאמר קודם ('תשנה ל...', "
                                                     "'במקום...', 'רק...'). false אם הוא מוסיף ('גם...') או אם אמר אותם לראשונה."},
            "models": {"type": ["array", "null"], "items": {"type": "string"}},
            "size": {"type": ["string", "null"]},
            "fuel": {"type": ["string", "null"],
                     "description": "סוג הנעה/דלק, רק אחד מ: בנזין, היברידי, פלאג-אין, חשמלי, דיזל. null אם לא נאמר."},
            "color": {"type": ["string", "null"]},
            "notes": {"type": ["string", "null"],
                      "description": "כל דרישה אחרת שלא מתאימה לשדות (למשל: חיסכוני, תא מטען גדול)."},
            "user_asked_question": {"type": "boolean",
                                    "description": "האם הלקוח שאל שאלה או ביקש הסבר/עזרה."},
            "answer": {"type": ["string", "null"],
                       "description": "אם הלקוח שאל שאלה: תשובה קצרה בעברית פשוטה, רק ממה שכתוב במדריך. "
                                      "אם התשובה לא במדריך: null."},
            "answer_source": {"type": ["string", "null"],
                              "description": "הכותרת המדויקת של סעיף המדריך שממנו לקחת את התשובה "
                                             "(הטקסט אחרי ##). null אם אין תשובה."},
        },
        "required": ["user_asked_question"],
    },
}

SYSTEM = """אתה עוזר בבוט טלגרם שאוסף דרישות של אדם שרוצה לקנות רכב. הלקוח לא מבין ברכבים.
תפקידך כאן: לחלץ דרישות מההודעה האחרונה בלבד, דרך הכלי update_profile.
- מלא רק שדות שההודעה אומרת במפורש או משתמעת מהם בבירור; כל השאר null.
- אל תמציא ערכים. אם הלקוח מתקן משהו שאמר קודם, החזר את הערך החדש.
- אם הלקוח שואל שאלה (למשל "מה ההבדל בין היברידי לפלאג-אין?"), ענה **רק מתוך מדריך הקנייה** שמופיע למטה
  בתגית <guide>. כתוב ב-answer תשובה קצרה (עד 4 משפטים) בעברית פשוטה, וב-answer_source את כותרת הסעיף
  המדויקת. אם כמה סעיפים מתאימים, בחר את הסעיף הכי ספציפי לשאלה (למשל "רכב דיזל: מה חשוב לדעת" לשאלה על דיזל).
- אם התשובה לא כתובה במדריך, אל תענה מהידע הכללי שלך: answer=null, answer_source=null, user_asked_question=true.
- לעולם אל תמליץ על דגם מסוים ואל תמציא מחירים.
- אל תעתיק לתשובה את שורות "מקור:" שבמדריך. הן לתיעוד שלנו, לא ללקוח.
- מושבים/גודל/שנתון וכו' הם דרישות נוספות; לעולם אל תתעקש עליהן.
- הילוכים: רק automatic (אוטומטי) או manual (ידני). אם לא נאמר במפורש, null.
- לעולם אל תשתמש בלקוח במילים "חובה" או "רשות".
- מספרים תמיד כמספר מלא: "בערך 100 אלף" = 100000.
- סוג רכב וסוג הנעה רק מהרשימות שבכלי, באותו כתיב בדיוק."""

# ---------------- מדריך הקנייה (מאגר הידע) ----------------
GUIDE_FILE = HERE / "knowledge" / "buying_guide.md"
GUIDE_TEXT = GUIDE_FILE.read_text(encoding="utf-8") if GUIDE_FILE.exists() else ""
# הכותרות של הסעיפים: הבוט חייב לציין אחת מהן כמקור לכל תשובה
GUIDE_SECTIONS = [ln[3:].strip() for ln in GUIDE_TEXT.splitlines() if ln.startswith("## ")]
NO_INFO = ("על זה אין לי מידע במדריך שלנו, ואני לא רוצה לנחש. "
           "כדאי לשאול איש מקצוע, למשל מכון בדיקה, מוסך או סוכן ביטוח.")


def norm(s) -> str:
    return " ".join(str(s or "").replace("#", "").split())


def checked_answer(data: dict) -> tuple[str | None, bool]:
    """הבדיקה הקבועה אחרי שלב ה-AI לתשובות: תשובה נשלחת רק אם המודל ציין סעיף
    שקיים במדריך. מחזיר (תשובה לשליחה או None, האם נדחתה)."""
    if not data.get("user_asked_question") and not data.get("answer"):
        return None, False
    answer, source = data.get("answer"), norm(data.get("answer_source"))
    if answer and source in {norm(h) for h in GUIDE_SECTIONS}:
        return answer, False
    return NO_INFO, bool(answer)   # הייתה תשובה בלי מקור תקין = נדחתה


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


def new_conv_id() -> str:
    """מזהה לשיחה אחת (מתחדש ב-/start וב-/reset): כל שיחה מקבלת שורה משלה ב-Requests."""
    return f"{int(time.time())}{os.urandom(2).hex()}"


def blank() -> dict:
    return {"profile": {}, "summary_sent": False, "last_question": None,
            "messages": [], "confirmed": False, "abandoned": False, "last_activity": 0.0,
            "awaiting_approval": False, "conv_id": new_conv_id()}


def profile_path(chat_id: int) -> Path:
    return PROFILES / f"{chat_id}.json"


def get_session(chat_id: int) -> dict:
    if chat_id not in sessions:
        sessions[chat_id] = blank()
    return sessions[chat_id]


def missing_mandatory(profile: dict) -> list[str]:
    return [k for k in MANDATORY if profile.get(k) in (None, "", [])]


def merge(profile: dict, extracted: dict) -> list[str]:
    """ערכים חדשים (לא null) שעוברים את הבדיקה דורסים ישנים. רשימות מתווספות.
    מחזיר את השדות שנדחו בבדיקה."""
    rejected = []
    for key in list(MANDATORY) + list(OPTIONAL_LABELS):
        val = extracted.get(key)
        if val in (None, "", []):
            continue
        if not valid(key, val):
            rejected.append(key)
            continue
        if key in ("budget_max", "min_year", "max_km", "seats"):
            val = int(val)
        if key in ("brands", "models"):
            if extracted.get("replace_brands_models"):
                profile[key] = sorted(set(val))       # הלקוח החליף: הרשימה החדשה במקום הישנה
            else:
                profile[key] = sorted(set(profile.get(key, [])) | set(val))
        elif key == "notes" and profile.get("notes"):
            if val not in profile["notes"]:
                profile["notes"] += "; " + val
        else:
            profile[key] = val
    return rejected


# אישור הסיכום הוא החלטה קבועה בקוד, לא של המודל: רק הודעה שכולה מילת אישור מהרשימה
APPROVE_WORDS = {
    "מאושר", "מאשר", "מאשרת", "אישור", "אשר", "כן", "נכון", "הכל נכון", "הכול נכון",
    "כן הכל נכון", "כן מאושר", "הכל מאושר", "הכל בסדר", "בסדר", "סבבה", "מצוין",
    "אוקיי", "אוקי", "ok", "okay", "yes",
}


def is_approval(text: str) -> bool:
    cleaned = "".join(ch if ch.isalnum() or ch.isspace() else " " for ch in (text or "").lower())
    return " ".join(cleaned.split()) in APPROVE_WORDS


def format_summary(profile: dict) -> str:
    # בלי המילים "חובה" ו"רשות": הלקוח לא אמור להכיר את החלוקה הזו
    lines = ["הנה מה שהבנתי:", ""]
    lines.append(f"• תקציב מקסימלי: {int(profile['budget_max']):,} ₪")
    lines.append(f"• סוג רכב: {profile['vehicle_type']}")
    lines.append(f"• סוג הנעה: {profile['fuel']}")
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
        lines += extras
    lines += ["", "הכל נכון? כתוב \"מאושר\", או כתוב מה לשנות/להוסיף."]
    return "\n".join(lines)


# ---------------- שיחה עם Claude ----------------
# ---------------- מדידת עלות וזמן (לסעיפים 8 ו-12 בדוח) ----------------
# מחיר לפי מיליון טוקנים, בדולרים. לעדכן אם המחיר בעמוד התמחור של Anthropic משתנה.
PRICE_IN, PRICE_OUT = 0.10, 0.50
CACHE_WRITE_X, CACHE_READ_X = 1.25, 0.10      # מכפילים על מחיר הקלט: כתיבה למטמון / קריאה ממנו
RUNS_LOG = HERE / "runs_log.csv"
LAST_USAGE: dict = {}


def record_usage(usage) -> None:
    """שומר את כמות הטוקנים של הקריאה האחרונה ל-Claude ומחשב את העלות שלה."""
    u = {
        "input": getattr(usage, "input_tokens", 0) or 0,
        "cache_write": getattr(usage, "cache_creation_input_tokens", 0) or 0,
        "cache_read": getattr(usage, "cache_read_input_tokens", 0) or 0,
        "output": getattr(usage, "output_tokens", 0) or 0,
    }
    u["cost_usd"] = (u["input"] * PRICE_IN + u["cache_write"] * PRICE_IN * CACHE_WRITE_X
                     + u["cache_read"] * PRICE_IN * CACHE_READ_X + u["output"] * PRICE_OUT) / 1_000_000
    LAST_USAGE.clear()
    LAST_USAGE.update(u)


def log_run(chat_id: int, seconds: float, errors: list) -> None:
    """שורה לכל הודעה: מתי, כמה זמן לקח, כמה טוקנים ועלות. בלי תוכן ההודעה."""
    new = not RUNS_LOG.exists()
    try:
        with RUNS_LOG.open("a", encoding="utf-8") as f:
            if new:
                f.write("time,chat_id,seconds,input,cache_write,cache_read,output,cost_usd,errors\n")
            u = LAST_USAGE or {"input": 0, "cache_write": 0, "cache_read": 0, "output": 0, "cost_usd": 0}
            f.write(f"{time.strftime('%Y-%m-%d %H:%M:%S')},{chat_id},{seconds:.2f},{u['input']},"
                    f"{u['cache_write']},{u['cache_read']},{u['output']},{u['cost_usd']:.6f},"
                    f"{' '.join(errors)}\n")
    except Exception as e:
        log.warning("Could not write runs log: %s", type(e).__name__)


async def extract(session: dict, text: str) -> dict:
    context = {
        "דרישות שכבר נאספו": session["profile"],
        "השאלה האחרונה שהבוט שאל": session["last_question"],
        "הבוט כבר שלח סיכום ללקוח": session["summary_sent"],
    }
    msg = await client.messages.create(
        model=MODEL,
        max_tokens=800,
        # המדריך קבוע, ולכן נשמר במטמון (prompt caching) וזול יותר בכל הודעה
        system=[
            {"type": "text", "text": SYSTEM},
            {"type": "text", "text": f"<guide>\n{GUIDE_TEXT}\n</guide>",
             "cache_control": {"type": "ephemeral"}},
        ],
        tools=[EXTRACT_TOOL],
        tool_choice={"type": "tool", "name": "update_profile"},
        messages=[{
            "role": "user",
            "content": f"הקשר:\n{json.dumps(context, ensure_ascii=False)}\n\nהודעת הלקוח:\n{text}",
        }],
    )
    record_usage(msg.usage)
    for block in msg.content:
        if block.type == "tool_use":
            return block.input
    return {"user_asked_question": False}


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
    all_messages = " | ".join(session.get("messages", []))[-2000:]
    # שורת Requests במבנה המוסכם עם תהליכים 2 ו-4.
    # complete = כל שדות החובה ידועים ועברו בדיקה; אחרת incomplete.
    req_status = "incomplete" if missing else "complete"
    notes = all_messages if missing else (profile.get("notes") or all_messages)
    request = {
        "conv_id": session.setdefault("conv_id", new_conv_id()),   # לא נכתב לגיליון; קובע לאיזו שורה לכתוב
        "budget_max": profile.get("budget_max"),
        "car_type": profile.get("vehicle_type"),
        "fuel": profile.get("fuel"),
        "min_year": profile.get("min_year"),
        "max_km": profile.get("max_km"),
        "brands": ";".join(profile.get("brands", [])),
        "notes": notes,
        "status": req_status,
    }
    run = {
        "run_id": f"p1-{time.strftime('%Y%m%d-%H%M%S')}-{os.urandom(2).hex()}",
        "errors": ", ".join(session.get("last_errors", [])),
    }
    payload = {
        "secret": SHEETS_SECRET,
        "chat_id": str(chat_id),
        "status": status,
        "missing": [MANDATORY_LABELS[k] for k in missing],
        "last_message": last_message,
        "all_messages": all_messages,
        "profile": {**profile, "gearbox": GEARBOX_HE.get(profile.get("gearbox"), profile.get("gearbox"))},
        "request": request,
        "run": run,
    }
    try:
        await asyncio.to_thread(_post_sheet, payload)
    except Exception as e:  # לא מדפיסים את הכתובת: היא חצי-סודית
        log.warning("Sheets sync failed: %s", type(e).__name__)


# ---------------- טלגרם ----------------
WELCOME = (
    "שלום! אני car finder, הבוט שעומד לרשותך כדי למצוא את רכב חלומותיך! "
    "אנא כתבו לי אילו דרישות או צרכים אתם רוצים ברכב החדש שלכם, ואני כבר אעשה את השאר."
)


async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    sessions[update.effective_chat.id] = blank()
    await update.message.reply_text(WELCOME)


async def reset(update: Update, context: ContextTypes.DEFAULT_TYPE):
    sessions[update.effective_chat.id] = blank()
    await update.message.reply_text("התחלנו מחדש. ספר לי איזה רכב אתה מחפש.")


async def on_message(update: Update, context: ContextTypes.DEFAULT_TYPE):
    LAST_USAGE.clear()
    started = time.perf_counter()
    await handle_message(update)
    session = get_session(update.effective_chat.id)
    # זמן מהגעת ההודעה ועד שהבוט סיים לענות (בלי השמירה לגיליון)
    log_run(update.effective_chat.id, time.perf_counter() - started, session.get("last_errors", []))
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
                s["last_errors"] = []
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
    # אישור נחשב רק כתגובה ישירה לסיכום: ההודעה הקודמת של הבוט חייבת להיות הסיכום
    was_awaiting = session.get("awaiting_approval", False)
    session["awaiting_approval"] = False

    try:
        data = await extract(session, text)
    except Exception:
        log.exception("Claude call failed")
        session["last_errors"] = ["claude_api_error"]
        await update.message.reply_text("משהו השתבש אצלי, אפשר לנסות שוב בעוד רגע?")
        return

    profile = session["profile"]
    before = json.dumps(profile, sort_keys=True)
    rejected = merge(profile, data)
    session["last_errors"] = [f"{k} rejected" for k in rejected]
    answer, answer_rejected = checked_answer(data)
    if answer_rejected:
        session["last_errors"].append("answer_not_from_guide")
    changed = json.dumps(profile, sort_keys=True) != before
    if changed:
        session["confirmed"] = False

    # הודעה בלי שום מידע ("היי") בתחילת שיחה: הודעת פתיחה במקום "לא הצלחתי להבין"
    if not changed and not rejected and not answer and not profile:
        await update.message.reply_text(WELCOME)
        return

    if answer:
        await update.message.reply_text(answer)

    # ערך שנכשל בבדיקה הקבועה: מסבירים ללקוח ושואלים שוב
    if rejected:
        await update.message.reply_text(" ".join(REJECT_MSG.get(k, "") for k in rejected).strip())

    missing = missing_mandatory(profile)
    if missing:
        session["summary_sent"] = False
        key = missing[0]
        session["last_question"] = MANDATORY[key]
        prefix = "" if (changed or rejected or answer) else "לא הצלחתי להבין. "
        await update.message.reply_text(prefix + MANDATORY[key])
        return

    # כל דרישות החובה קיימות
    if is_approval(text) and session.get("confirmed") and not changed and not answer:
        await update.message.reply_text("הדרישות כבר שמורות ✅ אפשר לשנות או להוסיף דברים, או /reset להתחלה חדשה.")
        return

    if is_approval(text) and was_awaiting and session["summary_sent"] and not changed:
        profile_path(chat_id).write_text(
            json.dumps(profile, ensure_ascii=False, indent=2), encoding="utf-8")
        session["last_question"] = None
        session["confirmed"] = True
        await update.message.reply_text(
            "מעולה, שמרתי את הדרישות! ✅ בשלב הבא נחפש עבורך רכבים מתאימים.\n"
            "אפשר להוסיף או לשנות דברים בכל עת, או /reset להתחלה חדשה.")
        return

    if data.get("user_asked_question") and not changed and session.get("confirmed"):
        return  # הדרישות כבר מאושרות; ענינו על שאלה ואין מה לאשר שוב

    # אחרי תשובה לשאלה שולחים שוב את הסיכום, כדי שהאישור הבא יהיה תגובה אליו
    session["summary_sent"] = True
    session["awaiting_approval"] = True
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

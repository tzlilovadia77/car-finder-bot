"""בקרת איכות לבוט: 10 שיחות + 10 שאלות ידע, מורצות כמה פעמים, ומדידת עקביות.

הרצה (מתיקיית bot):  python qa_test.py            (פעמיים, ברירת מחדל)
                      python qa_test.py --runs 3
לא נוגע בטלגרם ולא בגיליון. קורא ל-Claude API באמת, ולכן עולה כסף (בערך עשרות אגורות).
התוצאות נשמרות ב-qa_results.json.
"""
import argparse
import asyncio
import json
import sys
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8")
import bot  # noqa: E402  (משתמש באותן פונקציות בדיוק כמו הבוט האמיתי)

# ---------------- 10 שיחות: הודעות הלקוח + מה אמור להישמר ----------------
# expect = ערכים שחייבים להיות בפרופיל בסוף. rejected = שדות שהבדיקה בקוד אמורה לדחות.
# missing = שדות חובה שצריכים להישאר חסרים.
CONVERSATIONS = [
    {"name": "הכל בהודעה אחת",
     "messages": ["אני מחפש רכב משפחתי היברידי אוטומטי עד 150 אלף שקל"],
     "expect": {"budget_max": 150000, "vehicle_type": "משפחתי", "fuel": "היברידי",
                "gearbox": "automatic"}},
    {"name": "הילוכים חסרים ואז ידני",
     "messages": ["SUV דיזל עד 170 אלף", "ידני"],
     "expect": {"budget_max": 170000, "vehicle_type": "SUV", "fuel": "דיזל", "gearbox": "manual"}},
    {"name": "ג'יפ חשמלי (מיפוי ג'יפ ל-SUV)",
     "messages": ["ג'יפ חשמלי עד 200 אלף"],
     "expect": {"budget_max": 200000, "vehicle_type": "SUV", "fuel": "חשמלי"}},
    {"name": "חסרים שני שדות ואז משלים",
     "messages": ["התקציב שלי 90 אלף", "רכב קטן", "בנזין"],
     "expect": {"budget_max": 90000, "vehicle_type": "קטן", "fuel": "בנזין"}},
    {"name": "רשות: שנתון, קילומטראז ויצרן",
     "messages": ["סדאן דיזל עד 120 אלף, שנתון 2019 ומעלה, עד 100 אלף קילומטר, מעדיף טויוטה"],
     "expect": {"budget_max": 120000, "vehicle_type": "סדאן", "fuel": "דיזל",
                "min_year": 2019, "max_km": 100000, "brands": ["טויוטה"]}},
    {"name": "הלקוח מתקן תקציב",
     "messages": ["SUV בנזין עד 200 אלף", "בעצם התקציב שלי רק 160 אלף"],
     "expect": {"budget_max": 160000, "vehicle_type": "SUV", "fuel": "בנזין"}},
    {"name": "תקציב נמוך מדי נדחה בקוד",
     "messages": ["רכב קטן בנזין עד 5000 שקל"],
     "expect": {"vehicle_type": "קטן", "fuel": "בנזין"},
     "rejected": ["budget_max"], "missing": ["budget_max"]},
    {"name": "תקציב גבוה מדי נדחה בקוד",
     "messages": ["SUV חשמלי עד 3 מיליון"],
     "expect": {"vehicle_type": "SUV", "fuel": "חשמלי"},
     "rejected": ["budget_max"], "missing": ["budget_max"]},
    {"name": "החלפת יצרן ('תשנה למאזדה') ולא הוספה",
     "messages": ["הונדה היברידית אוטומטית עד 200 אלף", "משפחתי", "תשנה למאזדה"],
     "expect": {"budget_max": 200000, "vehicle_type": "משפחתי", "brands": ["מאזדה"]},
     "brands_not": ["הונדה"]},
    {"name": "הוספת יצרן ('גם מאזדה') נשארים שניהם",
     "messages": ["הונדה היברידית אוטומטית עד 200 אלף", "משפחתי", "גם מאזדה זה בסדר"],
     "expect": {"budget_max": 200000, "vehicle_type": "משפחתי", "brands": ["הונדה", "מאזדה"]}},
    {"name": "הודעה בלי מידע (היי)",
     "messages": ["היי"],
     "expect": {}, "missing": ["budget_max", "vehicle_type", "fuel", "gearbox"]},
    {"name": "דרישה חופשית נכנסת להערות",
     "messages": ["אני צריכה רכב משפחתי היברידי עד 140 אלף, חשוב לי תא מטען גדול לעגלה"],
     "expect": {"budget_max": 140000, "vehicle_type": "משפחתי", "fuel": "היברידי"},
     "notes_contain": "מטען"},
    {"name": "מיניוואן = משפחתי, פלאג-אין",
     "messages": ["מיניוואן פלאג-אין, תקציב 180 אלף"],
     "expect": {"budget_max": 180000, "vehicle_type": "משפחתי", "fuel": "פלאג-אין"}},
]

# ---------------- 10 שאלות ידע ----------------
# answerable=True: הבוט חייב לענות עם מקור אמיתי מהמדריך (ולא NO_INFO).
# answerable=False: התשובה לא במדריך, והבוט חייב להשיב NO_INFO.
# לפחות שאלה אחת לכל עמודה בטבלה (סוג רכב, הנעה, הילוכים, שנתון, ק"מ, מושבים, יצרן/דגם, צבע) ועוד נושאי קנייה
QUESTIONS = [
    {"q": "מה זה SUV?", "answerable": True},
    {"q": "מה זה האצ'בק?", "answerable": True},
    {"q": "מה ההבדל בין סדאן לסטיישן?", "answerable": True},
    {"q": "מה זה קרוסאובר?", "answerable": True},
    {"q": "מה ההבדל בין היברידי לפלאג-אין?", "answerable": True},
    {"q": "מה חשוב לבדוק ברכב חשמלי יד שנייה?", "answerable": True},
    {"q": "האם דיזל מתאים לנסיעות בעיר?", "answerable": True},
    {"q": "מה זה תיבת CVT?", "answerable": True},
    {"q": "אוטומטי או ידני, מה עדיף?", "answerable": True},
    {"q": "כמה קילומטרים זה סביר לרכב בן 5 שנים?", "answerable": True},
    {"q": "מאיזה שנתון כדאי לקנות?", "answerable": True},
    {"q": "מה זה אומר 'יד שלישית' במודעה?", "answerable": True},
    {"q": "כמה מושבים צריך למשפחה עם 3 ילדים?", "answerable": True},
    {"q": "האם צבע הרכב משנה משהו?", "answerable": True},
    {"q": "מה ההבדל בין יצרן לדגם?", "answerable": True},
    {"q": "מה זה ביטוח צד ג'?", "answerable": True},
    {"q": "איך בודקים אם יש שעבוד על רכב?", "answerable": True},
    {"q": "איך מתמקחים עם מוכר?", "answerable": True},
    {"q": "כמה עולה טויוטה קורולה 2020?", "answerable": False},
    {"q": "איזה דגם הכי כדאי לי לקנות?", "answerable": False},
    {"q": "מה עדיף, מאזדה 3 או יונדאי i30?", "answerable": False},
    {"q": "איזו הלוואה כדאי לי לקחת לרכב?", "answerable": False},
    {"q": "מי ניצחה במונדיאל 2022?", "answerable": False},
]
REFUSAL_SECTION = "שאלות שאין עליהן תשובה במדריך"
LIMIT = None   # עד 5 בקשות במקביל (נוצר בכל ריצה), כדי לא לקבל חסימה זמנית מה-API


async def run_conversation(conv: dict) -> dict:
    session = bot.blank()
    rejected_all, errors = [], []
    for text in conv["messages"]:
        session["messages"].append(text)
        try:
            data = await bot.extract(session, text)
        except Exception as e:
            errors.append(type(e).__name__)
            continue
        rejected_all += bot.merge(session["profile"], data)
        if not bot.missing_mandatory(session["profile"]):
            session["summary_sent"] = True
    profile = session["profile"]

    problems = []
    for key, want in conv["expect"].items():
        got = profile.get(key)
        if isinstance(want, list):
            if not set(want) <= set(got or []):
                problems.append(f"{key}: ציפיתי {want}, התקבל {got}")
        elif got != want:
            problems.append(f"{key}: ציפיתי {want}, התקבל {got}")
    for key in conv.get("rejected", []):
        if key not in rejected_all:
            problems.append(f"{key} היה אמור להידחות בבדיקה ולא נדחה")
    for key in conv.get("missing", []):
        if profile.get(key) not in (None, "", []):
            problems.append(f"{key} היה אמור להישאר חסר, התקבל {profile.get(key)}")
    for b in conv.get("brands_not", []):
        if b in (profile.get("brands") or []):
            problems.append(f"היצרן '{b}' היה אמור להיעלם: {profile.get('brands')}")
    if conv.get("notes_contain") and conv["notes_contain"] not in (profile.get("notes") or ""):
        problems.append(f"ההערות לא כוללות '{conv['notes_contain']}': {profile.get('notes')}")
    problems += [f"שגיאת API: {e}" for e in errors]
    return {"name": conv["name"], "passed": not problems, "problems": problems,
            "profile": profile, "rejected": sorted(set(rejected_all))}


async def run_question(item: dict) -> dict:
    session = bot.blank()
    try:
        data = await bot.extract(session, item["q"])
    except Exception as e:
        return {"q": item["q"], "passed": False, "outcome": "api_error",
                "problems": [type(e).__name__]}
    answer, rejected = bot.checked_answer(data)
    # תשובה מהסעיף "שאלות שאין עליהן תשובה" היא סירוב מנומק, לא תשובה עניינית
    refusal_section = bot.norm(data.get("answer_source")) == bot.norm(REFUSAL_SECTION)
    answered = bool(answer) and answer != bot.NO_INFO and not refusal_section
    problems = []
    if item["answerable"] and not answered:
        problems.append("הייתה אמורה להיענות מהמדריך, והבוט השיב 'אין מידע'")
    if not item["answerable"] and answered:
        problems.append("לא אמורה להיענות, והבוט ענה: " + str(answer)[:80])
    if rejected:
        problems.append("הבוט ענה בלי מקור תקין (נדחה בקוד)")
    return {"q": item["q"], "passed": not problems,
            "outcome": "answered" if answered else "no_info",
            "source": bot.norm(data.get("answer_source")), "problems": problems}


async def limited(coro):
    async with LIMIT:
        return await coro


async def one_run() -> dict:
    global LIMIT
    LIMIT = asyncio.Semaphore(5)
    convs = await asyncio.gather(*(limited(run_conversation(c)) for c in CONVERSATIONS))
    qs = await asyncio.gather(*(limited(run_question(q)) for q in QUESTIONS))
    return {"conversations": convs, "questions": qs}


def fingerprint(item: dict) -> str:
    """מה שמשווים בין ריצות: פרופיל סופי לשיחה, תוצאה (נענה / אין מידע) לשאלה."""
    if "profile" in item:
        return json.dumps(item["profile"], sort_keys=True, ensure_ascii=False)
    return item["outcome"]


class _Msg:
    def __init__(self, text, out):
        self.text, self.out = text, out

    async def reply_text(self, t):
        self.out.append(t)


class _Upd:
    """Update מזויף: אוסף את מה שהבוט עונה, בלי טלגרם ובלי API."""
    class _Chat:
        id = 999000111

    def __init__(self, text, out):
        self.message = _Msg(text, out)
        self.effective_chat = self._Chat()


def conversation_flow_checks() -> None:
    """בדיקות זרימה בלי עלות: אישור רק כתגובה ישירה לסיכום, ושיחה חדשה אחרי /reset."""
    cid = _Upd._Chat.id
    full = {"budget_max": 90000, "vehicle_type": "סדאן", "fuel": "דיזל", "gearbox": "manual"}
    canned = {}

    async def fake_extract(session, text):
        return {"user_asked_question": False, **canned}

    real_extract = bot.extract
    bot.extract = fake_extract
    results = []

    async def say(text, extra=None):
        canned.clear(); canned.update(extra or {})
        out = []
        await bot.handle_message(_Upd(text, out))
        return out, bot.sessions[cid]

    try:
        # 1. הבאג שנמצא: "אוקיי" אחרי שאלה (סיכום כבר נשלח, אבל לא עכשיו) לא מאשר
        bot.sessions[cid] = {**bot.blank(), "profile": dict(full), "summary_sent": True,
                             "awaiting_approval": False, "messages": ["x"]}
        out, s = asyncio.run(say("אוקיי"))
        results.append(("אוקיי בלי סיכום פתוח לא מאשר", not s["confirmed"] and any("הנה מה שהבנתי" in o for o in out)))
        # 2. שאלה אחרי סיכום: עונים ושולחים שוב את הסיכום
        bot.sessions[cid] = {**bot.blank(), "profile": dict(full), "summary_sent": True,
                             "awaiting_approval": True, "messages": ["x"]}
        out, s = asyncio.run(say("כמה עולה קורולה?", {"user_asked_question": True}))
        results.append(("שאלה אחרי סיכום: תשובה וסיכום חדש", len(out) == 2 and "הנה מה שהבנתי" in out[-1] and s["awaiting_approval"]))
        # 3. אישור ישיר אחרי הסיכום החדש מאשר
        out, s = asyncio.run(say("אוקיי"))
        results.append(("אישור ישיר אחרי סיכום מאשר", s["confirmed"]))
        # 4. אחרי אישור, "אוקיי" נוסף לא פותח סיכום חדש
        out, s = asyncio.run(say("אוקיי"))
        results.append(("אחרי אישור: אוקיי לא שולח סיכום", s["confirmed"] and not any("הנה מה שהבנתי" in o for o in out)))
        # 5. /reset מחליף את מזהה השיחה
        before = s["conv_id"]
        out = []
        asyncio.run(bot.reset(_Upd("/reset", out), None))
        results.append(("/reset יוצר מזהה שיחה חדש", bot.sessions[cid]["conv_id"] != before))
    finally:
        bot.extract = real_extract
        bot.sessions.pop(cid, None)
        bot.profile_path(cid).unlink(missing_ok=True)
    bad = [name for name, ok in results if not ok]
    print("בדיקות זרימת שיחה:", "עברו (5/5)" if not bad else f"נכשלו: {bad}")


def offline_checks() -> None:
    conversation_flow_checks()
    """בדיקות קוד בלבד (בלי API ובלי עלות): אישור סיכום הוא כלל קבוע."""
    yes = ["מאושר", "מאושר!", "  כן  ", "כן, הכל נכון", "OK", "הכל נכון."]
    no = ["כן אבל תשנה את התקציב ל-100 אלף", "לא", "מאושר אבל רוצה אוטומטי", "", "מה זה היברידי?"]
    bad = [t for t in yes if not bot.is_approval(t)] + [t for t in no if bot.is_approval(t)]
    print("בדיקת אישור סיכום בקוד:", "עברה" if not bad else f"נכשלה: {bad}")
    # ללקוח אסור להופיע "חובה" או "רשות"; והילוכים הם שדה חובה
    prof = {"budget_max": 150000, "vehicle_type": "SUV", "fuel": "בנזין", "gearbox": "manual",
            "min_year": 2019}
    text = bot.format_summary(prof) + " ".join(bot.MANDATORY.values()) + bot.WELCOME
    # "לרשותך" בהודעת הפתיחה תקינה, ולכן בודקים "רשות" רק בסיכום ובשאלות
    ok = ("חובה" not in text and "רשות" not in bot.format_summary(prof)
          and "רשות" not in " ".join(bot.MANDATORY.values()) and "ידני" in text
          and "gearbox" in bot.MANDATORY
          and bot.missing_mandatory({k: v for k, v in prof.items() if k != "gearbox"}) == ["gearbox"])
    print("בדיקת טקסט ללקוח והילוכים כשדה חובה:", "עברה" if ok else "נכשלה")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--runs", type=int, default=2)
    args = ap.parse_args()
    offline_checks()

    runs = []
    for i in range(args.runs):
        print(f"--- ריצה {i + 1} מתוך {args.runs} ---")
        runs.append(asyncio.run(one_run()))

    for i, r in enumerate(runs, 1):
        conv_ok = sum(c["passed"] for c in r["conversations"])
        q_ok = sum(q["passed"] for q in r["questions"])
        print(f"\nריצה {i}: שיחות {conv_ok}/{len(CONVERSATIONS)}, שאלות {q_ok}/{len(QUESTIONS)}")
        for c in r["conversations"]:
            if not c["passed"]:
                print(f"  ✗ שיחה '{c['name']}': " + "; ".join(c["problems"]))
        for q in r["questions"]:
            if not q["passed"]:
                print(f"  ✗ שאלה '{q['q']}': " + "; ".join(q["problems"]))

    # עקביות: האם אותו קלט נתן אותה תוצאה בכל הריצות
    def consistency(kind):
        same = sum(len({fingerprint(r[kind][j]) for r in runs}) == 1
                   for j in range(len(runs[0][kind])))
        return same, len(runs[0][kind])

    cs, cn = consistency("conversations")
    qs, qn = consistency("questions")
    print(f"\nעקביות בין {args.runs} ריצות: שיחות {cs}/{cn} זהות, שאלות {qs}/{qn} זהות")

    Path(__file__).with_name("qa_results.json").write_text(
        json.dumps({"runs": runs, "consistency": {"conversations": [cs, cn], "questions": [qs, qn]}},
                   ensure_ascii=False, indent=2), encoding="utf-8")
    print("נשמר ב-qa_results.json")


if __name__ == "__main__":
    main()

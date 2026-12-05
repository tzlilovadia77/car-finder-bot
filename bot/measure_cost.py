"""מדידת עלות וזמן תגובה אמיתיים של הבוט (לסעיף 12, עלות ההפעלה, ולנספח ב).

הרצה (מתיקיית bot):  python measure_cost.py            (3 שיחות, ברירת מחדל)
                      python measure_cost.py --convs 5
מריץ שיחה טיפוסית מלאה מול Claude (בלי טלגרם ובלי גיליון), סופר טוקנים לפי מה שה-API מחזיר,
ומחשב עלות לפי המחירים שב-bot.py. עולה כמה סנטים. התוצאות נשמרות ב-cost_results.json.
"""
import argparse
import asyncio
import json
import sys
import time
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8")
import bot  # noqa: E402

# שיחה טיפוסית: פתיחה, דרישות, שאלה מהמדריך, השלמת חובה, אישור
CONVERSATION = [
    "היי",
    "אני מחפשת ג'יפ היברידי עד 150 אלף, משנת 2019 ומעלה",
    "מה ההבדל בין היברידי לפלאג-אין?",
    "אוטומטי",
    "מאושר",
]


async def one_conversation() -> list[dict]:
    session = bot.blank()
    rows = []
    for text in CONVERSATION:
        session["messages"].append(text)
        started = time.perf_counter()
        data = await bot.extract(session, text)
        seconds = time.perf_counter() - started
        bot.merge(session["profile"], data)
        if not bot.missing_mandatory(session["profile"]):
            session["summary_sent"] = True
        rows.append({"message": text, "seconds": round(seconds, 2), **bot.LAST_USAGE})
    return rows


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--convs", type=int, default=3)
    args = ap.parse_args()

    convs = []
    for i in range(args.convs):
        rows = asyncio.run(one_conversation())
        convs.append(rows)
        cost = sum(r["cost_usd"] for r in rows)
        secs = [r["seconds"] for r in rows]
        print(f"שיחה {i + 1}: {len(rows)} הודעות, עלות {cost:.5f}$, "
              f"זמן תגובה ממוצע {sum(secs) / len(secs):.2f} שניות (מקסימום {max(secs):.2f})")
        for r in rows:
            print(f"   {r['message'][:30]:<30} {r['seconds']:>5}s  in={r['input']} "
                  f"cache_write={r['cache_write']} cache_read={r['cache_read']} out={r['output']} "
                  f"cost={r['cost_usd']:.5f}$")

    all_rows = [r for c in convs for r in c]
    per_msg = sum(r["cost_usd"] for r in all_rows) / len(all_rows)
    per_conv = per_msg * len(CONVERSATION)
    # הקריאה הראשונה כותבת את המדריך למטמון (יקר יותר); אחריה, תוך 5 דקות, קוראים ממנו (זול)
    first = convs[0][0]["cost_usd"]
    summary = {
        "messages_per_conversation": len(CONVERSATION),
        "avg_cost_per_message_usd": round(per_msg, 6),
        "avg_cost_per_conversation_usd": round(per_conv, 5),
        "cost_100_conversations_usd": round(per_conv * 100, 3),
        "cost_100_messages_usd": round(per_msg * 100, 4),
        "first_message_with_cache_write_usd": round(first, 6),
        "avg_seconds_per_message": round(sum(r["seconds"] for r in all_rows) / len(all_rows), 2),
        "max_seconds_per_message": max(r["seconds"] for r in all_rows),
        "prices_per_million_tokens": {"input": bot.PRICE_IN, "output": bot.PRICE_OUT,
                                      "cache_write_x": bot.CACHE_WRITE_X, "cache_read_x": bot.CACHE_READ_X},
        "model": bot.MODEL,
        "measured_at": time.strftime("%Y-%m-%d %H:%M"),
    }
    print("\nסיכום:", json.dumps(summary, ensure_ascii=False, indent=2))
    Path(__file__).with_name("cost_results.json").write_text(
        json.dumps({"summary": summary, "conversations": convs}, ensure_ascii=False, indent=2),
        encoding="utf-8")
    print("נשמר ב-cost_results.json")


if __name__ == "__main__":
    main()

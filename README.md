# My app
<!-- Claude: when the app is published, replace this whole starter note with the app's name,
     one sentence on what it does, and the public link. -->
> **Workshop starter** (BGU Claude Code evening workshop). Download: green **Code** button →
> **Download ZIP**, or https://github.com/dcodish/my-studio-starter/archive/refs/heads/main.zip.
> Extract it, then in the Claude app open the **Code** tab and pick the folder
> `my-studio-starter-main`. No Git needed.

**What it is:** בוט טלגרם שמתשאל לקוח ומחלץ ממנו דרישות לרכב (חובה: תקציב, סוג רכב, הילוכים; רשות: שנתון, ק"מ, יצרן ועוד), ועונה על שאלות בעברית פשוטה. `index.html` הוא דמו בדפדפן.

## הרצת הבוט
1. התקיני Python מ-python.org (סמני "Add python to PATH").
2. בטלגרם דברי עם `@BotFather`, שלחי `/newbot`, וקבלי טוקן.
3. צרי מפתח ב-console.anthropic.com.
4. בתיקיית `bot`: העתיקי `.env.example` ל-`.env` ומלאי את שני הערכים.
5. הריצי:
```
cd bot
pip install -r requirements.txt
python bot.py
```
6. פתחי את הבוט בטלגרם ושלחי /start. הפרופילים נשמרים ב-`bot/profiles/`.

**Link:**

**How to open it:** double-click `index.html`, or open the link on any phone.

## Project structure
| File | What it is |
|---|---|
| `docs/REQUIREMENTS.md` | What the app must do and why: R1, R2, R3, each with an acceptance test |
| `docs/ARCHITECTURE.md` | How it is built: parts of the page, data, decisions |
| `docs/PLAN.md` | Build steps, each tied to a requirement |
| `CHANGELOG.md` | What changed, and when |
| `CLAUDE.md` | Instructions for Claude on how to work with all of the above |
| `index.html` | The app |
| `IDEAS.md` | The workshop's idea menu |
| `PROMPTS.md` | The prompt for each round of the workshop |
| `BONUS.md` | Ideas for the open work hour |

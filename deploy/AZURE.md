# העברת הבוט לשרת ב-Azure

אחרי ההעברה הבוט עונה גם כשהמחשב כבוי. הגיליון וה-Apps Script לא משתנים.

## שלב 1: ליצור את השרת
ב-[portal.azure.com](https://portal.azure.com): לחפש **Virtual machines**, ואז **Create** ← **Virtual machine**.

| שדה | מה לבחור |
|---|---|
| Subscription | Azure for Students |
| Resource group | Create new, בשם `carbot` |
| Virtual machine name | `carbot` |
| Region | אזור באירופה. אם מופיעה שגיאה שהאזור או הגודל לא זמינים, לנסות אזור אחר |
| Availability options | No infrastructure redundancy required |
| Image | Ubuntu Server 24.04 LTS, x64 |
| Run with Azure Spot discount | לא מסומן (שרת Spot עלול להיעצר) |
| Size | **B1s** או **B2ats v2**, הגדלים שכלולים בחינם. לא להשאיר ברירת מחדל אחרת |
| Authentication type | SSH public key |
| Username | `azureuser` |
| SSH public key source | Generate new key pair, בשם `carbot_key` |
| Public inbound ports | Allow selected ports: SSH (22) בלבד |

בלשונית **Disks**: לבחור Standard SSD.
בלשונית **Management**: לוודא ש-**Auto-shutdown כבוי**. אחרת השרת ייכבה כל ערב.

ללחוץ **Review + create**, לבדוק את המחיר שמוצג, ואז **Create** ו-**Download private key**.
הקובץ `carbot_key.pem` יורד פעם אחת בלבד. הוא סודי: לא לשלוח ולא להעלות ל-GitHub.

בסיום: **Go to resource**, ולהעתיק את **Public IP address**.

## שלב 2: לעצור את הבוט במחשב
רק עותק אחד יכול לרוץ. לסגור את החלון שבו הבוט רץ (או `Ctrl+C`).

## שלב 3: להתקין
ב-PowerShell, מתוך תיקיית `my-studio-starter`, עם הכתובת שהועתקה במקום `1.2.3.4`:

```powershell
powershell -ExecutionPolicy Bypass -File deploy\deploy.ps1 -Ip 1.2.3.4 -Key "$HOME\Downloads\carbot_key.pem"
```

בסוף צריך להופיע: `OK: the bot is running on the server`.

אם מופיע `Connection timed out`: ה-WiFi של האוניברסיטה חוסם את החיבור לשרת. להתחבר לנקודה חמה מהטלפון ולנסות שוב. זה נוגע רק להתקנה ולעדכון, לא לשימוש בבוט.

## שלב 4: לבדוק
1. לשלוח `/start` לבוט ולקבל תשובה.
2. לכבות את המחשב ולשלוח הודעה מהטלפון. אם הבוט עונה, ההעברה הצליחה.

מעכשיו **לא להפעיל את `bot.py` במחשב** כל עוד השרת פעיל.

## פקודות שימושיות
| מה | פקודה |
|---|---|
| להתחבר לשרת | `ssh -i "$HOME\Downloads\carbot_key.pem" azureuser@1.2.3.4` |
| מצב הבוט (בשרת) | `systemctl status carbot` |
| 50 שורות לוג אחרונות (בשרת) | `sudo journalctl -u carbot -n 50 --no-pager` |
| לעצור את הבוט (בשרת) | `sudo systemctl stop carbot` |
| לעדכן אחרי שינוי בקוד (במחשב) | אותה פקודה משלב 3. השיחות שבשרת נשמרות |

הבוט עולה לבד אחרי תקלה או הפעלה מחדש של השרת.

## אחרי קבלת הציון
ב-Azure: **Resource groups** ← `carbot` ← **Delete resource group**. זה מוחק את השרת וכל מה שבו.

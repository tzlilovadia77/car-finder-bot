/**
 * קוד ל-Google Apps Script. מדביקים אותו בגיליון (Extensions > Apps Script).
 * הבוט שולח לכאן כל הודעה של לקוח, והקוד:
 *  1. מעדכן שורה אחת לכל לקוח בלשונית "לקוחות" (תצוגה בעברית).
 *  2. מעדכן שורה אחת לכל לקוח בלשונית "Requests" (המבנה המוסכם עם תהליכים 2 ו-4).
 *  3. מוסיף שורה ל-"יומן" (כל הודעה) ול-"RunLog" (כל הרצה של תהליך 1).
 */
const SECRET = 'PUT_THE_SAME_SECRET_AS_IN_ENV_HERE';   // חייב להיות זהה ל-SHEETS_SECRET ב-bot/.env

const HEADERS = [
  'עודכן', 'מזהה לקוח', 'סטטוס',
  'תקציב מקסימלי (חובה)', 'סוג רכב (חובה)', 'הילוכים (חובה)',
  'מושבים', 'שנתון מינימלי', 'ק"מ מקסימלי', 'יצרנים', 'דגמים',
  'גודל', 'סוג הנעה (חובה)', 'צבע', 'הערות', 'הודעה אחרונה', 'כל הודעות הלקוח', 'מספר בקשה'
];
// שמות וסדר בדיוק כמו בתוכנית הצוות. לא לשנות: תהליכים 2 ו-4 מחפשים עמודות לפי שם.
const REQ_HEADERS = ['request_id', 'chat_id', 'created_at', 'budget_max', 'car_type', 'fuel',
                     'min_year', 'max_km', 'brands', 'notes', 'status'];
const RUN_HEADERS = ['run_id', 'process', 'started_at', 'input', 'rows_in', 'rows_out', 'errors'];
const MISSING = '❌ לא נענה';

function doPost(e) {
  const data = JSON.parse(e.postData.contents);
  if (data.secret !== SECRET) {
    return out({ ok: false, error: 'unauthorized' });
  }
  const lock = LockService.getScriptLock();
  lock.waitLock(20000);
  try {
    const ss = SpreadsheetApp.getActiveSpreadsheet();
    const requestId = data.request ? writeRequest(ss, data) : '';
    writeCustomers(ss, data, requestId);
    if (data.run) {
      const runLog = getSheet(ss, 'RunLog', RUN_HEADERS, false);
      runLog.appendRow([data.run.run_id, '1', new Date(), 'request_id=' + requestId,
                        1, requestId ? 1 : 0, data.run.errors || '']);
    }
    const log = getSheet(ss, 'יומן', ['זמן', 'מזהה לקוח', 'הודעת הלקוח'], true);
    log.appendRow([new Date(), data.chat_id, data.last_message || '']);
    return out({ ok: true, request_id: requestId });
  } finally {
    lock.releaseLock();
  }
}

// ---- לשונית "לקוחות": התצוגה בעברית ----
function writeCustomers(ss, data, requestId) {
  const sheet = getSheet(ss, 'לקוחות', HEADERS, true);
  const p = data.profile || {};
  const list = v => (Array.isArray(v) ? v.join(', ') : (v || ''));
  const must = v => (v === undefined || v === null || v === '' ? MISSING : v);
  const budget = p.budget_max ? Number(p.budget_max).toLocaleString('he-IL') + ' ₪' : MISSING;

  const row = [
    new Date(), data.chat_id, data.status,
    budget, must(p.vehicle_type), must(p.gearbox),
    p.seats || '', p.min_year || '', p.max_km || '',
    list(p.brands), list(p.models), p.size || '', must(p.fuel), p.color || '',
    p.notes || '', data.last_message || '', data.all_messages || '',
    requestId || ''                       // עמודה 18: מספר הבקשה ב-Requests, כך שכל שיחה היא שורה משלה
  ];
  const target = requestId ? findRow(sheet, 18, requestId) : findRow(sheet, 2, data.chat_id);
  sheet.getRange(target, 1, 1, row.length).setValues([row]);

  // צבעים: אדום לחובה חסרה, ירוק למלא
  [4, 5, 6, 13].forEach(c => {
    const cell = sheet.getRange(target, c);
    cell.setBackground(cell.getValue() === MISSING ? '#f8d7da' : '#d4edda');
  });
  sheet.getRange(target, 3).setBackground(
    data.status === 'מאושר' ? '#d4edda'
      : data.status === 'חסר מידע חובה' ? '#f8d7da'
      : data.status === 'נטושה' ? '#ffe0b2' : '#fff3cd');
}

// ---- לשונית "Requests": שורה אחת לכל שיחה, מספרים כמספרים, ריק כשלא ידוע ----
function writeRequest(ss, data) {
  const sheet = getSheet(ss, 'Requests', REQ_HEADERS, false);
  const header = sheet.getRange(1, 1, 1, REQ_HEADERS.length).getValues()[0];
  if (header.join('|') !== REQ_HEADERS.join('|')) {
    throw new Error('Requests headers changed');   // לא כותבים למבנה שונה מהמוסכם
  }
  const r = data.request;
  const v = x => (x === undefined || x === null ? '' : x);
  // כל שיחה (אחרי /start או /reset) מקבלת שורה משלה. הקשר שיחה ← request_id נשמר בתכונות הסקריפט,
  // כך שאין צורך בעמודה נוספת ב-Requests (המבנה מוסכם עם תהליכים 2 ו-4).
  const props = PropertiesService.getScriptProperties();
  const convKey = r.conv_id ? 'conv_' + r.conv_id : null;
  let target;
  if (convKey) {
    const rid = props.getProperty(convKey);
    target = rid ? findRow(sheet, 1, rid) : sheet.getLastRow() + 1;
  } else {
    target = findRow(sheet, 2, data.chat_id);       // התנהגות ישנה, למי ששולח בלי conv_id
  }
  const isNew = target > sheet.getLastRow();
  let requestId, createdAt;
  if (isNew) {
    const n = sheet.getLastRow() - 1;
    const ids = n > 0 ? sheet.getRange(2, 1, n, 1).getValues().flat().map(Number) : [];
    requestId = Math.max(0, ...ids.filter(x => !isNaN(x))) + 1;
    createdAt = new Date();
  } else {
    requestId = sheet.getRange(target, 1).getValue();
    createdAt = sheet.getRange(target, 3).getValue();
  }
  const row = [requestId, data.chat_id, createdAt, v(r.budget_max), v(r.car_type), v(r.fuel),
               v(r.min_year), v(r.max_km), v(r.brands), v(r.notes), r.status];
  sheet.getRange(target, 1, 1, row.length).setValues([row]);
  sheet.getRange(target, 2).setNumberFormat('@');
  sheet.getRange(target, 3).setNumberFormat('yyyy-mm-dd hh:mm');
  if (isNew && convKey) props.setProperty(convKey, String(requestId));
  return requestId;
}

// מחזיר את מספר השורה של הלקוח, או את השורה הריקה הבאה
function findRow(sheet, col, chatId) {
  const n = sheet.getLastRow() - 1;
  const ids = n > 0 ? sheet.getRange(2, col, n, 1).getValues().flat().map(String) : [];
  const idx = ids.indexOf(String(chatId));
  return idx >= 0 ? idx + 2 : sheet.getLastRow() + 1;
}

function getSheet(ss, name, headers, rtl) {
  let sh = ss.getSheetByName(name);
  if (!sh) {
    sh = ss.insertSheet(name);
    sh.appendRow(headers);
    sh.getRange(1, 1, 1, headers.length).setFontWeight('bold').setBackground('#d9e2f3');
    sh.setFrozenRows(1);
    sh.setRightToLeft(rtl);
  }
  return sh;
}

function out(obj) {
  return ContentService.createTextOutput(JSON.stringify(obj)).setMimeType(ContentService.MimeType.JSON);
}

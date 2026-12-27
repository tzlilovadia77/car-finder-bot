/**
 * קוד ל-Google Apps Script. מדביקים אותו בגיליון (Extensions > Apps Script).
 * הבוט שולח לכאן כל הודעה של לקוח, והקוד:
 *  1. מעדכן שורה אחת לכל לקוח בלשונית "לקוחות" (תצוגה בעברית).
 *  2. מעדכן שורה אחת לכל לקוח בלשונית "Requests" (המבנה המוסכם עם תהליכים 2 ו-4).
 *  3. מוסיף שורה ל-"יומן" (כל הודעה) ול-"RunLog" (כל הרצה של תהליך 1).
 * חלק ב: גם תהליך 3 (הכרטיסיות) והבוט עובדים מול הלשונית "Matches" דרך כאן (handleAction).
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
                     'min_year', 'max_km', 'brands', 'notes', 'status', 'gearbox'];
const RUN_HEADERS = ['run_id', 'process', 'started_at', 'input', 'rows_in', 'rows_out', 'errors'];
// תהליך 2 כותב את ההתאמות, ותהליך 3 ממלא את שתי העמודות האחרונות.
// message_status: pending (התאמה חדשה) ← ready (הכרטיסייה מוכנה) ← sent (הבוט שלח ללקוח)
const MATCH_HEADERS = ['request_id', 'listing_id', 'score', 'gap_pct', 'message_status', 'sent_at',
  'make', 'model', 'year', 'price', 'km', 'hand', 'guide_price', 'budget_max', 'image_url', 'chat_id',
  'matched_at', 'guide_basis', 'warranty', 'accident', 'major_part_replaced', 'prev_use', 'new_parts',
  'service_history', 'signal_quotes', 'url', 'known_issues', 'max_severity', 'message_text', 'card_html'];
const MISSING = '❌ לא נענה';

// פתיחת הכתובת בדפדפן מראה איזו גרסה פורסמה: {"ok":true,"version":2}
function doGet() {
  return out({ ok: true, version: 2 });
}

function doPost(e) {
  const data = JSON.parse(e.postData.contents);
  if (data.secret !== SECRET) {
    return out({ ok: false, error: 'unauthorized' });
  }
  const lock = LockService.getScriptLock();
  lock.waitLock(20000);
  try {
    const ss = SpreadsheetApp.getActiveSpreadsheet();
    if (data.action) return out(handleAction(ss, data));   // חלק ב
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

// ---- חלק ב: פעולות של תהליך 3 (הכרטיסיות) ושל הבוט על הלשונית "Matches" ----
function handleAction(ss, data) {
  const sheet = getSheet(ss, 'Matches', MATCH_HEADERS, false);   // הלשונית נוצרת לבד בפעם הראשונה
  addMissing(sheet, MATCH_HEADERS);
  const [head, ...rows] = sheet.getDataRange().getValues();
  const col = name => head.indexOf(name);

  if (data.action === 'take') {           // כל ההתאמות במצב מסוים (pending או ready), בלי ה-HTML הארוך
    const found = rows.filter(r => r[col('message_status')] === data.status)
      .map(r => Object.fromEntries(head.map((h, i) => [h, r[i]]).filter(([h]) => h !== 'card_html')));
    return { ok: true, rows: found };
  }
  if (data.action === 'update') {         // עדכון התאמה אחת, לפי מספר בקשה ומספר מודעה
    const i = rows.findIndex(r => String(r[col('request_id')]) === String(data.request_id)
                               && String(r[col('listing_id')]) === String(data.listing_id));
    if (i < 0) return { ok: false, error: 'match not found' };
    const set = data.set || {};
    if (set.message_status === 'sent') set.sent_at = new Date();
    Object.keys(set).filter(name => col(name) >= 0)
      .forEach(name => sheet.getRange(i + 2, col(name) + 1).setValue(set[name]));
    sheet.setRowHeightsForced(i + 2, 1, 21);     // שהטקסט הארוך לא ימתח את השורה
    return { ok: true };
  }
  if (data.action === 'runlog') {         // שורה ביומן ההרצות מתהליך אחר
    const r = data.runlog;
    getSheet(ss, 'RunLog', RUN_HEADERS, false).appendRow([
      r.run_id, String(r.process), new Date(), r.input || '', r.rows_in || 0, r.rows_out || 0, r.errors || '']);
    return { ok: true };
  }
  return { ok: false, error: 'unknown action' };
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
  addMissing(sheet, REQ_HEADERS);                  // חלק ב: העמודה gearbox נוספת לבד בפעם הראשונה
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
               v(r.min_year), v(r.max_km), v(r.brands), v(r.notes), r.status, v(r.gearbox)];
  sheet.getRange(target, 1, 1, row.length).setValues([row]);
  sheet.getRange(target, 2).setNumberFormat('@');
  sheet.getRange(target, 3).setNumberFormat('yyyy-mm-dd hh:mm');
  if (isNew && convKey) props.setProperty(convKey, String(requestId));
  return requestId;
}

// מוסיף בסוף שורת הכותרות עמודות שעוד לא קיימות
function addMissing(sheet, headers) {
  const n = sheet.getLastColumn();
  const have = n ? sheet.getRange(1, 1, 1, n).getValues()[0] : [];
  const missing = headers.filter(h => !have.includes(h));
  if (!missing.length) return;
  const extra = n + missing.length - sheet.getMaxColumns();       // לשונית חדשה היא ברוחב 26 עמודות
  if (extra > 0) sheet.insertColumnsAfter(sheet.getMaxColumns(), extra);
  sheet.getRange(1, n + 1, 1, missing.length).setValues([missing]);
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
    addMissing(sh, headers);
    sh.getRange(1, 1, 1, headers.length).setFontWeight('bold').setBackground('#d9e2f3');
    sh.setFrozenRows(1);
    sh.setRightToLeft(rtl);
  }
  return sh;
}

function out(obj) {
  return ContentService.createTextOutput(JSON.stringify(obj)).setMimeType(ContentService.MimeType.JSON);
}

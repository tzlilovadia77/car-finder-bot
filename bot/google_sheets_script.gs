/**
 * קוד ל-Google Apps Script. מדביקים אותו בגיליון (Extensions > Apps Script).
 * הבוט שולח לכאן כל הודעה של לקוח, והקוד מעדכן שורה אחת לכל לקוח בלשונית "לקוחות"
 * ומוסיף שורה ליומן ההודעות בלשונית "יומן".
 */
const SECRET = 'PUT_THE_SAME_SECRET_AS_IN_ENV_HERE';   // חייב להיות זהה ל-SHEETS_SECRET ב-bot/.env

const HEADERS = [
  'עודכן', 'מזהה לקוח', 'סטטוס',
  'תקציב מקסימלי (חובה)', 'סוג רכב (חובה)', 'הילוכים (חובה)',
  'מושבים', 'שנתון מינימלי', 'ק"מ מקסימלי', 'יצרנים', 'דגמים',
  'גודל', 'דלק', 'צבע', 'הערות', 'הודעה אחרונה', 'כל הודעות הלקוח'
];
const MISSING = '❌ לא נענה';

function doPost(e) {
  const data = JSON.parse(e.postData.contents);
  if (data.secret !== SECRET) {
    return out({ ok: false, error: 'unauthorized' });
  }
  const ss = SpreadsheetApp.getActiveSpreadsheet();
  const sheet = getSheet(ss, 'לקוחות', HEADERS);
  const log = getSheet(ss, 'יומן', ['זמן', 'מזהה לקוח', 'הודעת הלקוח']);

  const p = data.profile || {};
  const list = v => (Array.isArray(v) ? v.join(', ') : (v || ''));
  const must = v => (v === undefined || v === null || v === '' ? MISSING : v);
  const budget = p.budget_max ? Number(p.budget_max).toLocaleString('he-IL') + ' ₪' : MISSING;

  const row = [
    new Date(), data.chat_id, data.status,
    budget, must(p.vehicle_type), must(p.gearbox),
    p.seats || '', p.min_year || '', p.max_km || '',
    list(p.brands), list(p.models), p.size || '', p.fuel || '', p.color || '',
    p.notes || '', data.last_message || '', data.all_messages || ''
  ];

  // שורה אחת לכל לקוח: מעדכנים אם קיימת, אחרת מוסיפים
  const ids = sheet.getRange(2, 2, Math.max(sheet.getLastRow() - 1, 1), 1).getValues().flat().map(String);
  const idx = ids.indexOf(String(data.chat_id));
  const target = idx >= 0 ? idx + 2 : sheet.getLastRow() + 1;
  sheet.getRange(target, 1, 1, row.length).setValues([row]);

  // צבעים: אדום לחובה חסרה, ירוק למאושר
  [4, 5, 6].forEach(c => {
    const cell = sheet.getRange(target, c);
    cell.setBackground(cell.getValue() === MISSING ? '#f8d7da' : '#d4edda');
  });
  sheet.getRange(target, 3).setBackground(
    data.status === 'מאושר' ? '#d4edda'
      : data.status === 'חסר מידע חובה' ? '#f8d7da'
      : data.status === 'נטושה' ? '#ffe0b2' : '#fff3cd');

  log.appendRow([new Date(), data.chat_id, data.last_message || '']);
  return out({ ok: true });
}

function getSheet(ss, name, headers) {
  let sh = ss.getSheetByName(name);
  if (!sh) {
    sh = ss.insertSheet(name);
    sh.appendRow(headers);
    sh.getRange(1, 1, 1, headers.length).setFontWeight('bold').setBackground('#d9e2f3');
    sh.setFrozenRows(1);
    sh.setRightToLeft(true);
  }
  return sh;
}

function out(obj) {
  return ContentService.createTextOutput(JSON.stringify(obj)).setMimeType(ContentService.MimeType.JSON);
}

/**
 * Daily Ledger - Google Sheet sync backend
 *
 * Setup:
 *  1) SECRET ko apne khud ke lambe random string se badlo
 *  2) Function `setup` select karke Run karo (permissions allow karo)
 *  3) Deploy > New deployment > Web app
 *       Execute as: Me | Who has access: Anyone
 *  4) /exec wala URL + SECRET desktop app ke "Sync setup" mein daalo
 *
 * Sheet "Ledger" columns:
 *  A UID | B Date | C Details | D Category | E Mode | F Credit | G Debit |
 *  H Balance | I Updated | J Rev | K Deleted
 * (A, I, J hidden rehte hain. Entry delete karni ho to K ka checkbox tick karo,
 *  row delete mat karo.)
 */
const SECRET = 'CHANGE-THIS-TO-A-LONG-RANDOM-STRING';
const SHEET_NAME = 'Ledger';
const NCOL = 11;
const C = { UID: 0, DATE: 1, DETAILS: 2, CAT: 3, MODE: 4, CR: 5, DR: 6, BAL: 7, UPD: 8, REV: 9, DEL: 10 };

function setup() { getSheet_(); }

function doGet() {
  return ContentService.createTextOutput('Ledger sync OK');
}

function getSheet_() {
  const ss = SpreadsheetApp.getActiveSpreadsheet();
  let sh = ss.getSheetByName(SHEET_NAME);
  if (sh) return sh;
  sh = ss.insertSheet(SHEET_NAME);
  sh.getRange(1, 1, 1, NCOL)
    .setValues([['UID', 'Date', 'Details', 'Category', 'Mode', 'Credit', 'Debit', 'Balance', 'Updated', 'Rev', 'Deleted']])
    .setFontWeight('bold');
  sh.setFrozenRows(1);
  const rows = sh.getMaxRows() - 1;
  sh.getRange(2, 2, rows, 1).setNumberFormat('dd-mm-yyyy');
  sh.getRange(2, 3, rows, 3).setNumberFormat('@');
  sh.getRange(2, 6, rows, 3).setNumberFormat('#,##0.00');
  sh.getRange(2, 9, rows, 2).setNumberFormat('0');
  sh.getRange(2, 11, rows, 1).insertCheckboxes();
  sh.hideColumns(1);
  sh.hideColumns(9, 2);
  sh.setColumnWidth(3, 260);
  return sh;
}

// Sheet mein (phone ya PC se) manual edit hone par UID / Updated / Rev apne aap lag jaye
function onEdit(e) {
  if (!e || !e.range) return;
  const sh = e.range.getSheet();
  if (sh.getName() !== SHEET_NAME) return;
  const r0 = Math.max(e.range.getRow(), 2), r1 = e.range.getLastRow();
  if (r1 < 2) return;
  const c0 = e.range.getColumn(), c1 = e.range.getLastColumn();
  if (c0 === c1 && [1, 8, 9, 10].indexOf(c0) !== -1) return; // system columns
  const n = r1 - r0 + 1;
  const uids = sh.getRange(r0, 1, n, 1).getValues();
  const now = Date.now();
  for (let i = 0; i < n; i++) if (!uids[i][0]) uids[i][0] = Utilities.getUuid();
  sh.getRange(r0, 1, n, 1).setValues(uids);
  const stamp = [];
  for (let i = 0; i < n; i++) stamp.push([now, now]);
  sh.getRange(r0, 9, n, 2).setValues(stamp);
}

function doPost(e) {
  const lock = LockService.getScriptLock();
  lock.waitLock(30000);
  try {
    const req = JSON.parse(e.postData.contents);
    if (req.token !== SECRET) return out_({ ok: false, error: 'bad token' });

    const sh = getSheet_();
    const tz = sh.getParent().getSpreadsheetTimeZone();
    const since = Number(req.since) || 0;
    const incoming = Array.isArray(req.entries) ? req.entries : [];

    const last = sh.getLastRow();
    const raw = last > 1 ? sh.getRange(2, 1, last - 1, NCOL).getValues() : [];
    const keep = r => r[C.UID] !== '' || r[C.DATE] !== '' || r[C.DETAILS] !== '' || r[C.CR] !== '' || r[C.DR] !== '';
    const data = raw.filter(keep);

    let changed = false;
    const now = Date.now();
    let rev = Math.max(now, maxRev_(data) + 1);

    // 1) Sheet mein haath se likhi rows ko UID do
    data.forEach(r => {
      if (!r[C.UID]) {
        r[C.UID] = Utilities.getUuid();
        r[C.UPD] = now;
        r[C.REV] = rev++;
        changed = true;
      }
    });

    // 2) App se aayi entries merge karo (last-write-wins on "Updated")
    const idx = {};
    data.forEach((r, i) => { idx[r[C.UID]] = i; });
    const rejected = {};
    incoming.forEach(en => {
      if (!en || typeof en.uid !== 'string' || !en.uid) return;
      const upd = Number(en.updated) || 0;
      const i = idx[en.uid];
      if (i === undefined) {
        data.push(toRow_(en, rev++));
        idx[en.uid] = data.length - 1;
        changed = true;
      } else if (upd >= (Number(data[i][C.UPD]) || 0)) {
        data[i] = toRow_(en, rev++);
        changed = true;
      } else {
        rejected[en.uid] = true;
      }
    });

    // 3) Sheet update karo
    if (changed) writeAll_(sh, data, tz);

    // 4) App ko wo entries wapas do jo usne abhi tak nahi dekhi
    const out = [];
    data.forEach(r => {
      if (r[C.UID] && (Number(r[C.REV]) > since || rejected[r[C.UID]])) out.push(toEntry_(r, tz));
    });
    return out_({ ok: true, entries: out, server_rev: maxRev_(data), rows: data.length });
  } catch (err) {
    return out_({ ok: false, error: String(err) });
  } finally {
    lock.releaseLock();
  }
}

function writeAll_(sh, data, tz) {
  data.forEach(r => { r[C.DEL] = isDeleted_(r[C.DEL]); });
  data.sort((a, b) => {
    const ka = fmtDate_(a[C.DATE], tz), kb = fmtDate_(b[C.DATE], tz);
    return ka < kb ? -1 : ka > kb ? 1 : 0;
  });
  const need = data.length + 1 + 50;
  if (sh.getMaxRows() < need) sh.insertRowsAfter(sh.getMaxRows(), need - sh.getMaxRows());
  const total = sh.getMaxRows() - 1;
  sh.getRange(2, 1, total, NCOL).clearContent();
  if (data.length) {
    sh.getRange(2, 1, data.length, NCOL).setValues(data);
    const f = data.map((_, i) => {
      const r = i + 2;
      return ['=SUMPRODUCT(($K$2:K' + r + '<>TRUE)*($F$2:F' + r + '-$G$2:G' + r + '))'];
    });
    sh.getRange(2, 8, data.length, 1).setFormulas(f);
  }
  sh.getRange(2, 11, total, 1).insertCheckboxes();
}

function toRow_(en, rev) {
  const cr = Number(en.credit) || 0, dr = Number(en.debit) || 0;
  return [
    en.uid,
    String(en.date || ''),
    String(en.details || '').substring(0, 500),
    String(en.category || ''),
    String(en.mode || ''),
    cr || '',
    dr || '',
    '',
    Number(en.updated) || 0,
    rev,
    en.deleted === true || en.deleted === 1
  ];
}

function toEntry_(r, tz) {
  return {
    uid: r[C.UID],
    date: fmtDate_(r[C.DATE], tz),
    details: String(r[C.DETAILS] || ''),
    category: String(r[C.CAT] || ''),
    mode: String(r[C.MODE] || ''),
    credit: Number(r[C.CR]) || 0,
    debit: Number(r[C.DR]) || 0,
    updated: Number(r[C.UPD]) || 0,
    deleted: isDeleted_(r[C.DEL])
  };
}

function isDeleted_(v) {
  return v === true || (typeof v === 'string' && /^(true|yes|y|x|1)$/i.test(v.trim()));
}

function maxRev_(data) {
  return data.reduce((m, r) => Math.max(m, Number(r[C.REV]) || 0), 0);
}

function pad_(s) { s = String(s); return s.length < 2 ? '0' + s : s; }

function fmtDate_(v, tz) {
  if (v instanceof Date) return Utilities.formatDate(v, tz, 'yyyy-MM-dd');
  const s = String(v || '').trim();
  let m = s.match(/^(\d{4})-(\d{1,2})-(\d{1,2})/);
  if (m) return m[1] + '-' + pad_(m[2]) + '-' + pad_(m[3]);
  m = s.match(/^(\d{1,2})[-\/.](\d{1,2})[-\/.](\d{4})$/);
  if (m) return m[3] + '-' + pad_(m[2]) + '-' + pad_(m[1]);
  return s;
}

function out_(obj) {
  return ContentService.createTextOutput(JSON.stringify(obj)).setMimeType(ContentService.MimeType.JSON);
}

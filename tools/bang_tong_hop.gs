/**
 * Web app nhận bảng tổng hợp nhận xét từ công cụ chấm (grade.py) và ghi vào Google Sheet theo mẫu ProjectComments.
 * Lần đầu tạo file "Bảng tổng hợp nhận xét chấm chéo – VNU1001"; các lần sau ghi đè cùng file, GIỮ cột Ghi chú cô đã gõ.
 * Triển khai: Triển khai > Tùy chọn triển khai mới > Ứng dụng web; Thực thi với tư cách: Tôi; Người có quyền truy cập: Bất kỳ ai.
 * Dán URL web app vào config.yaml, mục feedback_form.sheet_webapp. URL này chỉ để trong config, không chia sẻ.
 */
function doPost(e) {
  const p = JSON.parse(e.postData.contents);
  if (!Array.isArray(p.head) || !Array.isArray(p.rows) || p.head.length !== 9) throw new Error('Dữ liệu không đúng dạng');
  const url = ghiBang_(p.head, p.rows, p.title || 'Bảng tổng hợp nhận xét chấm chéo – VNU1001');
  return ContentService.createTextOutput(JSON.stringify({ ok: true, url: url, rows: p.rows.length }))
    .setMimeType(ContentService.MimeType.JSON);
}

function ghiBang_(HEAD, ROWS, title) {
  const props = PropertiesService.getScriptProperties();
  let id = props.getProperty('BANG_ID'), ss = null;
  if (id) { try { ss = SpreadsheetApp.openById(id); } catch (err) { ss = null; } }
  if (!ss) { ss = SpreadsheetApp.create(title); props.setProperty('BANG_ID', ss.getId()); }
  const sh = ss.getSheetByName('ProjectComments') || ss.getSheets()[0];
  sh.setName('ProjectComments');
  const note = {};  // Ghi chú cũ theo Mã nhận xét
  if (sh.getLastRow() > 1) {
    sh.getRange(2, 1, sh.getLastRow() - 1, 8).getValues().forEach(function (r) { if (r[7] && r[6]) note[r[7]] = r[6]; });
  }
  const n = ROWS.length, w = HEAD.length;
  if (sh.getFilter()) sh.getFilter().remove();
  sh.clear();
  if (sh.getMaxColumns() < w) sh.insertColumnsAfter(sh.getMaxColumns(), w - sh.getMaxColumns());
  if (sh.getMaxRows() < n + 1) sh.insertRowsAfter(sh.getMaxRows(), n + 1 - sh.getMaxRows());
  sh.getRange(1, 1, 1, w).setValues([HEAD]).setFontWeight('bold').setWrap(true)
    .setBorder(true, true, true, true, true, true, '#000000', SpreadsheetApp.BorderStyle.SOLID);
  sh.getRange(1, 4, 1, 4).setBackground('#fce5cd');
  if (n) {
    const vals = ROWS.map(function (r) { const o = r.slice(0, 8).map(String); o[6] = note[r[7]] || o[6]; return o; });
    const body = sh.getRange(2, 1, n, w);
    sh.getRange(2, 1, n, 8).setNumberFormat('@').setValues(vals);
    sh.getRange(2, 9, n, 1).setFormulas(ROWS.map(function (r) {
      return [r[8] ? '=HYPERLINK("' + String(r[8]).replace(/"/g, '') + '","Trả lời")' : ''];
    }));
    body.setWrap(true).setFontWeight('normal')
      .setBorder(true, true, true, true, true, true, '#b7b7b7', SpreadsheetApp.BorderStyle.DOTTED);
  }
  const all = sh.getRange(1, 1, n + 1, w);
  all.setFontFamily('Roboto').setFontSize(10).setVerticalAlignment('middle');
  [125, 80, 380, 420, 200, 100, 210, 110, 70].forEach(function (px, i) { sh.setColumnWidth(i + 1, px); });
  sh.setRowHeight(1, 45);
  sh.setFrozenRows(1);
  all.createFilter();
  const extra = sh.getMaxColumns() - w; if (extra > 0) sh.deleteColumns(w + 1, extra);
  return ss.getUrl();
}

/** Chạy thử trong trình soạn thảo (tạo file Sheet ngay, chưa có dữ liệu). */
function taoBangThu() {
  Logger.log('BANG ' + ghiBang_(['Timestamp', 'Nhóm được chấm', 'Nhận xét thêm', 'Phản hồi của nhóm', 'Người phản hồi',
    'Mã SV phản hồi', 'Ghi chú', 'Mã nhận xét', 'Trả lời'], [], 'Bảng tổng hợp nhận xét chấm chéo – VNU1001'));
}

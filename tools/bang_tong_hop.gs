/**
 * Web app cho bảng tổng hợp nhận xét (mẫu ProjectComments) và trang phản hồi ngay tại chỗ.
 *
 *  - doPost (grade.py gọi, kèm mã bí mật): ghi bảng tổng hợp lên Google Sheet chia sẻ cho lớp, cập nhật danh sách
 *    sinh viên (lưu trong file nội bộ, không chia sẻ), trả về các phản hồi sinh viên đã gửi.
 *  - doGet (sinh viên mở): trang xem nhận xét của nhóm; em đọc nhận xét nào thì bấm "Trả lời" ngay dưới nhận xét đó,
 *    chọn ý kiến, viết tối đa 1000 ký tự, bấm Gửi: phản hồi ghi thẳng vào bảng tổng hợp.
 *  - Đăng nhập: em nhập email có trong danh sách lớp (cột Email, hoặc mãSV@hus.edu.vn), nhận mã 6 số qua email,
 *    nhập mã là vào; trang nhớ đăng nhập 30 ngày trên máy đó. Chỉ thành viên nhóm được nhận xét mới trả lời được.
 *
 * Triển khai (cùng một dự án, hai lần triển khai, đều: Thực thi với tư cách: Tôi, Người có quyền truy cập: Bất kỳ ai):
 *  1. URL dán vào config.local.yaml, feedback_form.sheet_webapp (chỉ grade.py dùng, không chia sẻ).
 *  2. URL gửi cho lớp và dán vào feedback_form.reply_page.
 * Mã bí mật: lần gửi đầu tiên từ grade.py đặt mã (feedback_form.sheet_token); sau đó chỉ yêu cầu có đúng mã mới được ghi.
 */
const MAX_KY_TU = 1000;
const Y_KIEN = ['Đồng ý, nhóm sẽ rút kinh nghiệm', 'Đồng ý một phần', 'Chưa đồng ý', 'Cần trao đổi thêm'];
const TIEU_DE = 'Bảng tổng hợp nhận xét chấm chéo – VNU1001';
const PHIEN_NGAY = 30;          // đăng nhập có hiệu lực 30 ngày
const MA_PHUT = 10;             // mã đăng nhập có hiệu lực 10 phút
const THU_MOI_NGAY = 1200;      // trần số thư gửi mã mỗi ngày (Workspace cho phép khoảng 1500)

// ------------------------------------------------------------------ grade.py gửi dữ liệu
function doPost(e) {
  const p = JSON.parse(e.postData.contents);
  const props = PropertiesService.getScriptProperties();
  const tok = props.getProperty('TOKEN');
  if (!tok) { if (!p.token || String(p.token).length < 16) throw new Error('Thiếu mã bí mật'); props.setProperty('TOKEN', String(p.token)); }
  else if (p.token !== tok) throw new Error('Sai mã bí mật');
  const out = { ok: true };
  if (Array.isArray(p.roster)) { ghiDanhSach_(p.roster); out.roster = p.roster.length; }
  if (Array.isArray(p.rows)) {
    if (!Array.isArray(p.head) || p.head.length !== 9) throw new Error('Dữ liệu không đúng dạng');
    out.url = ghiBang_(p.head, p.rows, p.title || TIEU_DE);
    out.rows = p.rows.length;
  }
  out.replies = cacPhanHoi_();
  return ContentService.createTextOutput(JSON.stringify(out)).setMimeType(ContentService.MimeType.JSON);
}

// ------------------------------------------------------------------ file nội bộ (không chia sẻ): DS, PhanHoi, TuForm
function kho_() {
  const props = PropertiesService.getScriptProperties();
  let ss = null, id = props.getProperty('KHO_ID');
  if (id) { try { ss = SpreadsheetApp.openById(id); } catch (err) { ss = null; } }
  if (!ss) {
    ss = SpreadsheetApp.create('Dữ liệu nội bộ – phản hồi nhận xét VNU1001 (không chia sẻ)');
    props.setProperty('KHO_ID', ss.getId());
  }
  [['DS', ['Ma_SV', 'Ho_ten', 'Ma_nhom', 'Email']],
   ['PhanHoi', ['Thoi_gian', 'Email', 'Ma_SV', 'Ho_ten', 'Ma_nhom', 'Ma_nhan_xet', 'Y_kien', 'Phan_hoi']],
   ['TuForm', ['Ma_nhan_xet', 'Phan_hoi_nhom', 'Nguoi_phan_hoi', 'Ma_SV_phan_hoi']]].forEach(function (t) {
    if (!ss.getSheetByName(t[0])) { const s = ss.insertSheet(t[0]); s.getRange(1, 1, 1, t[1].length).setValues([t[1]]); }
  });
  const s1 = ss.getSheetByName('Sheet1') || ss.getSheetByName('Trang tính1');
  if (s1 && ss.getSheets().length > 3) ss.deleteSheet(s1);
  return ss;
}

function bangDuLieu_(sh) {
  const n = sh.getLastRow();
  return n < 2 ? [] : sh.getRange(2, 1, n - 1, sh.getLastColumn()).getValues();
}

function ghiDe_(sh, rows, w) {
  if (sh.getLastRow() > 1) sh.getRange(2, 1, sh.getLastRow() - 1, sh.getMaxColumns()).clearContent();
  if (rows.length) sh.getRange(2, 1, rows.length, w).setNumberFormat('@').setValues(rows);
}

function ghiDanhSach_(roster) {
  const rows = roster.map(function (r) { return [r[0], r[1], r[2], r[3] || ''].map(String); });
  ghiDe_(kho_().getSheetByName('DS'), rows, 4);
}

/** Tìm em trong danh sách lớp theo email (cột Email), không có thì theo mã SV trong email dạng <mãSV>@hus.edu.vn. */
function timEm_(email) {
  email = String(email || '').trim().toLowerCase();
  if (!email) return null;
  const local = email.split('@')[0], hus = /@hus\.edu\.vn$/.test(email);
  const ds = bangDuLieu_(kho_().getSheetByName('DS'));
  const r = ds.filter(function (x) { return String(x[3]).toLowerCase().split(/[;,\s]+/).indexOf(email) >= 0; })[0] ||
            (hus ? ds.filter(function (x) { return String(x[0]) === local; })[0] : null);
  return r ? { email: email, mssv: String(r[0]), ten: String(r[1]), nhom: String(r[2]) } : null;
}

/** Người đang dùng trang: theo phiên đăng nhập bằng mã email; không có thì theo tài khoản Google (nếu Google cho biết). */
function toi_(phien) {
  let email = '';
  if (phien) {
    const v = PropertiesService.getScriptProperties().getProperty('ss_' + phien);
    if (v) { const p = v.split('|'); if (Number(p[1]) > Date.now()) email = p[0]; }
  }
  if (!email) { try { email = String(Session.getActiveUser().getEmail() || '').toLowerCase(); } catch (e) { email = ''; } }
  if (!email) return { email: '' };
  return timEm_(email) || { email: email };
}

/** Gửi mã đăng nhập 6 số tới email (chỉ email có trong danh sách lớp). */
function guiMa(email) {
  email = String(email || '').trim().toLowerCase();
  if (!/^[^@\s]+@[^@\s]+\.[^@\s]+$/.test(email)) throw new Error('Email chưa đúng dạng.');
  const em = timEm_(email);
  if (!em) throw new Error('Email ' + email + ' không có trong danh sách lớp. Em dùng email đã đăng ký với cô, hoặc báo cô để bổ sung.');
  const cache = CacheService.getScriptCache(), props = PropertiesService.getScriptProperties();
  if (cache.get('cho_' + email)) throw new Error('Mã vừa được gửi, em kiểm tra hộp thư (cả mục Spam) hoặc thử lại sau 1 phút.');
  const ngay = Utilities.formatDate(new Date(), 'Asia/Ho_Chi_Minh', 'yyyyMMdd');
  const dem = Number(props.getProperty('thu_' + ngay) || 0);
  if (dem >= THU_MOI_NGAY || MailApp.getRemainingDailyQuota() < 5) throw new Error('Hôm nay đã gửi quá nhiều mã, em thử lại vào ngày mai.');
  const ma = String(Math.floor(100000 + Math.random() * 900000));
  cache.put('ma_' + email, JSON.stringify({ ma: ma, sai: 0 }), MA_PHUT * 60);
  cache.put('cho_' + email, '1', 60);
  MailApp.sendEmail({ to: email, name: 'VNU1001 – Nhận xét chấm chéo',
    subject: 'Mã đăng nhập trang nhận xét VNU1001: ' + ma,
    body: 'Chào ' + em.ten + ',\n\nMã đăng nhập trang nhận xét và phản hồi VNU1001 của em là: ' + ma +
      '\nMã có hiệu lực ' + MA_PHUT + ' phút. Nếu em không yêu cầu mã này, hãy bỏ qua thư.\n' });
  props.setProperty('thu_' + ngay, String(dem + 1));
  return { ok: true };
}

/** Kiểm tra mã; đúng thì tạo phiên đăng nhập (trả về mã phiên để trang lưu trên máy). */
function xacNhan(email, ma) {
  email = String(email || '').trim().toLowerCase();
  const cache = CacheService.getScriptCache();
  const v = cache.get('ma_' + email);
  if (!v) throw new Error('Mã đã hết hạn hoặc chưa được gửi. Em bấm "Gửi mã" lại.');
  const o = JSON.parse(v);
  if (o.sai >= 5) { cache.remove('ma_' + email); throw new Error('Nhập sai quá 5 lần. Em bấm "Gửi mã" để nhận mã mới.'); }
  if (String(ma || '').trim() !== o.ma) {
    o.sai++; cache.put('ma_' + email, JSON.stringify(o), MA_PHUT * 60);
    throw new Error('Mã chưa đúng (còn ' + (5 - o.sai) + ' lần thử).');
  }
  cache.remove('ma_' + email);
  const phien = Utilities.getUuid().replace(/-/g, '') + Utilities.getUuid().replace(/-/g, '');
  const props = PropertiesService.getScriptProperties();
  props.setProperty('ss_' + phien, email + '|' + (Date.now() + PHIEN_NGAY * 86400000));
  donPhien_(props);
  return { phien: phien, info: khoiDong(phien) };
}

function dangXuat(phien) {
  if (phien) PropertiesService.getScriptProperties().deleteProperty('ss_' + phien);
  return true;
}

/** Xóa phiên hết hạn và bộ đếm thư cũ. */
function donPhien_(props) {
  const all = props.getProperties(), now = Date.now(), hom = 'thu_' + Utilities.formatDate(new Date(), 'Asia/Ho_Chi_Minh', 'yyyyMMdd');
  Object.keys(all).forEach(function (k) {
    if ((k.indexOf('ss_') === 0 && Number(String(all[k]).split('|')[1]) < now) || (k.indexOf('thu_') === 0 && k !== hom))
      props.deleteProperty(k);
  });
}

/** Phản hồi gửi trên trang, mỗi thành viên một bản mới nhất cho mỗi nhận xét. */
function cacPhanHoi_() {
  const last = {};
  bangDuLieu_(kho_().getSheetByName('PhanHoi')).forEach(function (r) {
    last[r[5] + '|' + r[2]] = { thoi_gian: Utilities.formatDate(new Date(r[0]), 'Asia/Ho_Chi_Minh', 'dd/MM/yyyy HH:mm:ss'),
      email: r[1], mssv: String(r[2]), ten: r[3], nhom: r[4], ma: r[5], y: r[6], p: r[7] };
  });
  return Object.keys(last).map(function (k) { return last[k]; });
}

/** Cột Phản hồi / Người phản hồi / Mã SV của một nhận xét = phản hồi qua form cũ (nếu có) + phản hồi trên trang. */
function oPhanHoi_(ma, tuForm, web) {
  const f = tuForm[ma] || ['', '', ''];
  // grade.py đã gộp phản hồi trên trang vào cột này ở lần chạy trước: không lặp lại
  const w = web.filter(function (x) { return x.ma === ma && String(f[0]).indexOf('[' + x.y + '] ' + x.p) < 0; });
  const noi = function (a, b) { return a.filter(String).concat(b).join('\n'); };
  return [noi([f[0]], w.map(function (x) { return '[' + x.y + '] ' + x.p; })),
          noi([f[1]], w.map(function (x) { return x.ten; })),
          noi([f[2]], w.map(function (x) { return x.mssv; }))];
}

function tuFormMap_() {
  const m = {};
  bangDuLieu_(kho_().getSheetByName('TuForm')).forEach(function (r) { m[r[0]] = [r[1], r[2], r[3]]; });
  return m;
}

// ------------------------------------------------------------------ bảng tổng hợp chia sẻ cho lớp
function bang_(title) {
  const props = PropertiesService.getScriptProperties();
  let id = props.getProperty('BANG_ID'), ss = null;
  if (id) { try { ss = SpreadsheetApp.openById(id); } catch (err) { ss = null; } }
  if (!ss) { ss = SpreadsheetApp.create(title || TIEU_DE); props.setProperty('BANG_ID', ss.getId()); }
  const sh = ss.getSheetByName('ProjectComments') || ss.getSheets()[0];
  sh.setName('ProjectComments');
  return sh;
}

function ghiBang_(HEAD, ROWS, title) {
  const sh = bang_(title), ss = sh.getParent();
  const note = {};  // Ghi chú cô đã gõ, theo Mã nhận xét
  if (sh.getLastRow() > 1) {
    sh.getRange(2, 1, sh.getLastRow() - 1, 8).getValues().forEach(function (r) { if (r[7] && r[6]) note[r[7]] = r[6]; });
  }
  // phản hồi qua form cũ (grade.py gửi trong cột 4-6) lưu riêng để gộp với phản hồi trên trang
  const tf = ROWS.filter(function (r) { return r[3]; }).map(function (r) { return [r[7], r[3], r[4], r[5]].map(String); });
  ghiDe_(kho_().getSheetByName('TuForm'), tf, 4);
  const tuForm = tuFormMap_(), web = cacPhanHoi_();
  const n = ROWS.length, w = HEAD.length;
  if (sh.getFilter()) sh.getFilter().remove();
  sh.clear();
  if (sh.getMaxColumns() < w) sh.insertColumnsAfter(sh.getMaxColumns(), w - sh.getMaxColumns());
  if (sh.getMaxRows() < n + 1) sh.insertRowsAfter(sh.getMaxRows(), n + 1 - sh.getMaxRows());
  sh.getRange(1, 1, 1, w).setValues([HEAD]).setFontWeight('bold').setWrap(true)
    .setBorder(true, true, true, true, true, true, '#000000', SpreadsheetApp.BorderStyle.SOLID);
  sh.getRange(1, 4, 1, 4).setBackground('#fce5cd');
  if (n) {
    const vals = ROWS.map(function (r) {
      const o = r.slice(0, 8).map(String);
      const ph = oPhanHoi_(o[7], tuForm, web);
      o[3] = ph[0]; o[4] = ph[1]; o[5] = ph[2]; o[6] = note[o[7]] || o[6];
      return o;
    });
    sh.getRange(2, 1, n, 8).setNumberFormat('@').setValues(vals);
    // Ô có gắn link (không dùng công thức HYPERLINK: dấu ngăn đối số đổi theo vùng của bảng tính).
    sh.getRange(2, 9, n, 1).setRichTextValues(ROWS.map(function (r) {
      const t = SpreadsheetApp.newRichTextValue();
      return [r[8] ? t.setText('Trả lời').setLinkUrl(String(r[8])).build() : t.setText('').build()];
    }));
    sh.getRange(2, 1, n, w).setWrap(true).setFontWeight('normal').setBackground(null)
      .setBorder(true, true, true, true, true, true, '#b7b7b7', SpreadsheetApp.BorderStyle.DOTTED);
    vals.forEach(function (v, i) { if (/-GV$/.test(v[7])) sh.getRange(i + 2, 1, 1, 3).setBackground('#e8f0fe'); });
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

// ------------------------------------------------------------------ trang cho sinh viên
function doGet(e) {
  const t = HtmlService.createTemplate(TRANG);
  t.nhom = String((e && e.parameter.nhom) || '');
  t.ma = String((e && e.parameter.ma) || '');
  return t.evaluate().setTitle('Nhận xét và phản hồi – VNU1001')
    .addMetaTag('viewport', 'width=device-width, initial-scale=1');
}

/** Thông tin người xem (để mở sẵn nhóm của em). */
function khoiDong(phien) {
  const me = toi_(phien);
  return { me: me.mssv ? { ten: me.ten, mssv: me.mssv, nhom: me.nhom } : null, email: me.email, max: MAX_KY_TU, yk: Y_KIEN,
           bang: bang_().getParent().getUrl() };
}

/** Các nhận xét của một nhóm, kèm phản hồi. */
function layNhom(gid, phien) {
  if (!toi_(phien).mssv) throw new Error('Em đăng nhập để xem nhận xét.');
  gid = String(gid || '').trim().toUpperCase();
  const sh = bang_();
  const n = sh.getLastRow();
  if (n < 2) return { nhom: gid, items: [] };
  const rows = sh.getRange(2, 1, n - 1, 8).getDisplayValues();
  const tuForm = tuFormMap_(), web = cacPhanHoi_();
  const items = rows.filter(function (r) { return String(r[1]).toUpperCase() === gid; }).map(function (r) {
    const f = tuForm[r[7]];
    const rep = (f && f[0] ? [{ y: '', p: f[0], ten: f[1] }] : []).concat(
      web.filter(function (x) { return x.ma === r[7]; }).map(function (x) { return { y: x.y, p: x.p, ten: x.ten, tg: x.thoi_gian }; }));
    return { ma: r[7], tg: r[0], text: r[2], gv: /-GV$/.test(r[7]), rep: rep };
  });
  return { nhom: gid, items: items };
}

/** Gửi phản hồi: ghi vào file nội bộ và cập nhật ngay dòng của nhận xét trong bảng tổng hợp. */
function guiPhanHoi(ma, y, p, phien) {
  const me = toi_(phien);
  if (!me.email) throw new Error('Em đăng nhập (nhận mã qua email) để phản hồi.');
  if (!me.mssv) throw new Error('Email ' + me.email + ' không có trong danh sách lớp. Em báo cô để được bổ sung.');
  p = String(p || '').trim();
  if (Y_KIEN.indexOf(y) < 0) throw new Error('Em chọn một ý kiến.');
  if (!p) throw new Error('Em viết nội dung phản hồi.');
  if (p.length > MAX_KY_TU) throw new Error('Phản hồi tối đa ' + MAX_KY_TU + ' ký tự (hiện ' + p.length + ').');
  const lock = LockService.getScriptLock();
  lock.waitLock(20000);
  try {
    const sh = bang_();
    const codes = sh.getRange(2, 8, Math.max(sh.getLastRow() - 1, 1), 1).getValues().map(function (r) { return r[0]; });
    const i = codes.indexOf(ma);
    if (i < 0) throw new Error('Không tìm thấy mã nhận xét ' + ma + '.');
    const nhom = String(sh.getRange(i + 2, 2).getValue());
    if (nhom.toUpperCase() !== me.nhom.toUpperCase())
      throw new Error('Nhận xét này dành cho nhóm ' + nhom + '; em thuộc nhóm ' + me.nhom + ' nên không trả lời được.');
    kho_().getSheetByName('PhanHoi').appendRow([new Date(), me.email, "'" + me.mssv, me.ten, me.nhom, ma, y, p]);
    const ph = oPhanHoi_(ma, tuFormMap_(), cacPhanHoi_());
    sh.getRange(i + 2, 4, 1, 3).setNumberFormat('@').setValues([ph]);
  } finally {
    lock.releaseLock();
  }
  return layNhom(me.nhom, phien);
}

/** Chạy thử trong trình soạn thảo: tạo bảng và file nội bộ nếu chưa có. */
function taoBangThu() {
  Logger.log('BANG ' + bang_().getParent().getUrl());
  Logger.log('KHO (không chia sẻ) ' + kho_().getUrl());
  Logger.log('Còn gửi được ' + MailApp.getRemainingDailyQuota() + ' thư hôm nay');
}

const TRANG = `<!DOCTYPE html>
<html lang="vi"><head><base target="_top"><meta charset="utf-8">
<style>
:root{--bg:#f6f7f9;--card:#fff;--ink:#191919;--muted:#5f6368;--line:#dadce0;--accent:#1a73e8;--gv:#e8f0fe}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--ink);font:16px/1.55 Roboto,system-ui,sans-serif}
main{max-width:760px;margin:0 auto;padding:20px 16px 60px}h1{font-size:24px;line-height:1.2;margin:0 0 4px}
.sub{color:var(--muted);font-size:14px;margin-bottom:16px}.me{background:var(--card);border:1px solid var(--line);border-radius:10px;padding:10px 14px;margin-bottom:14px;font-size:15px}
form.s{display:flex;gap:8px;margin-bottom:18px}input,select,textarea,button{font:inherit}
input[type=text]{flex:1;min-height:44px;padding:8px 12px;border:1px solid var(--line);border-radius:8px;font-size:16px}
button{min-height:44px;padding:0 16px;border:0;border-radius:8px;background:var(--accent);color:#fff;font-weight:500;cursor:pointer}
button.ghost{background:none;color:var(--accent);border:1px solid var(--line)}button:disabled{opacity:.5}
.c{background:var(--card);border:1px solid var(--line);border-radius:10px;padding:14px 16px;margin-bottom:12px}
.c.gv{border-left:4px solid var(--accent);background:linear-gradient(var(--gv),var(--gv)) top/100% 0 no-repeat,var(--card)}
.t{white-space:pre-wrap;overflow-wrap:anywhere}.meta{display:flex;justify-content:space-between;align-items:center;gap:8px;margin-top:10px;color:var(--muted);font-size:13px}
.lab{font-size:13px;color:var(--accent);font-weight:500;margin-bottom:4px}
.r{border-left:3px solid #34a853;background:#f1f8f3;padding:8px 10px;border-radius:6px;margin-top:8px;font-size:15px}.r b{font-weight:500}
.box{margin-top:10px;border-top:1px dashed var(--line);padding-top:10px}.box label{display:block;font-size:15px;margin:4px 0;min-height:28px}
textarea{width:100%;min-height:110px;padding:8px 10px;border:1px solid var(--line);border-radius:8px;font-size:16px}
.row{display:flex;justify-content:space-between;align-items:center;gap:8px;margin-top:6px}.cnt{font-size:13px;color:var(--muted)}.cnt.over{color:#d93025}
.err{color:#d93025;font-size:14px;margin-top:6px}.ok{color:#188038;font-size:14px;margin-top:6px}.empty{color:var(--muted)}
:focus-visible{outline:2px solid var(--accent);outline-offset:2px}
</style></head><body><main>
<h1>Nhận xét và phản hồi</h1>
<div class="sub">Bài tập nhóm giữa kỳ – VNU1001. Đọc nhận xét, bấm <b>Trả lời</b> ngay dưới nhận xét, chọn ý kiến, viết tối đa 1000 ký tự và bấm Gửi.</div>
<div class="me" id="me">Đang tải…</div>
<div class="c" id="login" hidden>
<h2 style="margin:0 0 6px;font-size:18px">Đăng nhập</h2>
<div class="sub" style="margin-bottom:10px">Nhập email em đã đăng ký với cô (hoặc mãSV@hus.edu.vn). Trang gửi mã 6 số vào email đó.</div>
<form class="s" id="fe"><input type="text" id="em" inputmode="email" autocomplete="email" placeholder="Email của em" aria-label="Email"><button id="be">Gửi mã</button></form>
<form class="s" id="fm" hidden><input type="text" id="ma" inputmode="numeric" autocomplete="one-time-code" maxlength="6" placeholder="Mã 6 số trong email" aria-label="Mã đăng nhập"><button id="bm">Đăng nhập</button></form>
<div id="lmsg"></div>
</div>
<form class="s" id="f" hidden><input type="text" id="q" placeholder="Mã nhóm, ví dụ A5.01" aria-label="Mã nhóm"><button>Xem</button></form>
<div id="out"></div>
</main>
<script>
{
const NHOM0 = <?= nhom ?>, MA0 = <?= ma ?>;
let CFG = null, PHIEN = '';
try { PHIEN = localStorage.getItem('vnu1001_phien') || ''; } catch (e) {}
const luu = v => { PHIEN = v || ''; try { v ? localStorage.setItem('vnu1001_phien', v) : localStorage.removeItem('vnu1001_phien'); } catch (e) {} };
const run = () => google.script.run;
const $ = id => document.getElementById(id);
const el = (tag, cls, text) => { const e = document.createElement(tag); if (cls) e.className = cls; if (text != null) e.textContent = text; return e; };
const norm = q => { q = String(q).trim().toUpperCase().replace(/\\s+/g, ''); const m = q.match(/^A?(\\d+)\\.(\\d+)$/); return m ? 'A' + m[1] + '.' + m[2].padStart(2, '0') : q; };

function box(it, gid) {
  const b = el('div', 'box');
  const rs = el('div');
  CFG.yk.forEach((y, i) => { const l = el('label'); const r = el('input'); r.type = 'radio'; r.name = 'y' + it.ma; r.value = y; if (!i) r.required = true; l.append(r, ' ' + y); rs.append(l); });
  const ta = el('textarea'); ta.maxLength = CFG.max; ta.placeholder = 'Nhóm tiếp thu điều gì, hoặc vì sao chưa đồng ý (lịch sự, ngắn gọn).';
  ta.setAttribute('aria-label', 'Nội dung phản hồi');
  const cnt = el('span', 'cnt', '0/' + CFG.max), send = el('button', '', 'Gửi'), msg = el('div');
  ta.oninput = () => { cnt.textContent = ta.value.length + '/' + CFG.max; cnt.classList.toggle('over', ta.value.length >= CFG.max); };
  const row = el('div', 'row'); row.append(cnt, send);
  send.onclick = () => {
    const y = (b.querySelector('input:checked') || {}).value;
    if (!y) { msg.className = 'err'; msg.textContent = 'Em chọn một ý kiến.'; return; }
    if (!ta.value.trim()) { msg.className = 'err'; msg.textContent = 'Em viết nội dung phản hồi.'; return; }
    send.disabled = true; msg.className = ''; msg.textContent = 'Đang gửi…';
    google.script.run.withSuccessHandler(d => { d.sent = it.ma; render(d); }).withFailureHandler(e => {
      send.disabled = false; msg.className = 'err'; msg.textContent = e.message; }).guiPhanHoi(it.ma, y, ta.value, PHIEN);
  };
  b.append(rs, ta, row, msg);
  return b;
}

function card(it, gid) {
  const c = el('div', 'c' + (it.gv ? ' gv' : '')); c.dataset.ma = it.ma;
  if (it.gv) c.append(el('div', 'lab', 'Nhận xét theo rubric'));
  c.append(el('div', 't', it.text));
  it.rep.forEach(r => { const d = el('div', 'r'); const h = el('b', '', (r.ten ? r.ten + ' · ' : '') + (r.y || 'Phản hồi')); d.append(h, el('div', 't', r.p)); c.append(d); });
  const meta = el('div', 'meta'); meta.append(el('span', '', 'Mã ' + it.ma));
  const mine = CFG.me && CFG.me.nhom.toUpperCase() === gid;
  if (mine) {
    const btn = el('button', 'ghost', 'Trả lời'); let open = null;
    btn.onclick = () => { if (open) { open.remove(); open = null; btn.textContent = 'Trả lời'; return; } open = box(it, gid); c.append(open); btn.textContent = 'Đóng'; open.querySelector('input').focus(); };
    meta.append(btn);
    if (it.ma === MA0 && !card.opened) { card.opened = true; setTimeout(() => { btn.click(); c.scrollIntoView({ block: 'center' }); }, 50); }
  }
  c.append(meta);
  return c;
}

function render(d) {
  const out = $('out'); out.textContent = '';
  out.append(el('h2', '', 'Nhóm ' + d.nhom));
  if (!d.items.length) { out.append(el('p', 'empty', 'Chưa có nhận xét cho nhóm này (hoặc mã nhóm chưa đúng).')); return; }
  const gv = d.items.filter(x => x.gv), pe = d.items.filter(x => !x.gv);
  gv.forEach(x => out.append(card(x, d.nhom)));
  if (pe.length) out.append(el('h3', '', pe.length + ' nhận xét từ các nhóm khác'));
  pe.forEach(x => out.append(card(x, d.nhom)));
  if (d.sent) { const c = out.querySelector('[data-ma="' + d.sent + '"]'); if (c) { c.append(el('div', 'ok', 'Đã gửi phản hồi, bảng tổng hợp đã cập nhật.')); c.scrollIntoView({ block: 'center' }); } }
}

function show(gid) {
  gid = norm(gid); if (!gid) return;
  $('q').value = gid; $('out').textContent = 'Đang tải…';
  google.script.run.withSuccessHandler(render).withFailureHandler(e => $('out').textContent = e.message).layNhom(gid, PHIEN);
}

$('f').onsubmit = e => { e.preventDefault(); show($('q').value); };

function batDau(c) {
  CFG = c; const me = $('me'); me.textContent = '';
  if (c.me) {
    $('login').hidden = true; $('f').hidden = false;
    me.append('Em: ', el('b', '', c.me.ten), ' – ' + c.me.mssv + ', nhóm ' + c.me.nhom + '. Em trả lời được các nhận xét của nhóm mình. ');
    const a = el('a', '', 'Xem bảng tổng hợp cả lớp'); a.href = c.bang; a.target = '_blank';
    const out = el('a', '', 'Đăng xuất'); out.href = '#'; out.onclick = ev => { ev.preventDefault(); run().dangXuat(PHIEN); luu(''); location.reload(); };
    me.append(a, ' · ', out);
    show(NHOM0 || c.me.nhom);
  } else {
    if (PHIEN) luu('');
    me.textContent = 'Em đăng nhập để xem nhận xét và phản hồi cho nhóm mình.';
    $('login').hidden = false; $('f').hidden = true; $('out').textContent = '';
  }
}

const lmsg = (t, ok) => { $('lmsg').className = ok ? 'ok' : 'err'; $('lmsg').textContent = t; };
$('fe').onsubmit = e => {
  e.preventDefault(); const em = $('em').value.trim(); if (!em) return;
  $('be').disabled = true; lmsg('Đang gửi mã…', true);
  run().withSuccessHandler(() => { $('be').disabled = false; $('fm').hidden = false; $('ma').focus();
    lmsg('Đã gửi mã tới ' + em + '. Em xem hộp thư (cả mục Spam), mã có hiệu lực 10 phút.', true); })
    .withFailureHandler(err => { $('be').disabled = false; lmsg(err.message); }).guiMa(em);
};
$('fm').onsubmit = e => {
  e.preventDefault(); $('bm').disabled = true;
  run().withSuccessHandler(r => { $('bm').disabled = false; luu(r.phien); lmsg('', true); batDau(r.info); })
    .withFailureHandler(err => { $('bm').disabled = false; lmsg(err.message); }).xacNhan($('em').value.trim(), $('ma').value.trim());
};

run().withSuccessHandler(batDau).withFailureHandler(e => $('me').textContent = e.message).khoiDong(PHIEN);
}
</script></body></html>`;

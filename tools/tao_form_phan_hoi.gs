/**
 * Tạo Google Form "Phản hồi nhận xét chấm chéo" và nối câu trả lời vào CHÍNH file phiếu chấm chéo.
 *
 * Cách dùng (làm một lần, khoảng 2 phút):
 *  1. Mở file Google Sheet phiếu chấm chéo (file nhận câu trả lời của form chấm chéo).
 *  2. Menu Tiện ích mở rộng > Apps Script. Xóa đoạn mã mẫu, dán toàn bộ file này vào, bấm Lưu.
 *  3. Chọn hàm taoFormPhanHoi, bấm Chạy, cấp quyền khi Google hỏi.
 *  4. Mở "Nhật ký thực thi": chép dòng "Link điền sẵn" dán vào config.yaml, mục feedback_form.prefill_url.
 *
 * Kết quả: một form mới trong Drive của cô, câu trả lời đổ vào sheet "Phan_hoi_nhan_xet" của file phiếu chấm.
 */
function taoFormPhanHoi() {
  // Gắn vào file đang mở (Apps Script mở từ Google Sheet); nếu chạy riêng thì tạo file câu trả lời mới trong Drive.
  let ss = null;
  try { ss = SpreadsheetApp.getActiveSpreadsheet(); } catch (e) {}
  if (!ss) ss = SpreadsheetApp.create('Phản hồi nhận xét chấm chéo – VNU1001 (câu trả lời)');
  const truoc = ss.getSheets().map(function (s) { return s.getSheetId(); });

  const form = FormApp.create('Phản hồi nhận xét chấm chéo – Bài tập nhóm giữa kỳ');
  form.setDescription(
    'Nhóm em phản hồi một nhận xét đã nhận được trong đợt chấm chéo. ' +
    'Mã nhận xét và mã nhóm đã được điền sẵn khi em bấm nút "Phản hồi" trên trang tra cứu. ' +
    'Mỗi nhận xét một lần gửi; em có thể gửi nhiều lần cho nhiều nhận xét.');
  // thu email để kiểm tra người phản hồi đúng là thành viên nhóm được nhận xét
  try { form.setEmailCollectionType(FormApp.EmailCollectionType.VERIFIED); }
  catch (e) { form.setCollectEmail(true); }
  try { form.setRequireLogin(true); } catch (e) { /* chỉ có ở tài khoản tổ chức (VNU) */ }
  form.setAllowResponseEdits(true);
  form.setConfirmationMessage('Đã ghi nhận phản hồi của nhóm em. Cảm ơn em!');

  const ma = form.addTextItem().setTitle('Mã nhận xét')
    .setHelpText('Điền sẵn, không cần sửa.').setRequired(true);
  const nhom = form.addTextItem().setTitle('Mã nhóm của em')
    .setHelpText('Điền sẵn, không cần sửa.').setRequired(true);
  form.addMultipleChoiceItem().setTitle('Nhóm em thấy nhận xét này')
    .setChoiceValues(['Đồng ý, nhóm sẽ rút kinh nghiệm', 'Đồng ý một phần', 'Chưa đồng ý', 'Cần trao đổi thêm'])
    .setRequired(true);
  form.addParagraphTextItem().setTitle('Phản hồi của nhóm')
    .setHelpText('Giải thích ngắn gọn, lịch sự: nhóm tiếp thu điều gì, hoặc vì sao chưa đồng ý.')
    .setRequired(true);

  form.setDestination(FormApp.DestinationType.SPREADSHEET, ss.getId());
  SpreadsheetApp.flush();
  Utilities.sleep(4000);
  const moi = ss.getSheets().filter(function (s) { return truoc.indexOf(s.getSheetId()) < 0; });
  if (moi.length) {
    moi[0].setName('Phan_hoi_nhan_xet');
  } else {
    Logger.log('Chưa thấy sheet câu trả lời mới: hãy đổi tên sheet câu trả lời của form này thành Phan_hoi_nhan_xet.');
  }

  const prefill = form.createResponse()
    .withItemResponse(ma.createResponse('MA_NHAN_XET'))
    .withItemResponse(nhom.createResponse('MA_NHOM'))
    .toPrefilledUrl();
  Logger.log('Link điền sẵn (dán vào config.yaml, feedback_form.prefill_url):\n' + prefill);
  Logger.log('Link sửa form: ' + form.getEditUrl());
  Logger.log('File câu trả lời: ' + ss.getUrl());
}

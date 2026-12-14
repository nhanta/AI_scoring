# AI_scoring – Chấm bài theo rubric, tổng hợp chấm chéo và phản hồi nhận xét

Công cụ cho học phần **VNU1001** (bài tập nhóm giữa kỳ, video YouTube). Gồm bốn phần:

1. **AI chấm theo rubric.** Gemini xem và nghe video, đọc báo cáo quá trình (PDF/DOCX trên Drive), rồi chấm theo đúng
   rubric của đề: Nội dung 3, Thuyết trình 2, Sản phẩm video 3, Báo cáo 2, tổng 10. AI chấm **từng khía cạnh** của tiêu
   chí, mỗi khía cạnh có mức, câu rubric khớp, việc nhóm đã làm, dẫn chứng kèm mốc thời gian, và còn thiếu gì để lên mức trên.
2. **Tổng hợp chấm chéo theo SOP_01.** Làm sạch phiếu Google Form, rồi tính G_self, G_peer (cắt tỉa), σ, G_final,
   điểm cá nhân P_i (theo bảng tự đánh giá trong báo cáo), thưởng P_qty, P_qual và P_final.
3. **Nhận xét và phản hồi.** Nhận xét được lọc và che tên, rồi đưa lên trang tra cứu và bảng tổng hợp cho lớp. Các nhóm
   trả lời từng nhận xét qua Google Form; phản hồi được kiểm tra và đưa ngược lên bảng.
4. **Đối chiếu** điểm AI với điểm chấm chéo: độ lệch, danh sách nhóm cần xem lại.

**Điểm AI chỉ để tham khảo và đối chiếu; giảng viên là người chốt điểm.**

## Cài đặt (một lần)

```powershell
pip install -r requirements.txt
```

- Cần thêm `ffmpeg` (chỉ dùng cho video nộp qua Drive).
- Lấy **Gemini API key** tại <https://aistudio.google.com/apikey>, chép `.env.example` thành `.env` rồi điền key.
- Chép `courses/VNU1001-giuaky/config.local.example.yaml` thành `config.local.yaml` (cùng thư mục) rồi điền link thật
  (xem mục [Dữ liệu riêng tư](#dữ-liệu-riêng-tư-không-đưa-lên-git)).

Trên Windows, đặt `PYTHONIOENCODING=utf-8` trước khi chạy để in được tiếng Việt:

```powershell
$env:PYTHONIOENCODING="utf-8"
```

## Sử dụng

```powershell
python grade.py courses/VNU1001-giuaky check          # kiểm tra danh sách, đo thời lượng video (miễn phí)
python grade.py courses/VNU1001-giuaky ai --limit 3   # chấm thử 3 nhóm, xem kết quả rồi mới chấm hết
python grade.py courses/VNU1001-giuaky ai             # chấm tất cả nhóm
python grade.py courses/VNU1001-giuaky peer           # tổng hợp chấm chéo + nhận xét + phản hồi, cập nhật Google Sheet cho lớp
python grade.py courses/VNU1001-giuaky report         # xuất lại Excel + dashboard
python grade.py courses/VNU1001-giuaky all            # check -> ai -> peer -> report
```

Bài đã chấm được lưu trong `cache/`. Chạy lại **không tốn tiền**: chỉ những bài mới, bài đổi link, bài có báo cáo thay
đổi, hoặc khi đổi rubric/prompt thì mới chấm lại.

### Kết quả (thư mục `output/`, không lên git)

| File | Dành cho | Nội dung |
|---|---|---|
| `ket_qua_cham.xlsx` | Giảng viên | Điểm AI, chi tiết từng khía cạnh, chấm chéo theo SOP, điểm cá nhân, phản hồi và các log loại phiếu. **Có tên, mã SV.** |
| `dashboard.html` | Giảng viên | Biểu đồ, bảng đối chiếu AI và chấm chéo, chi tiết từng nhóm. Mở bằng trình duyệt. |
| `tra_cuu_nhan_xet.html` | Sinh viên | Nhập mã nhóm để xem nhận xét; mỗi nhận xét có nút Phản hồi. Đã che tên, mã SV. |
| `bang_tong_hop_nhan_xet.xlsx` | Sinh viên | Bảng tổng hợp nhận xét và phản hồi theo mẫu `ProjectComments`. Cũng được đẩy lên Google Sheet. |
| `nhan_xet_theo_nhom.xlsx` | Sinh viên | Nhận xét xếp theo nhóm, có cột phản hồi. |

## Chi phí AI

Một video 6 phút ở độ phân giải thấp tốn khoảng 36.000 token đầu vào. Với 117 nhóm, `gemini-3.8-flash` (mặc định) tốn
khoảng **5 USD** cho một lần chấm; phần ghi nhận theo từng khía cạnh làm câu trả lời dài hơn nên có thể nhỉnh hơn.
Đặt `runs: 3` trong `config.yaml` để chấm 3 lần lấy trung vị (ổn định hơn, tốn gấp 3).

Gói miễn phí của Gemini chỉ có **20 lượt mỗi ngày cho mỗi model**, không đủ cho cả lớp: cần bật thanh toán cho key.

## Cách chấm theo rubric

- `rubric.yaml` chép **nguyên văn** từ file "Yêu cầu và Rubric" của đề. Các ý của Mức 1–4 được xếp vào từng khía cạnh
  của tiêu chí (ví dụ Nội dung: Nghiên cứu ý tưởng, Phân tích ứng dụng, Tính thực tiễn).
- Với mỗi khía cạnh, AI phải: mô tả nhóm đã làm gì, đưa dẫn chứng có mốc thời gian, so với câu mô tả của cả 4 mức rồi chép
  câu khớp, và nói rõ còn thiếu gì để lên mức trên.
- **Mức tiêu chí do code tính** (trung vị mức các khía cạnh), điểm được ép vào dải của mức theo % điểm tối đa
  (Mức 1: 0–40%, Mức 2: 41–60%, Mức 3: 61–80%, Mức 4: 81–100%; ví dụ Nội dung Mức 4 = 2,5–3).
- **Điểm tổng = cộng điểm các tiêu chí** (mục V của đề), xếp loại theo bảng của đề (Xuất sắc 8,1–10; Tốt 6,1–8;
  Trung bình 4,1–6; Yếu dưới 4). Thiếu báo cáo: tiêu chí Báo cáo Mức 1, 0 điểm. Báo cáo không bị trừ điểm vì số trang.
- **Thời lượng video do máy đo** (yt-dlp/ffprobe), không để AI đoán; cũng dùng để kiểm tra thời lượng khai trên phiếu chấm chéo.
- `temperature = 0`. Bài không chấm được (link thư mục Drive, video riêng tư) hoặc bất thường được đánh dấu để giảng viên xem.
- Phiếu chấm chéo dùng thang 30/20/30/20, tức điểm rubric × 10.

## Tổng hợp chấm chéo (SOP_01)

- Chạy trên phiếu kỳ trước (2.055 phiếu), bộ lọc giữ 1.872 phiếu hợp lệ, **98,2% trùng với bản giảng viên làm sạch tay**.
- Bộ lọc tự sửa lỗi gõ mã nhóm khi loại phiếu đã chỉ rõ nhóm đúng (gõ nhầm lớp, "Nhóm 6 lớp A07", "0906", "9.2"...).
  Dòng được sửa ghi ở cột `Target_Repaired` trong sheet `Clean_Data`.
- **Thưởng chấm chéo tính cả phiếu tự chấm** (loại 1, 2, 3 hợp lệ): đủ 3 phiếu mới được thưởng; từ phiếu thứ 4, mỗi phiếu
  +0,1, tối đa 0,5. Muốn chỉ tính phiếu chấm nhóm khác thì đặt `count_self_review: false`.
- **Điểm cá nhân:** AI chép bảng tự đánh giá mức đóng góp ở cuối báo cáo, khớp từng SV theo mã SV (không có thì theo họ tên).
  S_i = điểm đánh giá trung bình (thang 10; nếu nhóm ghi % thì quy về thang 10), P_i = G_final + (S_i − S̄)·K.
  Nhóm không có bảng hoặc đánh giá ngang nhau thì cả nhóm cùng điểm. Bảng chép được ở sheet `Tu_danh_gia`.

Chạy lại trên dữ liệu kỳ trước (danh sách SV nằm ngay trong file phiếu), kết quả ra `output/ky_truoc/`:

```powershell
python grade.py courses/VNU1001-giuaky peer --peer-source "docs/2. Phiếu chấm Bài tập nhóm giữa kì (Responses) - Clean Data.xlsx" --peer-sheet "Form Responses 1" --peer-students-sheet "UET.All-Sinhvien" --out output/ky_truoc
```

## Nhận xét và phản hồi của các nhóm

### Lọc nhận xét

Bỏ ý kiến trống, chỉ khen chung chung ("tốt", "rất hay", "bài làm xuất sắc") và câu lặp lại. Lọc theo nghĩa chứ không
theo độ dài: câu ngắn mà cụ thể như "phụ đề rõ ràng" vẫn được giữ. Họ tên, mã SV, email xuất hiện trong nội dung được thay
bằng "(tên)", "(mã SV)", "(email)". Sheet `Nhan_xet_theo_nhom` (file của giảng viên) có cột `Ly_do_an` để rà lại.

### Trang phản hồi (trả lời ngay dưới nhận xét)

Sinh viên mở **trang phản hồi** (web app `tools/bang_tong_hop.gs`) và **đăng nhập bằng mã gửi qua email**: nhập email có
trong danh sách lớp, nhận mã 6 số, nhập mã là vào (trang nhớ đăng nhập 30 ngày trên máy đó). Trang tự mở nhóm của em; em đọc
nhận xét nào thì bấm **Trả lời** ngay dưới nhận xét đó, chọn ý kiến (đồng ý / đồng ý một phần / chưa đồng ý / cần trao đổi
thêm), viết **tối đa 1000 ký tự** và bấm **Gửi**. Phản hồi ghi ngay vào bảng tổng hợp trên Google Sheet, không cần chờ
chạy lại công cụ.

```
Form chấm chéo ──> Sheet phiếu ──> grade.py peer ──> bảng tổng hợp (Google Sheet, lớp được xem/nhận xét)
                                        │                      ^
                                        │ danh sách lớp        │ ghi ngay khi em bấm Gửi
                                        v                      │
                                   web app ── trang phản hồi (đăng nhập bằng mã email) ──┘
```

- **Danh tính lấy từ danh sách lớp:** cột **`Email`** trong sheet `DS Sinhviên` (mọi miền, kể cả Gmail; nhiều email cách
  nhau bởi `;`). Công cụ tự thêm email Google của người nộp phiếu chấm chéo, ghép theo mã SV em ghi trên phiếu (bỏ email
  gắn với hơn một mã SV); danh sách đầy đủ ghi ra `output/email_sinh_vien.xlsx` để cô xem và dán vào `DS Sinhviên`.
  Em chưa có email nào thì dùng `mãSV@hus.edu.vn`. Chưa đăng nhập thì không xem và không gửi được gì.
- Mã có hiệu lực 10 phút, sai 5 lần phải xin mã mới, mỗi email chờ 1 phút giữa hai lần gửi mã. Thư gửi từ tài khoản triển
  khai web app (giới hạn của Google Workspace khoảng 1500 thư/ngày; công cụ dừng ở 1200).
- **Người trả lời** lấy từ email đã đăng nhập, không phải tự khai. Chỉ thành viên nhóm được nhận xét mới thấy nút Trả lời;
  máy chủ kiểm tra lại khi gửi. Gửi lại thì lấy bản mới nhất của em.
- Danh sách lớp (để biết em thuộc nhóm nào) và nhật ký phản hồi có email nằm trong file **"Dữ liệu nội bộ – phản hồi nhận
  xét VNU1001 (không chia sẻ)"** trong Drive của người triển khai. Không chia sẻ file này.
- Mỗi nhận xét có **mã** (ví dụ `A5.01-2738e`, nhận xét theo rubric là `A5.01-GV`), giữ nguyên qua các lần chạy và không
  suy ngược ra người chấm. Link Trả lời trong bảng và trên trang tra cứu mở trang phản hồi đúng nhận xét đó.
- Mỗi lần chạy `peer`, công cụ gửi danh sách lớp lên web app và lấy các phản hồi về: chúng có trong trang tra cứu và sheet
  `Phan_hoi_nhan_xet` của `ket_qua_cham.xlsx`.
- Google Form phản hồi (`tools/tao_form_phan_hoi.gs`) vẫn dùng được nếu chưa có trang phản hồi; phản hồi qua form được gộp
  chung.

**Giới hạn 1000 ký tự:** áp dụng cho phản hồi (trang và máy chủ đều chặn) và cho nhận xét theo rubric (bản gọn, xem dưới).
Nhận xét chấm chéo do sinh viên viết trên form của giảng viên: đặt giới hạn ở form đó (câu hỏi đoạn văn > ⋮ > Xác thực câu
trả lời > Độ dài > Số ký tự tối đa > 1000). Công cụ báo số nhận xét dài quá 1000 ký tự khi chạy `peer`.

### Bảng tổng hợp cho lớp (mẫu `ProjectComments`)

Cột: Timestamp · Nhóm được chấm · Nhận xét thêm · **Phản hồi của nhóm · Người phản hồi · Mã SV phản hồi · Ghi chú**
(tô cam nhạt) · Mã nhận xét · Trả lời (link mở trang phản hồi). Lớp chỉ cần quyền **xem** hoặc **nhận xét**: phản hồi đi
qua trang, không ai phải sửa trực tiếp bảng.

Mỗi lần chạy `peer` công cụ ghi lại bảng qua web app, **giữ nguyên cột Ghi chú** giảng viên đã gõ và các phản hồi đã gửi
trên trang (khớp theo mã nhận xét).

### Nhận xét theo rubric cho sinh viên (giảng viên duyệt trước)

Nhận xét AI chấm theo rubric **chỉ hiện cho sinh viên khi giảng viên đã duyệt**. Mỗi lần chạy `peer`, công cụ tạo hoặc cập
nhật `courses/VNU1001-giuaky/duyet_nhan_xet_ai.xlsx` (không lên git), mỗi nhóm một dòng kèm tổng điểm, xếp loại, mức
từng tiêu chí và tóm tắt. Giảng viên điền:

| Cột | Ý nghĩa |
|---|---|
| `Duyet` | gõ `x`: nhóm này hiện nhận xét theo rubric cho sinh viên |
| `Hien_diem` | gõ `x`: hiện cả điểm từng tiêu chí và tổng (mặc định chỉ hiện mức) |
| `Loi_nhan_cua_co` | lời nhắn thêm, hiện ở đầu phần nhận xét |

Các cột này được giữ nguyên qua các lần chạy. Đóng file Excel trước khi chạy để công cụ ghi được nhóm mới.

Với nhóm đã duyệt, nhận xét hiện ở mục **"Nhận xét theo rubric"** đầu trang phản hồi và trang tra cứu (mức từng tiêu chí,
để lên mức trên, góp ý, điểm mạnh) và ở dòng đầu (nền xanh nhạt) của nhóm trong bảng tổng hợp, mã `<nhóm>-GV`. Đây là bản
gọn **tối đa 1000 ký tự**: lời nhắn của cô, tổng, mức và một câu nhận xét cho mỗi tiêu chí, rồi tới điều cần làm để lên mức
trên, góp ý, điểm mạnh nếu còn chỗ (không cắt giữa câu). Bản đầy đủ từng khía cạnh vẫn ở dashboard và sheet `AI_Chi_tiet`
cho giảng viên. Các em trả lời như với nhận xét chấm chéo. Nhận xét được
ghi rõ nguồn "AI hỗ trợ, giảng viên đã duyệt" và đã che tên, mã SV; phần bảng tự đánh giá thành viên không được hiện.

### Thiết lập Google (một lần)

Làm trong tài khoản Google sẽ giữ form và bảng:

1. **Form phản hồi:** <https://script.google.com> > Dự án mới > dán `tools/tao_form_phan_hoi.gs` > chạy `taoFormPhanHoi`,
   cấp quyền. Nhật ký thực thi in ra **link điền sẵn** (`feedback_form.prefill_url`) và **file câu trả lời**
   (`feedback_form.source`). Mở quyền xem bằng link cho file câu trả lời để công cụ đọc được.
2. **Bảng tổng hợp và trang phản hồi:** trong dự án Apps Script, dán `tools/bang_tong_hop.gs`, chạy `taoBangThu` một lần
   (cấp quyền đọc/ghi Sheet và gửi email), rồi triển khai **hai lần** dưới dạng Ứng dụng web, cả hai Thực thi với tư cách:
   Tôi, Truy cập: **Bất kỳ ai**:
   - bản thứ nhất → URL vào `feedback_form.sheet_webapp` (chỉ công cụ dùng, không chia sẻ);
   - bản thứ hai → URL vào `feedback_form.reply_page` và gửi cho lớp.
   Đặt `feedback_form.sheet_token` là một chuỗi ngẫu nhiên dài; lần chạy `peer` đầu tiên gán mã này cho web app, sau đó web
   app từ chối dữ liệu không có đúng mã. Sửa code thì vào Quản lý tùy chọn triển khai, sửa từng bản, chọn Phiên bản mới
   (URL giữ nguyên).
3. Chia sẻ bảng tổng hợp: Bất kỳ ai có đường liên kết, quyền Người xem hoặc Người nhận xét.
4. Ghi các link vào `config.local.yaml`.

Muốn tắt web app: Apps Script > Triển khai > Quản lý tùy chọn triển khai > Lưu trữ.

## Dữ liệu riêng tư (không đưa lên git)

`.gitignore` đã loại các thứ sau, **đừng ép thêm vào git**:

| Đường dẫn | Lý do |
|---|---|
| `.env` | Gemini API key |
| `courses/*/config.local.yaml` | Link Sheet dữ liệu SV (ai có link đều xem được), URL web app (ai có URL ghi được bảng) |
| `courses/*/docs/` | Danh sách SV, phiếu chấm, tài liệu của giảng viên |
| `courses/*/output/`, `courses/*/cache/` | Kết quả có tên, mã SV, email |
| `courses/*/duyet_nhan_xet_ai.xlsx` | Lựa chọn duyệt của giảng viên, điểm AI từng nhóm |

`config.yaml` chỉ chứa tham số chung; các giá trị trong `config.local.yaml` ghi đè lên nó. Mẫu ở `config.local.example.yaml`.

Trước khi đẩy lên git, kiểm tra nhanh:

```powershell
git status --ignored
```

## Cấu trúc

```
grade.py                         lệnh chạy
scoring/                         mã nguồn: registry, media, ai_grader, ai_feedback, peer, feedback, compare, export, dashboard, util
tools/
  tao_form_phan_hoi.gs           Apps Script tạo Google Form phản hồi nhận xét
  bang_tong_hop.gs               Apps Script (web app) ghi bảng tổng hợp lên Google Sheet
courses/VNU1001-giuaky/
  config.yaml                    model, tham số SOP (λ, trọng số, ngưỡng...), cấu hình form
  config.local.example.yaml      mẫu link riêng tư -> chép thành config.local.yaml
  rubric.yaml                    rubric (đổi rubric thì bài sẽ được chấm lại)
  duyet_nhan_xet_ai.xlsx         giảng viên duyệt nhận xét AI cho sinh viên xem (tự tạo, không lên git)
  docs/  cache/  output/         dữ liệu và kết quả, chỉ để trên máy
```

Muốn dùng cho một bài video khác: sao chép thư mục `courses/VNU1001-giuaky`, sửa `config.yaml`, `rubric.yaml` và tạo
`config.local.yaml` mới.

"""Nhận xét chấm chéo cho các nhóm tra cứu: lấy từ phiếu đã làm sạch (đúng nhóm được chấm),
bỏ ý kiến trống / sáo rỗng, xuất trang tra cứu theo mã nhóm và file Excel chia sẻ (không có tên, mã SV).

Lọc theo NGHĨA chứ không theo độ dài: "phụ đề rõ ràng", "nói hơi nhanh" tuy ngắn vẫn được giữ;
chỉ bỏ khi mọi từ trong câu đều là lời khen/đệm chung chung ("rất hay", "bài làm tốt", "nhóm bạn làm xuất sắc ạ").
"""
from __future__ import annotations

import hashlib
import json
import re
from datetime import datetime
from pathlib import Path

import pandas as pd

from .util import fold

# từ (đã bỏ dấu) mang nghĩa khen/đệm chung chung, không cho nhóm thông tin gì để cải thiện
GENERIC = set("""
tot hay rat qua gioi ok oke okela oki okie good nice great perfect excellent wow
duoc bai lam nhom ban cac cua minh xuat sac xac tuyet voi kha on chat luong san pham
em thay day la mot a nha nhe nhen va cung dep sang tao chin chu chinh video clip
thuyet trinh cam khong ko k co gi them y kien gop nhan xet het tam tuong doi hoan thanh
xin chuc mung tham khao nhieu diem an vay the nay that su cuc ki ky sieu oi nhat
toi chung muon noi rang lam roi da dang qua hap dan thu vi on ap hoan hao dinh dinh cao
muoi trai nghiem yeu thich thich rat la ve tren tuyet vat ne
peak sao nghia nhia dat phuc kien thuc bo ich hoc xiu
""".split()) | {str(i) for i in range(0, 11)}


def is_meaningful(text: str) -> tuple[bool, str]:
    t = str(text or "").strip()
    if not t or not re.search(r"\w", t):
        return False, "trống"
    words = re.findall(r"[a-z0-9]+", fold(t))
    if not words:
        return False, "trống"
    if all(w in GENERIC for w in words):
        return False, "sáo rỗng"
    return True, ""


def make_masker(students: pd.DataFrame | None):
    """Che họ tên, mã SV, email xuất hiện TRONG nội dung nhận xét (trang tra cứu có thể được chia sẻ công khai)."""
    names = sorted({str(n).strip() for n in (students["name"] if students is not None else []) if len(str(n).split()) >= 2},
                   key=len, reverse=True)
    tokens = {w for n in names for w in n.split()}
    full = re.compile("|".join(re.escape(n) for n in names), re.I) if names else None
    cap = r"[A-ZĐÀ-Ỹ][a-zđà-ỹ]*"
    after = re.compile(rf"\b(bạn|b\.|thành viên|tv|nhóm trưởng|trưởng nhóm|anh|chị|cậu|em)(\s+)({cap}(?:\s+{cap}){{0,3}})")

    def mask(text: str) -> str:
        t = str(text or "")
        if full:
            t = full.sub("(tên)", t)
        t = after.sub(lambda m: m.group(1) + m.group(2) + "(tên)" if m.group(3).split()[0] in tokens else m.group(0), t)
        t = re.sub(r"[\w.+-]+@[\w-]+\.[\w.]+", "(email)", t)
        return re.sub(r"\b\d{8}\b", "(mã SV)", t)

    return mask


def comment_code(group: str, ts, reviewer) -> str:
    """Mã nhận xét ổn định qua các lần chạy (cùng phiếu -> cùng mã), không suy ra được người viết. Ví dụ A5.01-3f9c2."""
    h = hashlib.sha1(f"{group}|{ts}|{reviewer}".encode("utf-8")).hexdigest()[:5]
    return f"{group}-{h}"


REPLY_CHOICES = ["Đồng ý, nhóm sẽ rút kinh nghiệm", "Đồng ý một phần", "Chưa đồng ý", "Cần trao đổi thêm"]


def load_replies(xls, sheet: str = "") -> pd.DataFrame:
    """Đọc sheet câu trả lời của form phản hồi (tự tìm sheet có cột 'Mã nhận xét' nếu không chỉ định)."""
    from .util import find_col, read_table

    names = [sheet] if sheet else xls.sheet_names
    for name in names:
        try:
            df = read_table(xls, name, "Mã nhận xét")
        except Exception:
            continue
        if not len(df):
            continue
        col = lambda *k: find_col(df, *k)
        return pd.DataFrame({
            "Thoi_gian": pd.to_datetime(df[col("Dấu thời gian", "Timestamp")], errors="coerce", dayfirst=True),
            "Email": df[col("Địa chỉ email", "Email")].fillna("").astype(str).str.strip().str.lower(),
            "Ma_nhan_xet": df[col("Mã nhận xét")].fillna("").astype(str).str.strip(),
            "Ma_nhom_khai": df[col("Mã nhóm")].fillna("").astype(str).str.strip(),
            "Y_kien": df[col("thấy nhận xét", "Nhóm em thấy")].fillna("").astype(str).str.strip(),
            "Phan_hoi": df[col("Phản hồi của nhóm")].fillna("").astype(str).str.strip(),
        })
    return pd.DataFrame(columns=["Thoi_gian", "Email", "Ma_nhan_xet", "Ma_nhom_khai", "Y_kien", "Phan_hoi"])


def attach_replies(table: pd.DataFrame, replies: pd.DataFrame, students: pd.DataFrame, extra_codes: dict | None = None):
    """Kiểm tra từng phản hồi (mã nhận xét có thật, người gửi thuộc đúng nhóm được nhận xét), ghép vào bảng nhận xét.
    Mỗi người chỉ tính phản hồi mới nhất cho một nhận xét. Trả về (bảng nhận xét có cột phản hồi, bảng phản hồi kèm trạng thái)."""
    mask = make_masker(students)
    r = replies.copy()
    code_group = {**dict(zip(table["Ma_nhan_xet"], table["Ma_nhom"])), **(extra_codes or {})}
    email_group = {str(e).strip().lower(): g for e, g in zip(students.get("email", []), students["group_id"])
                   if "@" in str(e)}
    id_group = {str(i).strip(): g for i, g in zip(students["student_id"], students["group_id"]) if str(i).strip()}

    def sender_group(email):
        # email trong danh sách; nếu không có thì email trường dạng <mã SV>@hus.edu.vn / @vnu.edu.vn
        if email in email_group:
            return email_group[email]
        return id_group.get(email.split("@")[0]) if "@" in email else None

    email_id = {str(e).strip().lower(): str(i) for e, i in zip(students.get("email", []), students["student_id"]) if "@" in str(e)}
    id_name = dict(zip(students["student_id"].astype(str), students["name"]))
    r["Ma_nhom"] = r["Ma_nhan_xet"].map(code_group)
    r["Nhom_nguoi_gui"] = r["Email"].map(sender_group)
    r["Ma_SV"] = r["Email"].map(lambda e: email_id.get(e) or (e.split("@")[0] if e.split("@")[0] in id_group else ""))
    r["Ho_ten"] = r["Ma_SV"].map(lambda i: id_name.get(i, ""))

    def status(x):
        if pd.isna(x["Ma_nhom"]):
            return "mã nhận xét không có"
        if not x["Email"]:
            return "không có email"
        if pd.isna(x["Nhom_nguoi_gui"]):
            return "email không có trong danh sách"
        if x["Nhom_nguoi_gui"] != x["Ma_nhom"]:
            return "không phải thành viên nhóm được nhận xét"
        return "hợp lệ"

    r["Trang_thai"] = r.apply(status, axis=1) if len(r) else []
    r["Phan_hoi"] = r["Phan_hoi"].map(mask)
    ok = r[r["Trang_thai"] == "hợp lệ"].sort_values("Thoi_gian")
    dup = ok.duplicated(["Ma_nhan_xet", "Email"], keep="last")
    r.loc[dup[dup].index, "Trang_thai"] = "đã gửi lại (lấy bản mới nhất)"
    ok = ok[~dup]
    t = table.copy()
    grp = {k: v for k, v in ok.groupby("Ma_nhan_xet")}
    t["So_phan_hoi"] = t["Ma_nhan_xet"].map(lambda c: len(grp[c]) if c in grp else 0)
    t["Y_kien_nhom"] = t["Ma_nhan_xet"].map(lambda c: "; ".join(grp[c]["Y_kien"]) if c in grp else "")
    t["Phan_hoi_nhom"] = t["Ma_nhan_xet"].map(
        lambda c: "\n".join(f"[{y}] {p}" for y, p in zip(grp[c]["Y_kien"], grp[c]["Phan_hoi"])) if c in grp else "")
    t["Nguoi_phan_hoi"] = t["Ma_nhan_xet"].map(lambda c: "\n".join(grp[c]["Ho_ten"]) if c in grp else "")
    t["Ma_SV_phan_hoi"] = t["Ma_nhan_xet"].map(lambda c: "\n".join(grp[c]["Ma_SV"]) if c in grp else "")
    t["_replies"] = t["Ma_nhan_xet"].map(lambda c: [{"y": y, "p": p} for y, p in zip(grp[c]["Y_kien"], grp[c]["Phan_hoi"])] if c in grp else [])
    cols = ["Thoi_gian", "Ma_nhan_xet", "Ma_nhom", "Ma_nhom_khai", "Email", "Ma_SV", "Ho_ten", "Y_kien", "Phan_hoi", "Trang_thai"]
    return t, r[cols].sort_values(["Ma_nhom", "Ma_nhan_xet", "Thoi_gian"], na_position="last")


def build_table(clean_df: pd.DataFrame, cols: dict, students: pd.DataFrame | None = None) -> pd.DataFrame:
    """Bảng nhận xét theo nhóm (đã lọc), không chứa thông tin cá nhân người chấm; tên/mã SV trong nội dung bị che."""
    d = clean_df.copy()
    d["Comment"] = d["Comment"].map(make_masker(students))
    topic_col = cols.get("topic")
    d["Nguon"] = d["Review_Type"].map({1: "Thành viên nhóm", 2: "Nhóm khác", 3: "Nhóm khác"})
    res = d["Comment"].map(is_meaningful)
    d["Giu"] = [r[0] for r in res]
    d["Ly_do_an"] = [r[1] for r in res]
    d["_norm"] = d["Comment"].map(lambda s: re.sub(r"\W+", " ", fold(s)).strip())
    d["Trung"] = d.duplicated(["Target_Group", "_norm"]) & d["Giu"]  # cùng một câu lặp lại trong một nhóm
    d.loc[d["Trung"], ["Giu", "Ly_do_an"]] = [False, "trùng lặp"]
    d["Chu_de"] = d[topic_col].fillna("").astype(str).str.strip() if topic_col else ""
    d["Ma_nhan_xet"] = [comment_code(g, t, r) for g, t, r in zip(d["Target_Group"], d["Timestamp_"], d["Reviewer_ID"])]
    out = d[["Ma_nhan_xet", "Target_Group", "Nguon", "Comment", "Giu", "Ly_do_an", "Chu_de", "Timestamp_"]].rename(
        columns={"Target_Group": "Ma_nhom", "Comment": "Nhan_xet"})
    out["_src"] = out["Nguon"].map({"Nhóm khác": 0, "Thành viên nhóm": 1})
    return out.sort_values(["Ma_nhom", "_src", "Timestamp_"]).drop(columns=["_src"]).reset_index(drop=True)


def _topic(series: pd.Series) -> str:
    """Chủ đề nhóm = câu được người chấm ghi nhiều nhất (chuẩn hóa không dấu để gộp)."""
    s = series[series.str.len() > 3]
    if s.empty:
        return ""
    key = s.map(fold)
    top = key.value_counts().index[0]
    return s[key == top].iloc[0]


def lookup_data(title: str, table: pd.DataFrame, groups: pd.DataFrame, form_url: str = "", ai: dict | None = None) -> dict:
    """Dữ liệu cho trang tra cứu. form_url: link điền sẵn của form phản hồi (có chữ MA_NHAN_XET, MA_NHOM)."""
    def items(df):
        reps = df["_replies"] if "_replies" in df else [[]] * len(df)
        return [{"t": t, "id": i, "r": r} for t, i, r in zip(df["Nhan_xet"], df["Ma_nhan_xet"], reps)]

    data = {}
    for gid in groups["group_id"]:
        g = table[table["Ma_nhom"] == gid]
        keep = g[g["Giu"]]
        data[gid] = {
            "topic": _topic(g["Chu_de"]) if len(g) else "",
            "peer": items(keep[keep["Nguon"] == "Nhóm khác"]),
            "self": items(keep[keep["Nguon"] == "Thành viên nhóm"]),
            "forms": int(len(g)), "hidden": int((~g["Giu"]).sum()),
        }
        if ai and gid in ai:
            data[gid]["gv"] = ai[gid]
    return {"title": title, "groups": data, "form": form_url, "updated": datetime.now().strftime("%d/%m/%Y")}


def write_lookup_html(path: Path, title: str, table: pd.DataFrame, groups: pd.DataFrame, form_url: str = "",
                      ai: dict | None = None):
    data = lookup_data(title, table, groups, form_url, ai)
    html = LOOKUP.replace("/*TITLE*/", title).replace("/*DATA*/null", json.dumps(data, ensure_ascii=False))
    path.write_text(html, encoding="utf-8")


def write_share_excel(path: Path, table: pd.DataFrame):
    """File Excel để chia sẻ cho sinh viên: chỉ nhận xét hợp lệ, xếp theo nhóm, không có tên/mã SV."""
    from .export import write_excel

    cols = ["Ma_nhom", "Ma_nhan_xet", "Nguon", "Nhan_xet"] + (["Y_kien_nhom", "Phan_hoi_nhom"] if "Phan_hoi_nhom" in table else [])
    t = table[table["Giu"]][cols].rename(columns={"Ma_nhom": "Mã nhóm", "Ma_nhan_xet": "Mã nhận xét", "Nguon": "Nguồn",
                                                  "Nhan_xet": "Nhận xét", "Y_kien_nhom": "Nhóm thấy", "Phan_hoi_nhom": "Phản hồi của nhóm"})
    write_excel(path, {"Nhan_xet": t}, [
        "Nhận xét chấm chéo cho từng nhóm (đã bỏ ý kiến trống, sáo rỗng, trùng lặp; không ghi tên người chấm).",
        "Tìm nhóm của mình: vào sheet Nhan_xet, bấm mũi tên lọc ở ô 'Mã nhóm' và chọn mã nhóm.",
        "Muốn phản hồi một nhận xét: dùng nút Phản hồi trên trang tra cứu, hoặc mở form phản hồi và điền Mã nhận xét.",
    ])


def write_comments_table(path: Path, table: pd.DataFrame, form_url: str = "", sheet: str = "ProjectComments",
                         ai: dict | None = None):
    """Bảng tổng hợp nhận xét + phản hồi theo mẫu cô dùng (ProjectComments): mỗi nhận xét của nhóm khác một dòng,
    xếp theo nhóm; cột Phản hồi / Người phản hồi / Mã SV / Ghi chú tô cam nhạt, được điền từ Google Form phản hồi.
    Thêm cột Mã nhận xét và link Trả lời (mở form điền sẵn) để các nhóm không cần quyền sửa file."""
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Border, Font, PatternFill, Side

    t = table[table["Giu"] & (table["Nguon"] == "Nhóm khác")].copy()
    for c in ["Phan_hoi_nhom", "Nguoi_phan_hoi", "Ma_SV_phan_hoi"]:
        if c not in t:
            t[c] = ""
    t["Is_gv"] = 0
    if ai:
        from .ai_feedback import as_text

        gv = pd.DataFrame([{
            "Ma_nhom": gid, "Ma_nhan_xet": it["code"], "Nhan_xet": as_text(it), "Timestamp_": pd.NaT, "Is_gv": -1,
            "Phan_hoi_nhom": "\n".join(f"[{r['y']}] {r['p']}" for r in it["replies"]),
            "Nguoi_phan_hoi": "\n".join(r["name"] for r in it["replies"]),
            "Ma_SV_phan_hoi": "\n".join(r["sid"] for r in it["replies"]),
        } for gid, it in ai.items()])
        t = pd.concat([gv, t], ignore_index=True)
    t = t.sort_values(["Ma_nhom", "Is_gv", "Timestamp_"])
    head = ["Timestamp", "Nhóm được chấm", "Nhận xét thêm", "Phản hồi của nhóm", "Người phản hồi", "Mã SV phản hồi",
            "Ghi chú", "Mã nhận xét", "Trả lời"]
    widths = [16.7, 10.6, 50, 57, 28.4, 13.3, 28.4, 16, 10]
    reply_cols = {4, 5, 6, 7}
    wb = Workbook()
    ws = wb.active
    ws.title = sheet
    font, bold = Font(name="Roboto", size=10), Font(name="Roboto", size=10, bold=True)
    peach = PatternFill("solid", fgColor="FFFCE5CD")
    thin, hair = Side(style="thin"), Side(style="hair")
    mid = Alignment(vertical="center", wrap_text=True)
    for j, (h, w) in enumerate(zip(head, widths), 1):
        c = ws.cell(1, j, h)
        c.font, c.alignment = bold, mid
        c.border = Border(thin, thin, thin, thin)
        if j in reply_cols:
            c.fill = peach
        ws.column_dimensions[c.column_letter].width = w
    ws.row_dimensions[1].height = 40
    for i, x in enumerate(t.itertuples(index=False), 2):
        link = form_url.replace("MA_NHAN_XET", x.Ma_nhan_xet).replace("MA_NHOM", x.Ma_nhom) if form_url else ""
        vals = [x.Timestamp_ if pd.notna(x.Timestamp_) else None, x.Ma_nhom, x.Nhan_xet, x.Phan_hoi_nhom or None,
                x.Nguoi_phan_hoi or None, x.Ma_SV_phan_hoi or None, None, x.Ma_nhan_xet, "Trả lời" if link else None]
        for j, v in enumerate(vals, 1):
            c = ws.cell(i, j, v)
            c.font, c.alignment = font, mid
            c.border = Border(hair, hair, hair, hair)
            if x.Is_gv < 0 and j <= 3:
                c.fill = PatternFill("solid", fgColor="FFE8F0FE")  # dòng nhận xét theo rubric: nền xanh nhạt
        ws.cell(i, 1).number_format = "m/d/yyyy h:mm:ss"
        if link:
            c = ws.cell(i, 9)
            c.hyperlink = link
            c.font = Font(name="Roboto", size=10, color="FF1155CC", underline="single")
    ws.freeze_panes = "A2"
    ws.auto_filter.ref = f"A1:{ws.cell(1, len(head)).column_letter}{max(2, ws.max_row)}"
    wb.save(path)
    return len(t)


def webapp_call(webapp_url: str, payload: dict, timeout: int = 180) -> dict:
    """Gọi web app Apps Script (tools/bang_tong_hop.gs)."""
    import requests

    resp = requests.post(webapp_url, json=payload, timeout=timeout)
    resp.raise_for_status()
    try:
        return resp.json()
    except ValueError:
        raise RuntimeError("Web app không trả về JSON (kiểm tra quyền truy cập: Bất kỳ ai, và mã bí mật sheet_token)")


def peer_emails(raw: pd.DataFrame, cols: dict, students: pd.DataFrame) -> pd.DataFrame:
    """Email Google của người nộp phiếu chấm chéo, ghép theo mã SV em tự ghi trên phiếu.

    Chỉ lấy email gắn với đúng một mã SV có trong danh sách; bỏ email mãSV@hus.edu.vn (trang đã tự nhận).
    Trả về student_id, email, n (số phiếu)."""
    from .util import student_id

    if not cols.get("email") or not cols.get("rid"):
        return pd.DataFrame(columns=["student_id", "email", "n"])
    ids = set(students["student_id"])
    d = pd.DataFrame({"student_id": raw[cols["rid"]].map(student_id),
                      "email": raw[cols["email"]].fillna("").astype(str).str.strip().str.lower()})
    d = d[d["student_id"].isin(ids) & d["email"].str.contains("@")]
    d = d[d["email"] != d["student_id"] + "@hus.edu.vn"]
    one = d.groupby("email")["student_id"].nunique()
    d = d[d["email"].isin(one[one == 1].index)]
    return d.groupby(["student_id", "email"]).size().rename("n").reset_index()


def add_emails(students: pd.DataFrame, found: pd.DataFrame) -> pd.DataFrame:
    """Gộp email tìm được vào cột email (cách nhau bởi ';'), giữ email đã có trong danh sách lớp."""
    out = students.copy()
    if "email" not in out:
        out["email"] = ""
    taken = {e for v in out["email"].fillna("") for e in str(v).split(";") if e}
    extra = found[~found["email"].isin(taken)].groupby("student_id")["email"].agg(list)
    out["email"] = [";".join([e for e in str(v or "").split(";") if e] + extra.get(sid, []))
                    for sid, v in zip(out["student_id"], out["email"])]
    return out


def roster_rows(students: pd.DataFrame) -> list[list[str]]:
    """Danh sách lớp gửi lên file nội bộ của web app (để biết người đăng nhập là ai, thuộc nhóm nào).

    Cột email có thể chứa nhiều email, cách nhau bởi ';'."""
    em = students["email"] if "email" in students else pd.Series([""] * len(students), index=students.index)
    return [[str(a), str(b), str(c), "" if pd.isna(d) else str(d)]
            for a, b, c, d in zip(students["student_id"], students["name"], students["group_id"], em)]


def web_replies(r: dict) -> pd.DataFrame:
    """Phản hồi sinh viên gửi trên trang web app, cùng dạng với load_replies."""
    rows = r.get("replies") or []
    return pd.DataFrame({
        "Thoi_gian": pd.to_datetime([x.get("thoi_gian") for x in rows], errors="coerce", dayfirst=True),
        "Email": [str(x.get("email", "")).strip().lower() for x in rows],
        "Ma_nhan_xet": [str(x.get("ma", "")).strip() for x in rows],
        "Ma_nhom_khai": [str(x.get("nhom", "")).strip() for x in rows],
        "Y_kien": [str(x.get("y", "")) for x in rows],
        "Phan_hoi": [str(x.get("p", "")) for x in rows],
    }, columns=["Thoi_gian", "Email", "Ma_nhan_xet", "Ma_nhom_khai", "Y_kien", "Phan_hoi"])


def push_comments_sheet(webapp_url: str, xlsx_path: Path, token: str = "") -> dict:
    """Gửi bảng tổng hợp (file Excel vừa xuất) tới web app Apps Script để ghi lên Google Sheet chia sẻ cho lớp."""
    import openpyxl

    ws = openpyxl.load_workbook(xlsx_path).active
    head = [c.value for c in ws[1]]
    rows = []
    for r in ws.iter_rows(min_row=2):
        v = [c.value for c in r]
        v[0] = v[0].strftime("%d/%m/%Y %H:%M:%S") if hasattr(v[0], "strftime") else (v[0] or "")
        rows.append([("" if x is None else str(x)) for x in v[:8]] + [r[8].hyperlink.target if r[8].hyperlink else ""])
    return webapp_call(webapp_url, {"token": token, "head": head, "rows": rows})


def reply_link(ff: dict) -> str:
    """Link nút Trả lời: trang phản hồi (web app) nếu có, không thì Google Form điền sẵn."""
    page = (ff.get("reply_page") or "").strip()
    if page:
        return page + ("&" if "?" in page else "?") + "nhom=MA_NHOM&ma=MA_NHAN_XET"
    return ff.get("prefill_url", "")


def long_comments(table: pd.DataFrame, limit: int = 1000) -> int:
    t = table[table["Giu"]]
    return int((t["Nhan_xet"].astype(str).str.len() > limit).sum())


LOOKUP = r"""<!DOCTYPE html>
<html lang="vi"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>/*TITLE*/</title>
<meta name="claude:search" content="Trang tra cứu nhận xét chấm chéo theo mã nhóm. Nhập mã nhóm để xem các ý kiến từ nhóm khác và từ thành viên trong nhóm, đã lọc bỏ ý kiến trống và sáo rỗng. Giao diện một ô tìm kiếm với danh sách thẻ nhận xét.">
<style>
:root{color-scheme:light;--bg:#f6f7f9;--card:#fff;--text:#191919;--muted:#666;--line:rgba(11,11,11,.10);--accent:#257de0;--chip:#eef3fb}
@media (prefers-color-scheme:dark){:root{color-scheme:dark;--bg:#111;--card:#1b1b1b;--text:#efefef;--muted:#9c9c9c;--line:rgba(255,255,255,.10);--accent:#338ced;--chip:#222a36}}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--text);font:15px/1.6 system-ui,-apple-system,"Segoe UI",Roboto,sans-serif}
main{max-width:820px;margin:0 auto;padding:36px 18px 60px}h1{font-size:22px;margin:0 0 4px}.muted{color:var(--muted)}
.search{display:flex;gap:10px;margin:22px 0 8px}
input{flex:1;font:inherit;font-size:18px;padding:12px 14px;border-radius:12px;border:1px solid var(--line);background:var(--card);color:var(--text);outline:none}
input:focus{border-color:var(--accent);box-shadow:0 0 0 3px color-mix(in srgb,var(--accent) 25%,transparent)}
button{font:inherit;padding:0 18px;border-radius:12px;border:0;background:var(--accent);color:#fff;font-weight:600;cursor:pointer}
.hint{font-size:13px;color:var(--muted)}
.head{margin:26px 0 6px}.head h2{margin:0;font-size:20px}.stats{display:flex;gap:8px;flex-wrap:wrap;margin-top:8px}
.chip{background:var(--chip);border-radius:999px;padding:2px 11px;font-size:13px}
h3{font-size:14px;text-transform:uppercase;letter-spacing:.04em;color:var(--muted);margin:24px 0 8px}
.c{background:var(--card);border:1px solid var(--line);border-radius:12px;padding:12px 15px;margin:0 0 9px;white-space:pre-line;word-wrap:break-word}
.empty{padding:26px;text-align:center;color:var(--muted);background:var(--card);border:1px dashed var(--line);border-radius:12px}
.sugg{margin-top:10px;display:flex;gap:6px;flex-wrap:wrap}.sugg a{color:var(--accent);text-decoration:none;font-size:13px;background:var(--chip);padding:2px 10px;border-radius:999px}
footer{margin-top:40px;font-size:12.5px;color:var(--muted)}
.meta{display:flex;gap:12px;align-items:center;justify-content:space-between;margin-top:8px;white-space:normal}.code{font-size:12.5px;color:var(--muted)}
.gv .txt{white-space:pre-wrap}.gv{background:var(--card);border:1px solid var(--line);border-left:4px solid var(--accent);border-radius:12px;padding:14px 16px;margin:0 0 9px}
.gv .src{font-size:12.5px;color:var(--muted);margin-bottom:6px}.gv h4{margin:12px 0 4px;font-size:15px}.gv .lv{font-weight:600}
.gv ul{margin:4px 0 0 18px;padding:0}.gv li{margin:3px 0}.gv q{color:var(--muted);font-style:italic}.gv details{margin-top:6px}.gv summary{cursor:pointer;color:var(--accent);font-size:14px;min-height:28px}
.rep{font-size:14px;font-weight:600;color:var(--accent);text-decoration:none;padding:6px 0}.reply{margin-top:8px;padding:8px 12px;border-left:3px solid var(--accent);background:var(--chip);border-radius:0 8px 8px 0;white-space:pre-line}
</style></head><body><main>
<h1 id="t"></h1><div class="muted" id="sub"></div>
<form class="search" id="f"><input id="q" list="ids" placeholder="Nhập mã nhóm, ví dụ A5.01" autocomplete="off" autofocus><button>Xem</button></form>
<datalist id="ids"></datalist><div class="hint">Có thể gõ "A5.01", "a5.1", "5.01" hoặc "nhóm 1 lớp 5".</div>
<section id="out"></section>
<footer>Ý kiến lấy từ các phiếu chấm hợp lệ, đã bỏ ý kiến trống, chỉ khen chung chung (như "tốt", "rất hay") và trùng lặp. Không hiển thị tên người chấm. Nhóm có thể bấm "Phản hồi" dưới mỗi nhận xét để gửi ý kiến của nhóm (đăng nhập bằng email VNU); phản hồi sẽ hiện ở đây sau khi giảng viên cập nhật.</footer>
</main><script>
const D=/*DATA*/null, ids=Object.keys(D.groups);
const esc=s=>String(s).replace(/[&<>"]/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}[c]));
document.getElementById('t').textContent=D.title; document.getElementById('sub').textContent=`${ids.length} nhóm · cập nhật ${D.updated}`;
document.getElementById('ids').innerHTML=ids.map(i=>`<option value="${i}">`).join('');
const key=id=>{const n=(id.match(/\d+/g)||[]).map(Number);return n.length>=2?n[0]+'.'+n[n.length-1]:null};
const byKey={};ids.forEach(i=>byKey[key(i)]=i);
function find(q){q=q.trim();if(!q)return null;if(D.groups[q])return q;
 const u=ids.find(i=>i.toLowerCase()===q.toLowerCase());if(u)return u;
 const f=q.normalize('NFD').replace(/[̀-ͯ]/g,'').toLowerCase(), g=f.match(/nh[oa][mn]\s*(\d+)/), c=f.match(/lop\D{0,6}(\d+)/);
 if(g&&c)return byKey[+c[1]+'.'+ +g[1]]||null; return byKey[key(q)]||null}
function item(x,gid){if(typeof x==='string')return `<div class="c">${esc(x)}</div>`;
 const link=D.form?D.form.replace('MA_NHAN_XET',encodeURIComponent(x.id)).replace('MA_NHOM',encodeURIComponent(gid)):'';
 return `<div class="c">${esc(x.t)}<div class="meta"><span class="code">Mã ${esc(x.id)}</span>${link?`<a class="rep" href="${esc(link)}" target="_blank" rel="noopener">Trả lời ↗</a>`:''}</div>${(x.r||[]).map(r=>`<div class="reply"><b>Nhóm phản hồi · ${esc(r.y)}</b><br>${esc(r.p)}</div>`).join('')}</div>`}
function gvBlock(g,gid){if(!g)return '';
 const link=D.form?D.form.replace('MA_NHAN_XET',encodeURIComponent(g.code)).replace('MA_NHOM',encodeURIComponent(gid)):'';
 return `<h3>Nhận xét theo rubric</h3><div class="gv"><div class="src">${esc(g.source)}</div><div class="txt">${esc(g.text)}</div>
  <div class="meta"><span class="code">Mã ${esc(g.code)}</span>${link?`<a class="rep" href="${esc(link)}" target="_blank" rel="noopener">Trả lời ↗</a>`:''}</div>
  ${(g.replies||[]).map(r=>`<div class="reply"><b>Nhóm phản hồi · ${esc(r.y)}</b><br>${esc(r.p)}</div>`).join('')}</div>`}
function show(q){const out=document.getElementById('out'), id=find(q);
 if(!id){const near=q?ids.filter(i=>i.toLowerCase().includes(q.trim().toLowerCase())).slice(0,12):[];
  out.innerHTML=q?`<div class="head"></div><div class="empty">Không tìm thấy nhóm "${esc(q)}".${near.length?`<div class="sugg">${near.map(i=>`<a href="#${i}">${i}</a>`).join('')}</div>`:''}</div>`:'';return}
 const g=D.groups[id]; history.replaceState(null,'','#'+id); document.getElementById('q').value=id;
 const list=a=>a.length?a.map(x=>item(x,id)).join(''):'<div class="empty">Chưa có ý kiến.</div>';
 out.innerHTML=`<div class="head"><h2>Nhóm ${esc(id)}</h2>${g.topic?`<div class="muted">${esc(g.topic)}</div>`:''}
  <div class="stats"><span class="chip">${g.peer.length} ý kiến từ nhóm khác</span><span class="chip">${g.self.length} ý kiến của thành viên</span><span class="chip">${g.forms} phiếu chấm hợp lệ</span>${g.hidden?`<span class="chip">đã ẩn ${g.hidden} ý kiến trống/sáo rỗng</span>`:''}</div></div>
  ${gvBlock(g.gv,id)}<h3>Từ các nhóm khác</h3>${list(g.peer)}<h3>Từ thành viên trong nhóm</h3>${list(g.self)}`}
document.getElementById('f').onsubmit=e=>{e.preventDefault();show(document.getElementById('q').value)};
window.onhashchange=()=>show(decodeURIComponent(location.hash.slice(1)));
if(location.hash)show(decodeURIComponent(location.hash.slice(1)));
</script></body></html>"""

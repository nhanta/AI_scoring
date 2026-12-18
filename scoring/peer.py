"""Tổng hợp chấm chéo theo SOP_01 (Giai đoạn 1–4).

GĐ1  Làm sạch phiếu: định danh -> trùng lặp -> logic loại 1/2/3 -> thời lượng video.
GĐ2  Điểm nhóm: G_self (TB tự chấm), G_peer (TB chéo, >3 phiếu bỏ 1 min + 1 max), σ (STDEV.S sau cắt),
     G_base = 0.8·G_peer + 0.2·G_self,  G_final = G_base − λ·σ  (thang 100 -> chia 10).
GĐ3  Điểm cá nhân (nếu có bảng tự đánh giá): K = 0.1 + (Smax−Smin)/10,  P_i = G_final + (S_i − S̄)·K.
GĐ4  Thưởng: P_qty = min(0.5, max(0, (N−3)·0.1)),  P_qual = TB điểm chất lượng nhận xét Q (0–0.5),
     P_final = min(10, max(0, P_i + P_qty + P_qual)).
"""
from __future__ import annotations

import hashlib
import json
import re
import statistics

import numpy as np
import pandas as pd

from .util import (class_num, clean_name, find_col, fold, parse_duration, parse_group, read_table,
                   read_workbook, student_id, word_count)

REASON_SHEETS = {
    "identity": "Log_Invalid_Identity",
    "duplicate": "Log_Invalid_Duplicate",
    "logic": "Log_Invalid_Group_Logic",
    "product": "Log_Invalid_Group_Product",
}


# ---------------------------------------------------------------- đọc phiếu
def detect_columns(df: pd.DataFrame, override: dict | None = None) -> dict:
    o = override or {}
    c = {
        "ts": o.get("ts") or find_col(df, "Timestamp", "Dấu thời gian"),
        "email": o.get("email") or find_col(df, "Email", required=False),
        "rid": o.get("rid") or find_col(df, "Mã sinh viên", "MSSV", "Mã SV"),
        "rname": o.get("rname") or find_col(df, "Họ và tên", "Họ tên", required=False),
        "tclass": o.get("tclass") or find_col(df, "nhóm thuộc lớp", "Lớp được chấm", required=False),
        "target": o.get("target") or find_col(df, "Mã của nhóm", "nhóm được đánh giá", "nhóm được chấm"),
        "type": o.get("type") or find_col(df, "Đây là bài", "Loại nhóm chấm", "Loại"),
        "topic": o.get("topic") or find_col(df, "Chủ đề", required=False),
        "duration": o.get("duration") or find_col(df, "Thời lượng", required=False),
        "comment": o.get("comment") or find_col(df, "Nhận xét", required=False),
    }
    crit = o.get("criteria")
    if not crit:  # các cột 'Điểm ...: tối đa N điểm'
        crit = {}
        for col in df.columns:
            f = fold(col)
            m = re.search(r"toi da\s*(\d+)", f)
            if f.startswith("diem") and m:
                crit[col] = int(m.group(1))
    if not crit:
        crit = {find_col(df, "Tổng điểm", "Raw_Score"): 100}
    c["criteria"] = crit
    return c


def _criterion_key(col: str) -> str:
    f = fold(col)
    for key, words in (("content", "noi dung"), ("presentation", "thuyet trinh"), ("video", "san pham video"), ("report", "bao cao")):
        if words in f:
            return key
    return re.sub(r"\W+", "_", f)[:20]


def load_responses(cfg: dict, source=None, sheet=None) -> tuple[pd.DataFrame, dict]:
    pc = cfg["peer"]
    xls = read_workbook(source or pc["source"], cfg["_dir"], cfg["cache_dir"])
    df = read_table(xls, sheet or pc.get("sheet", 0), "Timestamp")
    return df, detect_columns(df, pc.get("columns"))


# ---------------------------------------------------------------- GĐ1: làm sạch
def clean(df: pd.DataFrame, cols: dict, groups: pd.DataFrame, students: pd.DataFrame,
          durations: dict | None = None, tol_s: int = 30, repair: bool = True) -> dict[str, pd.DataFrame]:
    """Trả về {'clean': ..., 'identity': ..., 'duplicate': ..., 'logic': ..., 'product': ...}."""
    d = df.copy()
    d["_row"] = np.arange(2, len(d) + 2)                      # số dòng trong sheet gốc
    d["Timestamp_"] = pd.to_datetime(d[cols["ts"]], errors="coerce")
    by_id = students.set_index("student_id")
    by_mail = {e: s for e, s in zip(students["email"], students["student_id"]) if e}
    by_name = students.groupby(students["name"].map(fold))["student_id"].agg(list)
    key_to_gid = dict(zip(groups["group_key"], groups["group_id"]))

    # --- B1: định danh người chấm, mã nhóm, loại phiếu, điểm
    rid, how = [], []
    for raw_id, mail, name in zip(d[cols["rid"]], d[cols["email"]] if cols["email"] else [""] * len(d),
                                  d[cols["rname"]] if cols["rname"] else [""] * len(d)):
        sid = student_id(raw_id)
        mail = str(mail or "").strip().lower()
        if sid in by_id.index:
            rid.append(sid); how.append("mã SV")
        elif mail in by_mail:
            rid.append(by_mail[mail]); how.append("email")
        elif student_id(mail.split("@")[0]) in by_id.index:
            rid.append(student_id(mail.split("@")[0])); how.append("email")
        elif len(by_name.get(fold(name), [])) == 1:
            rid.append(by_name[fold(name)][0]); how.append("họ tên")
        else:
            rid.append(""); how.append("")
    d["Reviewer_ID"] = rid
    d["Reviewer_Match"] = how
    d["Reviewer_Name"] = [by_id.at[s, "name"] if s else clean_name(n) for s, n in
                          zip(rid, d[cols["rname"]] if cols["rname"] else [""] * len(d))]
    d["Reviewer_Group_Key"] = [by_id.at[s, "group_key"] if s else None for s in rid]
    d["Reviewer_Group"] = [key_to_gid.get(k, "") if k else "" for k in d["Reviewer_Group_Key"]]
    hints = d[cols["tclass"]].map(class_num) if cols["tclass"] else pd.Series([None] * len(d))
    d["Target_Key"] = [parse_group(t, h) for t, h in zip(d[cols["target"]], hints)]
    d["Target_Group"] = [key_to_gid.get(k, "") if k else "" for k in d["Target_Key"]]
    types = d[cols["type"]].astype(str).str.findall(r"(?:^|,\s*)([123])\.")
    d["Review_Type"] = [int(t[0]) if len(t) == 1 else None for t in types]
    crit_keys = {}
    for col, mx in cols["criteria"].items():
        k = _criterion_key(col)
        crit_keys[k] = mx
        v = pd.to_numeric(d[col].astype(str).str.replace(",", ".").str.extract(r"([\d.]+)")[0], errors="coerce")
        d[f"S_{k}"] = v.where((v >= 0) & (v <= mx))
    score_cols = [f"S_{k}" for k in crit_keys]
    d["Raw_Score"] = d[score_cols].sum(axis=1, min_count=len(score_cols))
    d["Comment"] = d[cols["comment"]].fillna("").astype(str).str.strip() if cols["comment"] else ""
    d["Reported_Duration_s"] = d[cols["duration"]].map(parse_duration) if cols["duration"] else None

    # vòng tròn từng lớp theo số thứ tự nhóm, CHỈ gồm các nhóm có nộp bài (SOP: mã nhóm không liên tục
    # thì nhóm kế tiếp là nhóm có số thứ tự tiếp theo). Nhóm có nộp = có link video trong danh mục;
    # nếu danh mục không có link (dữ liệu cũ) thì = nhóm có phiếu tự chấm.
    if (groups["video_url"].fillna("") != "").any():
        active = set(groups.loc[groups["video_url"].fillna("") != "", "group_key"])
    else:
        active = {t for t, o, ty in zip(d["Target_Key"], d["Reviewer_Group_Key"], d["Review_Type"]) if ty == 1 and t == o}
    order = {}
    for cls, g in groups.dropna(subset=["group_key"]).groupby("cls"):
        keys = sorted((k for k in g["group_key"] if k in active), key=lambda k: k[1])
        allk = sorted(g["group_key"], key=lambda k: k[1])
        for k in allk:  # nhóm kế tiếp của mọi nhóm (kể cả nhóm không nộp) là nhóm có nộp tiếp theo
            nxt = [x for x in keys if x[1] > k[1]] or keys
            order[k] = nxt[0] if nxt else None

    # --- B1b: sửa lỗi gõ mã nhóm khi loại phiếu đã chỉ rõ nhóm đúng (loại 1 = nhóm mình, loại 2 = nhóm kế tiếp)
    #     chỉ sửa khi: mã gõ không đọc được / không tồn tại, hoặc đúng số nhóm nhưng sai lớp,
    #     hoặc thời lượng khai khớp video của nhóm đúng. Mọi dòng sửa đều ghi lại ở cột Target_Repaired.
    d["Target_Raw"] = d[cols["target"]]
    d["Target_Repaired"] = ""
    if repair:
        dur = durations or {}
        for i, r in zip(d.index, d.itertuples()):
            own = r.Reviewer_Group_Key
            if not r.Reviewer_ID or own is None or pd.isna(r.Review_Type) or r.Review_Type == 3:
                continue
            exp = own if r.Review_Type == 1 else order.get(own)
            if exp is None or r.Target_Key == exp:
                continue
            gid_exp = key_to_gid.get(exp)
            typed = r.Target_Key
            dur_ok = (pd.notna(r.Reported_Duration_s) and dur.get(gid_exp)
                      and abs(r.Reported_Duration_s - dur[gid_exp]) <= tol_s)
            if not r.Target_Group or (typed and (typed[1] == exp[1] or (r.Review_Type == 1 and _digit_typo(typed, exp)))) or dur_ok:
                d.at[i, "Target_Key"], d.at[i, "Target_Group"] = exp, gid_exp
                d.at[i, "Target_Repaired"] = f"'{str(r.Target_Raw).strip()}' -> {gid_exp} (theo loại phiếu {r.Review_Type})"

    def reason_identity(r):
        if not r.Reviewer_ID:
            return "Không xác định được sinh viên chấm (mã SV/email/họ tên không khớp danh sách)"
        if r.Target_Key is None:
            return "Mã nhóm được chấm thiếu hoặc sai định dạng"
        if not r.Target_Group:
            return "Mã nhóm được chấm không có trong danh sách nhóm"
        if pd.isna(r.Review_Type):
            return "Loại phiếu (1/2/3) không hợp lệ hoặc chọn nhiều loại"
        if pd.isna(r.Raw_Score):
            return "Điểm thiếu hoặc vượt mức tối đa"
        return ""

    out = {}
    d["Reason"] = [reason_identity(r) for r in d.itertuples()]
    out["identity"], d = d[d["Reason"] != ""], d[d["Reason"] == ""].copy()

    # --- B3–B5: logic loại phiếu
    def reason_logic(r):
        own, tgt = r.Reviewer_Group_Key, r.Target_Key
        if r.Review_Type == 1 and own != tgt:
            return f"Loại 1 (nhóm mình) nhưng chấm nhóm {r.Target_Group}, nhóm của SV là {r.Reviewer_Group or '?'}"
        if r.Review_Type == 2:
            nxt = order.get(own)
            if nxt is None or nxt != tgt:
                return f"Loại 2 (nhóm kế tiếp) phải là {key_to_gid.get(nxt, '?')}, phiếu ghi {r.Target_Group}"
        if r.Review_Type == 3 and own == tgt:
            return "Loại 3 (tự chọn) nhưng chấm chính nhóm mình"
        return ""

    d["Reason"] = [reason_logic(r) for r in d.itertuples()]
    out["logic"], d = d[d["Reason"] != ""], d[d["Reason"] == ""].copy()

    # --- B6: thời lượng khai báo phải khớp video thật (hoặc khớp số đông nếu chưa đo được)
    ref = dict(durations or {})
    for tgt, g in d.groupby("Target_Group"):
        if not ref.get(tgt):
            vals = g["Reported_Duration_s"].dropna()
            if len(vals) >= 3:
                ref[tgt] = float(vals.median())
    d["True_Duration_s"] = d["Target_Group"].map(ref)

    def reason_product(r):
        if r.True_Duration_s and pd.notna(r.Reported_Duration_s) and abs(r.Reported_Duration_s - r.True_Duration_s) > tol_s:
            return f"Thời lượng khai {int(r.Reported_Duration_s)//60}:{int(r.Reported_Duration_s)%60:02d} lệch video thật {int(r.True_Duration_s)//60}:{int(r.True_Duration_s)%60:02d}"
        return ""

    if cols["duration"]:
        d["Reason"] = [reason_product(r) for r in d.itertuples()]
        out["product"], d = d[d["Reason"] != ""], d[d["Reason"] == ""].copy()
    else:
        out["product"] = d.iloc[0:0]
    # --- B2: trùng (Reviewer_ID, Target_Group) -> giữ phiếu mới nhất trong số phiếu hợp lệ
    # (làm sau B3–B6 để phiếu mới nhất bị sai không xóa mất phiếu cũ hợp lệ — giống cách xử lý tay)
    d = d.sort_values(["Timestamp_", "_row"])
    dup = d.duplicated(["Reviewer_ID", "Target_Group"], keep="last")
    out["duplicate"] = d[dup].assign(Reason="Chấm trùng nhóm, giữ phiếu mới nhất")
    d = d[~dup].copy()

    out["clean"] = d.drop(columns=["Reason"]).sort_values(["Target_Group", "Review_Type", "Timestamp_"])
    out["_criteria"] = crit_keys
    return out


def _digit_typo(typed: tuple, exp: tuple) -> bool:
    """Cùng lớp, số nhóm gõ sai 1 chữ số hoặc thiếu/thừa 1 chữ số (3 vs 30, 39 vs 29, 12 vs 21)."""
    if typed[0] != exp[0]:
        return False
    a, b = str(typed[1]), str(exp[1])
    if len(a) == len(b):
        return sum(x != y for x, y in zip(a, b)) == 1 or (len(a) == 2 and a == b[::-1])
    short, long_ = sorted((a, b), key=len)
    return len(long_) - len(short) == 1 and (long_.startswith(short) or long_.endswith(short))


# ---------------------------------------------------------------- GĐ2: điểm nhóm
def trimmed(vals: list[float], more_than: int = 3) -> list[float]:
    v = sorted(vals)
    return v[1:-1] if len(v) > more_than else v


def peer_spread(clean_df: pd.DataFrame, groups: pd.DataFrame, cfg_peer: dict,
                sigma_warn: float = 10.0, range_warn: float = 30.0, few_votes: int = 4) -> pd.DataFrame:
    """Độ lệch giữa các phiếu chấm chéo của cùng một nhóm (thang 100).

    σ = STDEV.S sau khi bỏ 1 phiếu cao nhất + 1 thấp nhất (nếu > trim_if_more_than phiếu), đúng như σ trong G_final;
    Khoang = cao nhất − thấp nhất (chưa cắt). Canh_bao: σ lớn, chênh lớn, hoặc ít phiếu (σ kém tin cậy)."""
    more = int(cfg_peer.get("trim_if_more_than", 3))
    lam = float(cfg_peer.get("lambda", 1.0))
    rows = []
    for gid in groups["group_id"]:
        v = sorted(clean_df.loc[(clean_df["Target_Group"] == gid) & clean_df["Review_Type"].isin([2, 3]),
                                "Raw_Score"].dropna().tolist())
        tp = trimmed(v, more)
        sig = statistics.stdev(tp) if len(tp) >= 2 else None
        warn = []
        if sig is not None and sig >= sigma_warn:
            warn.append(f"σ ≥ {sigma_warn:g}")
        if v and v[-1] - v[0] >= range_warn:
            warn.append(f"chênh ≥ {range_warn:g} điểm")
        if 0 < len(v) < few_votes:
            warn.append(f"chỉ {len(v)} phiếu: σ kém tin cậy")
        if not v:
            warn.append("không có phiếu chấm chéo")
        rows.append({
            "Group_ID": gid, "So_phieu": len(v), "So_phieu_sau_cat": len(tp),
            "Thap_nhat": v[0] if v else None, "Cao_nhat": v[-1] if v else None,
            "Khoang": v[-1] - v[0] if v else None,
            "TB_tat_ca": round(statistics.mean(v), 1) if v else None,
            "TB_sau_cat": round(statistics.mean(tp), 1) if tp else None,
            "Sigma": None if sig is None else round(sig, 1),
            "He_so_bien_thien_%": None if sig is None or not statistics.mean(tp) else round(100 * sig / statistics.mean(tp), 1),
            "Bi_tru": None if sig is None else round(lam * sig, 1),
            "Cac_diem": ", ".join(f"{x:g}" for x in v),
            "Canh_bao": "; ".join(warn),
        })
    return pd.DataFrame(rows).sort_values("Sigma", ascending=False, na_position="last").reset_index(drop=True)


def group_scores(clean_df: pd.DataFrame, groups: pd.DataFrame, crit_keys: dict, cfg_peer: dict) -> pd.DataFrame:
    w_self = float(cfg_peer.get("self_weight", 0.2))
    lam = float(cfg_peer.get("lambda", 1.0))
    more = int(cfg_peer.get("trim_if_more_than", 3))
    rows = []
    for gid in groups["group_id"]:
        g = clean_df[clean_df["Target_Group"] == gid]
        self_s = g.loc[g["Review_Type"] == 1, "Raw_Score"].tolist()
        peer_g = g[g["Review_Type"].isin([2, 3])]
        peer_s = peer_g["Raw_Score"].tolist()
        tp = trimmed(peer_s, more)
        g_self = statistics.mean(self_s) if self_s else None
        g_peer = statistics.mean(tp) if tp else None
        sigma = statistics.stdev(tp) if len(tp) >= 2 else 0.0
        note = []
        if g_peer is not None and g_self is not None:
            base = (1 - w_self) * g_peer + w_self * g_self
        elif g_peer is not None:
            base, _ = g_peer, note.append("không có phiếu tự chấm")
        elif g_self is not None:
            base, _ = g_self, note.append("CHỈ có phiếu tự chấm")
        else:
            base, _ = None, note.append("không có phiếu hợp lệ")
        final = None if base is None else min(100.0, max(0.0, base - lam * sigma))
        row = {"Group_ID": gid, "Votes_Self": len(self_s), "Votes_Peer": len(peer_s),
               "G_self_100": g_self, "G_peer_100": g_peer, "Sigma_p_100": sigma if tp else None,
               "G_base_100": base, "G_final_100": final,
               "G_final": None if final is None else round(final / 10, 2), "Note": "; ".join(note)}
        for k in crit_keys:  # trung bình điểm từng tiêu chí của các phiếu chéo (để đối chiếu với AI)
            row[f"Peer_{k}"] = peer_g[f"S_{k}"].mean() if len(peer_g) else None
        rows.append(row)
    return pd.DataFrame(rows)


# ---------------------------------------------------------------- GĐ4: chất lượng nhận xét
QUAL_RUBRIC = """Chấm chất lượng nhận xét chấm chéo của sinh viên, Q từ 0 đến 0.5:
- 0.5 Xuất sắc: đủ 3 phần rõ rệt Ưu điểm, Nhược điểm, Giải pháp/Góp ý cụ thể; dùng chính xác thuật ngữ chuyên môn; trên 50 từ.
- 0.3–0.4 Tốt: ít nhất 2 phần (thường là ưu và nhược điểm), mang tính xây dựng; 30–50 từ.
- 0.1–0.2 Trung bình: ngắn, chung chung, thiếu chiều sâu và tính xây dựng; 10–30 từ.
- 0 Hời hợt: dưới 10 từ, câu sáo rỗng ('Tốt', 'Ok', 'Bài làm hay'), copy-paste, không có thông tin.
Chỉ ưu hoặc nhược điểm chung chung, không có giải pháp: 0.1 hoặc 0.2 tùy độ dài."""


def comment_quality_rule(text: str) -> float:
    """Ước lượng nhanh theo độ dài + cấu trúc khi không dùng AI (không thay được đánh giá ngữ nghĩa)."""
    n = word_count(text)
    if n < 10:
        return 0.0
    f = fold(text)
    parts = sum(any(w in f for w in ws) for ws in (
        ("uu diem", "diem manh", "tot", "an tuong", "hay"),
        ("han che", "nhuoc diem", "chua", "thieu", "can cai thien", "diem yeu"),
        ("nen ", "goi y", "gop y", "de xuat", "giai phap", "co the bo sung", "kien nghi")))
    if n > 50 and parts == 3:
        return 0.5
    if n >= 30 and parts >= 2:
        return 0.4 if n > 50 else 0.3
    return 0.2 if n >= 20 else 0.1


def comment_quality_ai(cfg: dict, comments: list[str]) -> list[tuple[float, str]]:
    from google import genai
    from google.genai import types
    from pydantic import BaseModel

    class Item(BaseModel):
        idx: int
        q: float
        reason: str

    cache_f = cfg["cache_dir"] / "comment_quality.json"
    cache = json.loads(cache_f.read_text(encoding="utf-8")) if cache_f.exists() else {}
    keys = [hashlib.sha1(c.encode()).hexdigest()[:16] for c in comments]
    todo = sorted({(k, c) for k, c in zip(keys, comments) if k not in cache and word_count(c) >= 10})
    client = genai.Client()
    for i in range(0, len(todo), 40):
        batch = todo[i:i + 40]
        body = "\n\n".join(f"[{j}] {c[:2500]}" for j, (_, c) in enumerate(batch))
        r = client.models.generate_content(
            model=cfg["ai"]["model"], contents=body,
            config=types.GenerateContentConfig(system_instruction=QUAL_RUBRIC + "\nTrả về một phần tử cho mỗi nhận xét [idx].",
                                               response_mime_type="application/json", response_schema=list[Item], temperature=0))
        for it in r.parsed or []:
            if 0 <= it.idx < len(batch):
                cache[batch[it.idx][0]] = [min(0.5, max(0.0, round(it.q, 2))), it.reason]
        cache_f.write_text(json.dumps(cache, ensure_ascii=False), encoding="utf-8")
    return [tuple(cache[k]) if k in cache else (0.0, "dưới 10 từ") for k in keys]


# ---------------------------------------------------------------- GĐ3 + GĐ4: điểm cá nhân
def student_scores(clean_df: pd.DataFrame, students: pd.DataFrame, group_df: pd.DataFrame,
                   cfg: dict, self_eval: pd.DataFrame | None = None) -> tuple[pd.DataFrame, pd.DataFrame]:
    pc = cfg["peer"]
    c = clean_df.copy()
    # chống sao chép: cùng một nhận xét (>=10 từ) do nhiều SV khác nhau nộp -> Q = 0 cho tất cả
    norm = c["Comment"].map(lambda s: re.sub(r"\W+", " ", fold(s)).strip())
    owners = c.groupby(norm)["Reviewer_ID"].transform("nunique")
    copied = (owners > 1) & (c["Comment"].map(word_count) >= 10)
    if pc.get("qual_ai"):
        res = comment_quality_ai(cfg, c["Comment"].tolist())
        c["Q"], c["Q_reason"] = [r[0] for r in res], [r[1] for r in res]
    else:
        c["Q"] = c["Comment"].map(comment_quality_rule)
        c["Q_reason"] = "ước lượng theo độ dài/cấu trúc (bật qual_ai để AI chấm ngữ nghĩa)"
    c.loc[copied, "Q"] = 0.0
    c.loc[copied, "Q_reason"] = "nhận xét trùng với sinh viên khác"

    counted = [1, 2, 3] if pc.get("count_self_review", True) else [2, 3]
    n_cross = c[c["Review_Type"].isin(counted)].groupby("Reviewer_ID").size()
    q_mean = c.groupby("Reviewer_ID")["Q"].mean()
    gmap = group_df.set_index("Group_ID")["G_final"]
    key_to_gid = {k: g for k, g in zip(students["group_key"], students["group_id"])}

    s = students.copy()
    s["Group_ID"] = s["group_id"]
    s["G_final"] = s["Group_ID"].map(gmap)
    s["S_i"] = None
    s["P_i"] = s["G_final"]
    if self_eval is not None and len(self_eval):
        se = self_eval.set_index("Student_ID")["Self_Score"]
        s["S_i"] = s["student_id"].map(se)
        for gid, idx in s.groupby("Group_ID").groups.items():
            si = pd.to_numeric(s.loc[idx, "S_i"], errors="coerce")
            valid = si[(si >= 0)]
            if valid.empty:          # cờ -1: cả nhóm không nộp tự đánh giá -> chia đều
                continue
            K = 0.1 + (valid.max() - valid.min()) / 10
            mean = valid.mean()
            for i in idx:
                if si[i] == -2 or si[i] == 0:
                    s.at[i, "P_i"] = 0.0
                elif si[i] >= 0 and pd.notna(s.at[i, "G_final"]):
                    s.at[i, "P_i"] = min(10.0, max(0.0, s.at[i, "G_final"] + (si[i] - mean) * K))
    s["Total_Reviewed"] = s["student_id"].map(n_cross).fillna(0).astype(int)
    active = s["Total_Reviewed"] >= int(pc.get("min_reviews", 3))
    s["P_qty"] = ((s["Total_Reviewed"] - 3).clip(lower=0) * 0.1).clip(upper=0.5).round(2)
    s["P_qual"] = s["student_id"].map(q_mean).fillna(0).round(3)
    s.loc[~active, ["P_qty", "P_qual"]] = 0.0
    s["Du_so_bai_cham"] = np.where(active, "Đủ", "Chưa đủ " + str(pc.get("min_reviews", 3)) + " bài")
    s["P_final"] = (pd.to_numeric(s["P_i"], errors="coerce") + s["P_qty"] + s["P_qual"]).clip(0, 10).round(2)
    out = s.rename(columns={"student_id": "Student_ID", "name": "Full_Name"})[
        ["Student_ID", "Full_Name", "Group_ID", "G_final", "S_i", "P_i", "Total_Reviewed", "Du_so_bai_cham",
         "P_qty", "P_qual", "P_final"]]
    return out, c


def run(cfg: dict, groups: pd.DataFrame, students: pd.DataFrame, durations: dict | None = None,
        source=None, sheet=None) -> dict:
    df, cols = load_responses(cfg, source, sheet)
    res = clean(df, cols, groups, students, durations, int(cfg["peer"].get("duration_tolerance_s", 30)),
                bool(cfg["peer"].get("repair_group_codes", True)))
    res["groups"] = group_scores(res["clean"], groups, res["_criteria"], cfg["peer"])
    self_eval = None
    if cfg["peer"].get("self_evaluation"):
        xls = read_workbook(cfg["peer"]["self_evaluation"], cfg["_dir"], cfg["cache_dir"])
        se = read_table(xls, xls.sheet_names[0], "Self")
        self_eval = pd.DataFrame({"Student_ID": se[find_col(se, "Student_ID", "Mã sinh viên")].map(student_id),
                                  "Self_Score": pd.to_numeric(se[find_col(se, "Self_Score", "Điểm tự đánh giá")], errors="coerce")})
    elif cfg["peer"].get("self_eval_from_report", True):
        # mặc định: lấy từ bảng tự đánh giá cuối báo cáo (AI chép khi chấm)
        from .ai_grader import self_eval_from_cache

        se, res["self_eval_detail"] = self_eval_from_cache(cfg, groups, students)
        self_eval = se if len(se) else None
    res["students"], res["clean"] = student_scores(res["clean"], students, res["groups"], cfg, self_eval)
    res["raw"], res["columns"] = df, cols
    return res

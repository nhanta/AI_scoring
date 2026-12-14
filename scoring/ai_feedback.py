"""Nhận xét theo rubric (AI hỗ trợ) cho sinh viên xem, CHỈ với các nhóm giảng viên đã duyệt.

Giảng viên duyệt trong file `duyet_nhan_xet_ai.xlsx` ở thư mục môn học (không lên git):
  Duyet       gõ x  -> nhóm được hiện nhận xét theo rubric trên trang tra cứu và bảng tổng hợp
  Hien_diem   gõ x  -> hiện cả điểm từng tiêu chí và tổng (mặc định chỉ hiện mức)
  Loi_nhan_cua_co   -> lời nhắn thêm của cô, hiện ở đầu phần nhận xét
Mỗi lần chạy, file được bổ sung nhóm mới và cập nhật cột thông tin, các cột cô đã điền được giữ nguyên.
"""
from __future__ import annotations

from pathlib import Path

import pandas as pd

APPROVAL_FILE = "duyet_nhan_xet_ai.xlsx"
KEEP = ["Duyet", "Hien_diem", "Loi_nhan_cua_co"]
SOURCE_LABEL = "Nhận xét theo rubric (AI hỗ trợ, giảng viên đã duyệt)"


def code_for(gid: str) -> str:
    return f"{gid}-GV"


def _yes(v) -> bool:
    return str(v).strip().lower() in {"x", "1", "có", "co", "yes", "y", "true", "duyệt", "duyet"}


def _overall(total10, rubric) -> str:
    from .compare import overall_label

    return overall_label(total10, rubric) if total10 is not None else ""


def sync_approval(course_dir: Path, ai_results: list[dict], rubric: dict) -> dict:
    """Ghi/cập nhật file duyệt, trả về {gid: {"scores": bool, "note": str}} cho các nhóm đã duyệt."""
    from .export import write_excel

    path = Path(course_dir) / APPROVAL_FILE
    old = pd.DataFrame(columns=["Ma_nhom"] + KEEP)
    if path.exists():
        try:
            old = pd.read_excel(path, sheet_name="Duyet", dtype=str).fillna("")
        except Exception as e:
            print(f"Không đọc được {path.name}: {e}")
    keep = {r["Ma_nhom"]: r for r in old.to_dict("records")}
    rows = []
    for r in ai_results:
        gid = r["group_id"]
        done = r.get("status") == "ok" and r.get("total_10") is not None
        k = keep.get(gid, {})
        rows.append({
            "Ma_nhom": gid,
            "AI_da_cham": "có" if done else (r.get("status") or "chưa chấm"),
            "Tong_10": r.get("total_10") if done else None,
            "Xep_loai": _overall(r.get("total_10"), rubric) if done else "",
            "Muc_tieu_chi": " / ".join(f"M{v.get('level')}" for v in (r.get("criteria") or {}).values()) if done else "",
            "Tom_tat": ((r.get("weaknesses") or [""])[0])[:200] if done else "",
            **{c: k.get(c, "") for c in KEEP},
        })
    df = pd.DataFrame(rows)
    try:
        write_excel(path, {"Duyet": df}, [
            "Cô duyệt nhận xét theo rubric (AI hỗ trợ) trước khi sinh viên xem được.",
            "Cột Duyet: gõ x để nhóm đó hiện nhận xét trên trang tra cứu và bảng tổng hợp cho lớp.",
            "Cột Hien_diem: gõ x để hiện cả điểm (mặc định chỉ hiện mức theo rubric).",
            "Cột Loi_nhan_cua_co: lời nhắn thêm của cô, hiện ở đầu phần nhận xét. Xem nhận xét đầy đủ trong dashboard hoặc sheet AI_Chi_tiet.",
            "Các cột cô điền được giữ nguyên qua các lần chạy; chỉ nhóm AI đã chấm xong mới hiện được.",
        ])
    except PermissionError:
        print(f"{path.name} đang mở trong Excel: không cập nhật được danh sách, vẫn dùng các lựa chọn đã lưu.")
    ok = {r["group_id"] for r in ai_results if r.get("status") == "ok" and r.get("total_10") is not None}
    return {gid: {"scores": _yes(k.get("Hien_diem")), "note": str(k.get("Loi_nhan_cua_co", "")).strip()}
            for gid, k in keep.items() if _yes(k.get("Duyet")) and gid in ok}


def build_items(ai_results: list[dict], approved: dict, rubric: dict, mask) -> dict:
    """Nội dung hiển thị cho các nhóm đã duyệt (đã che tên, mã SV)."""
    from .ai_grader import points

    crit_cfg = {c["key"]: c for c in rubric["criteria"]}
    out = {}
    for r in ai_results:
        gid = r["group_id"]
        if gid not in approved:
            continue
        show = approved[gid]["scores"]
        crits = []
        for key, v in (r.get("criteria") or {}).items():
            c = crit_cfg.get(key, {"name": key})
            crits.append({
                "name": c["name"], "level": v.get("level"),
                "points": v.get("points") if show else None, "max": points(c) if show else None,
                "summary": mask(v.get("summary") or ""),
                "aspects": [{"aspect": a.get("aspect", ""), "level": a.get("level"), "match": mask(a.get("rubric_match", "")),
                             "observed": mask(a.get("observed", "")), "missing": mask(a.get("why_not_higher", ""))}
                            for a in (v.get("aspects") or [])],
                "evidence": [mask(e) for e in v.get("evidence") or []] if not v.get("aspects") else [],
            })
        out[gid] = {
            "code": code_for(gid), "source": SOURCE_LABEL, "note": mask(approved[gid]["note"]),
            "total": r.get("total_10") if show else None,
            "grade": _overall(r.get("total_10"), rubric) if show else "",
            "crit": crits,
            "strengths": [mask(x) for x in r.get("strengths") or []],
            "weaknesses": [mask(x) for x in r.get("weaknesses") or []],
            "suggestions": [mask(x) for x in r.get("suggestions") or []],
            "replies": [],
        }
    return out


def as_text(item: dict) -> str:
    """Bản chữ gọn cho một ô của bảng tổng hợp."""
    num = lambda x: (f"{x:g}" if isinstance(x, (int, float)) else str(x)).replace(".", ",")
    lines = [f"[{item['source']}]"]
    if item["note"]:
        lines.append(f"Lời nhắn của cô: {item['note']}")
    if item["total"] is not None:
        lines.append(f"Tổng: {num(item['total'])}/10 – {item['grade']}")
    for c in item["crit"]:
        sc = f", {num(c['points'])}/{num(c['max'])}" if c["points"] is not None else ""
        lines.append(f"\n▸ {c['name']}: Mức {c['level']}{sc}. {c['summary']}".rstrip())
        for a in c["aspects"]:
            lines.append(f"  • {a['aspect']} – Mức {a['level']}: “{a['match']}”")
            if a["missing"]:
                lines.append(f"    Để lên mức trên: {a['missing']}")
        lines += [f"  • {e}" for e in c["evidence"]]
    for title, key in (("Điểm mạnh", "strengths"), ("Cần cải thiện", "weaknesses"), ("Góp ý", "suggestions")):
        if item[key]:
            lines.append(f"\n{title}:")
            lines += [f"  – {x}" for x in item[key]]
    return "\n".join(lines)


def attach_replies(items: dict, replies: pd.DataFrame | None) -> None:
    """Gắn phản hồi hợp lệ (mã <nhóm>-GV) vào nội dung hiển thị."""
    if replies is None or not len(replies):
        return
    ok = replies[replies["Trang_thai"] == "hợp lệ"]
    for it in items.values():
        g = ok[ok["Ma_nhan_xet"] == it["code"]]
        it["replies"] = [{"y": y, "p": p, "name": n, "sid": s}
                         for y, p, n, s in zip(g["Y_kien"], g["Phan_hoi"], g.get("Ho_ten", [""] * len(g)), g.get("Ma_SV", [""] * len(g)))]

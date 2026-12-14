"""Đối chiếu điểm AI với điểm chấm chéo của sinh viên."""
from __future__ import annotations

import json

import numpy as np
import pandas as pd
from scipy import stats

FLAG_DIFF = 15  # lệch >= 15/100 điểm -> GV nên xem lại


def level_label(lv: int, c: dict, rubric: dict) -> str:
    """'Mức 3 (1,9–2,4/3)': dải điểm của mức theo điểm tối đa của tiêu chí trong rubric."""
    from .ai_grader import band, points

    pt = points(c)
    lo, hi = band(lv, pt, rubric)
    f = lambda x: f"{x:g}".replace(".", ",")
    return f"Mức {int(lv)} ({f(lo)}–{f(hi)}/{f(pt)})"


def overall_label(total10, rubric: dict) -> str:
    """Xếp loại theo tổng điểm thang 10 (bảng xếp loại của rubric)."""
    if total10 is None or pd.isna(total10):
        return ""
    for o in sorted(rubric.get("overall", []), key=lambda o: -o["level"]):
        lo = rubric["levels"][o["level"]][0] * 10
        if total10 >= lo - 1e-9 and (o["level"] == 1 or total10 > lo - 0.05):
            return f"{o['label']} (Mức {o['level']})"
    return ""


def ai_table(results: list[dict], rubric: dict) -> pd.DataFrame:
    rows = []
    for r in results:
        row = {"Group_ID": r["group_id"], "AI_Status": r.get("status"), "AI_Error": r.get("error", "")}
        for c in rubric["criteria"]:
            v = (r.get("criteria") or {}).get(c["key"], {})
            row[f"AI_{c['key']}"] = v.get("score")
            row[f"AI_{c['key']}_level"] = v.get("level")
            # điểm theo rubric (tối đa 3/2/3/2) và mức kèm dải; AI_{key} là điểm quy về phiếu chấm chéo (/30, /20)
            sc, lv = v.get("score"), v.get("level")
            from .ai_grader import points
            row[f"AI_{c['key']}_diem"] = v.get("points", None if sc is None else round(sc / c["max"] * points(c), 1))
            row[f"AI_{c['key']}_muc"] = None if lv is None else level_label(lv, c, rubric)
            row[f"AI_{c['key']}_evidence"] = " • ".join(v.get("evidence") or [])
            row[f"AI_{c['key']}_asp"] = json.dumps(v.get("aspects") or [], ensure_ascii=False)   # cho dashboard, không ghi ra Excel
            row[f"AI_{c['key']}_ket_luan"] = v.get("summary", "")
        row.update({
            "AI_total_100": r.get("total_100"),
            "AI_scaled_100": r.get("total_scaled_100"),   # = tổng × 10, để so với phiếu chấm chéo /100
            "AI_10": None if r.get("total_scaled_100") is None else round(r["total_scaled_100"] / 10, 2),
            "AI_xep_loai": overall_label(None if r.get("total_scaled_100") is None else r["total_scaled_100"] / 10, rubric),
            "Duration": r.get("duration_s"),
            "Topic": r.get("topic", ""), "Field": r.get("field", ""),
            "Applications": "; ".join(r.get("applications") or []),
            "Strengths": "\n".join("• " + s for s in r.get("strengths") or []),
            "Weaknesses": "\n".join("• " + s for s in r.get("weaknesses") or []),
            "Suggestions": "\n".join("• " + s for s in r.get("suggestions") or []),
            "Issues": "; ".join(r.get("issues") or []), "Confidence": r.get("confidence", ""),
            "Report_Status": r.get("report_status", ""),
        })
        rows.append(row)
    return pd.DataFrame(rows)


def compare(ai: pd.DataFrame, peer_groups: pd.DataFrame, rubric: dict) -> tuple[pd.DataFrame, dict]:
    m = ai.merge(peer_groups, on="Group_ID", how="outer")
    for col in ("G_final_100", "G_peer_100", "G_self_100", "Votes_Peer"):
        if col not in m:
            m[col] = np.nan
    m["Diff_AI_vs_Final"] = m["AI_scaled_100"] - m["G_final_100"]
    m["Diff_AI_vs_Peer"] = m["AI_scaled_100"] - m["G_peer_100"]
    m["Flag"] = np.where(m["Diff_AI_vs_Peer"].abs() >= FLAG_DIFF, "Cần xem lại", "")
    both = m.dropna(subset=["AI_scaled_100", "G_peer_100"])
    summary = {"n": len(both)}
    if len(both) >= 3:
        for ref in ("G_peer_100", "G_final_100"):
            x, y = both["AI_scaled_100"], both[ref]
            summary[ref] = {
                "pearson": float(stats.pearsonr(x, y)[0]),
                "spearman": float(stats.spearmanr(x, y)[0]),
                "mae": float((x - y).abs().mean()),
                "bias": float((x - y).mean()),
            }
        summary["criteria"] = {}
        for c in rubric["criteria"]:
            a, p = f"AI_{c['key']}", f"Peer_{c['key']}"
            if a in both and p in both:
                bb = both.dropna(subset=[a, p])
                if len(bb) >= 3:
                    summary["criteria"][c["name"]] = {
                        "max": c["max"], "ai_mean": float(bb[a].mean()), "peer_mean": float(bb[p].mean()),
                        "mae": float((bb[a] - bb[p]).abs().mean()),
                        "pearson": float(stats.pearsonr(bb[a], bb[p])[0]) if bb[a].std() > 0 and bb[p].std() > 0 else None,
                    }
        summary["flagged"] = int((both["Diff_AI_vs_Peer"].abs() >= FLAG_DIFF).sum())
    return m, summary


def ai_detail(results: list[dict], rubric: dict) -> pd.DataFrame:
    """Mỗi dòng = một nhóm × tiêu chí × khía cạnh của rubric: mức, câu rubric khớp, nhóm đã làm gì, dẫn chứng, vì sao chưa đạt mức trên."""
    rows = []
    for r in results:
        for c in rubric["criteria"]:
            v = (r.get("criteria") or {}).get(c["key"]) or {}
            for a in v.get("aspects") or []:
                rows.append({"Group_ID": r["group_id"], "Tieu_chi": c["name"],
                             "Muc_tieu_chi": level_label(v["level"], c, rubric) if v.get("level") else "",
                             "Diem_tieu_chi": v.get("points"), "Khia_canh": a.get("aspect"), "Muc_khia_canh": a.get("level"),
                             "Mo_ta_rubric_khop": a.get("rubric_match"), "Nhom_da_lam": a.get("observed"),
                             "Dan_chung": " • ".join(a.get("evidence") or []), "Vi_sao_chua_dat_muc_tren": a.get("why_not_higher")})
    return pd.DataFrame(rows)

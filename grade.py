"""Chấm bài tự động theo rubric + tổng hợp chấm chéo.

    python grade.py courses/VNU1001-giuaky check          # kiểm tra danh sách, đo thời lượng video (miễn phí)
    python grade.py courses/VNU1001-giuaky ai --limit 3   # chấm thử 3 nhóm bằng Gemini
    python grade.py courses/VNU1001-giuaky ai             # chấm tất cả (bài đã chấm lấy từ cache, không tốn tiền)
    python grade.py courses/VNU1001-giuaky peer           # tổng hợp chấm chéo theo SOP
    python grade.py courses/VNU1001-giuaky report         # xuất Excel + dashboard từ kết quả đã có
    python grade.py courses/VNU1001-giuaky all            # check -> ai -> peer -> report
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import webbrowser
from pathlib import Path

import pandas as pd

sys.stdout.reconfigure(encoding="utf-8")
sys.stderr.reconfigure(encoding="utf-8")
ROOT = Path(__file__).resolve().parent


def load_env():
    for f in (ROOT / ".env", Path.cwd() / ".env"):
        if f.exists():
            for line in f.read_text(encoding="utf-8").splitlines():
                if "=" in line and not line.lstrip().startswith("#"):
                    k, v = line.split("=", 1)
                    os.environ.setdefault(k.strip(), v.strip().strip('"').strip("'"))


def cmd_check(cfg, groups, students):
    from scoring.ai_grader import collect_meta
    from scoring.registry import link_kind

    meta = collect_meta(groups, cfg["cache_dir"])
    kinds = groups["video_url"].map(link_kind).value_counts().to_dict()
    print(f"{len(groups)} nhóm, {len(students)} sinh viên. Loại link video: {kinds}")
    from scoring.media import manual_video

    bad = []
    for g in groups.to_dict("records"):
        m, k = meta.get(g["group_id"], {}), link_kind(g["video_url"])
        d = m.get("duration_s")
        mp, mi = manual_video(g["group_id"], cfg["cache_dir"] / "downloads" / "video")
        if mp:
            k, d = "manual", mi.get("duration_s")
        if k == "youtube" and not m.get("ok"):
            bad.append(f"  {g['group_id']}: YouTube không xem được – {m.get('error', '')}")
        elif k in ("drive_folder", "other", "none"):
            bad.append(f"  {g['group_id']}: link video là '{k}' – cần xử lý tay")
        elif d and not 300 <= d <= 420:
            bad.append(f"  {g['group_id']}: thời lượng {int(d) // 60}:{int(d) % 60:02d} (ngoài 5–7 phút)")
        if g["n_members"] == 0:
            bad.append(f"  {g['group_id']}: không có sinh viên nào trong DS Sinhviên")
    print("Cần lưu ý:" if bad else "Không có vấn đề.", *bad, sep="\n")
    return meta


def load_ai_results(cfg, groups):
    out = []
    for gid in groups["group_id"]:
        f = cfg["cache_dir"] / "ai" / f"{gid}.json"
        out.append(json.loads(f.read_text(encoding="utf-8")) if f.exists() else {"group_id": gid, "status": "chưa chấm"})
    return out


def email_table(cfg, roster, found):
    """output/email_sinh_vien.xlsx: email đăng nhập của từng sinh viên, để cô dán vào cột Email của DS Sinhviên."""
    src = dict(zip(found["email"], ["phiếu chấm chéo"] * len(found)))
    rows = [{"Mã SV": sid, "Họ và tên": name, "Mã nhóm": gid, "Email": e,
             "Nguồn": src.get(e, "danh sách lớp") if e else "chưa có (dùng mãSV@hus.edu.vn)"}
            for sid, name, gid, em in zip(roster["student_id"], roster["name"], roster["group_id"], roster["email"])
            for e in (str(em).split(";") if em else [""])]
    out = cfg["_dir"] / "output" / "email_sinh_vien.xlsx"
    out.parent.mkdir(parents=True, exist_ok=True)
    pd.DataFrame(rows).to_excel(out, index=False)


def run_peer(cfg, groups, students, meta, source=None, sheet=None):
    from scoring import peer

    if not (source or cfg["peer"].get("source")):
        print("Chưa có dữ liệu chấm chéo (peer.source trong config.yaml) – bỏ qua phần chấm chéo.")
        return None
    durations = {gid: m.get("duration_s") for gid, m in meta.items() if m.get("duration_s")}
    res = peer.run(cfg, groups, students, durations, source, sheet)
    stats = {"raw": len(res["raw"]), **{k: len(res[k]) for k in ("clean", "identity", "duplicate", "logic", "product")}}
    print(f"Chấm chéo: {stats['raw']} phiếu -> {stats['clean']} hợp lệ | loại: định danh/mã nhóm {stats['identity']}, "
          f"sai loại phiếu {stats['logic']}, sai thời lượng {stats['product']}, trùng {stats['duplicate']}; "
          f"tự sửa mã nhóm {int((res['clean']['Target_Repaired'] != '').sum())} phiếu")
    res["stats"] = stats
    # nhận xét cho các nhóm tra cứu (không có tên/mã SV người chấm)
    from scoring import feedback

    fb = feedback.build_table(res["clean"], res["columns"], students)
    ff = cfg.get("feedback_form") or {}
    # nhận xét theo rubric (AI hỗ trợ): chỉ nhóm cô đã duyệt trong duyet_nhan_xet_ai.xlsx
    from scoring import ai_feedback

    approved = ai_feedback.sync_approval(cfg["_dir"], load_ai_results(cfg, groups), cfg["rubric"])
    gv = ai_feedback.build_items(load_ai_results(cfg, groups), approved, cfg["rubric"], feedback.make_masker(students))
    print(f"Nhận xét theo rubric: {len(gv)} nhóm đã duyệt cho sinh viên xem (duyệt trong {cfg['_dir'] / ai_feedback.APPROVAL_FILE})")
    res["replies"] = None
    link = feedback.reply_link(ff)
    reps = []
    try:
        from scoring.util import read_workbook

        xls = read_workbook(ff.get("source") or source or cfg["peer"]["source"], cfg["_dir"])
        reps.append(feedback.load_replies(xls, ff.get("responses_sheet", "")))
    except Exception as e:
        if ff.get("source"):
            print(f"Chưa đọc được phản hồi qua Google Form: {e}")
    if ff.get("sheet_webapp"):
        # email đăng nhập: cột Email của danh sách lớp + email Google trên phiếu chấm chéo (ghép theo mã SV)
        found = feedback.peer_emails(res["raw"], res["columns"], students)
        roster = feedback.add_emails(students, found)
        n_mail = int((roster["email"] != "").sum())
        print(f"Email đăng nhập: {n_mail}/{len(roster)} sinh viên có email "
              f"({int((students['email'].fillna('') != '').sum())} từ danh sách lớp, thêm {found['student_id'].nunique()} từ phiếu chấm chéo); "
              f"các em còn lại dùng mãSV@hus.edu.vn")
        email_table(cfg, roster, found)
        # cập nhật danh sách lớp cho trang phản hồi và lấy các phản hồi các em đã gửi trên trang
        try:
            r = feedback.webapp_call(ff["sheet_webapp"], {"token": ff.get("sheet_token", ""),
                                                          "roster": feedback.roster_rows(roster)})
            reps.append(feedback.web_replies(r))
            print(f"Trang phản hồi: danh sách lớp {r.get('roster')} sinh viên, {len(reps[-1])} phản hồi đã gửi trên trang")
        except Exception as e:
            print(f"Chưa lấy được phản hồi trên trang (web app): {e}")
    rep = pd.concat([x for x in reps if len(x)], ignore_index=True) if any(len(x) for x in reps) else None
    if rep is not None:
        fb, res["replies"] = feedback.attach_replies(fb, rep, students, {it["code"]: g for g, it in gv.items()})
        ai_feedback.attach_replies(gv, res["replies"])
        st = res["replies"]["Trang_thai"].value_counts()
        print(f"Phản hồi của các nhóm: {len(rep)} lượt, hợp lệ {int(st.get('hợp lệ', 0))}; " +
              ", ".join(f"{k} {v}" for k, v in st.items() if k != "hợp lệ"))
    n_long = feedback.long_comments(fb)
    if n_long:
        print(f"Lưu ý: {n_long} nhận xét dài quá 1000 ký tự (kỳ này cô giới hạn 1000 ký tự trên form chấm chéo)")
    res["feedback"] = fb
    title = f"Nhận xét chấm chéo – {cfg['assignment']}"
    feedback.write_lookup_html(cfg["output_dir"] / "tra_cuu_nhan_xet.html", title, fb, groups, link, gv)
    feedback.write_share_excel(cfg["output_dir"] / "nhan_xet_theo_nhom.xlsx", fb)
    n = feedback.write_comments_table(cfg["output_dir"] / "bang_tong_hop_nhan_xet.xlsx", fb, link, ai=gv)
    print(f"Bảng tổng hợp nhận xét và phản hồi (mẫu ProjectComments): {n} nhận xét -> {cfg['output_dir'] / 'bang_tong_hop_nhan_xet.xlsx'}")
    if ff.get("sheet_webapp"):
        try:
            r = feedback.push_comments_sheet(ff["sheet_webapp"], cfg["output_dir"] / "bang_tong_hop_nhan_xet.xlsx",
                                          ff.get("sheet_token", ""))
            print(f"  đã cập nhật Google Sheet chia sẻ cho lớp: {r.get('url')} ({r.get('rows')} dòng)")
        except Exception as e:
            print(f"  chưa cập nhật được Google Sheet: {e}")
    print(f"Nhận xét: giữ {int(fb['Giu'].sum())} ý kiến, ẩn {int((~fb['Giu']).sum())} (trống/sáo rỗng/trùng) -> "
          f"\n  {cfg['output_dir'] / 'tra_cuu_nhan_xet.html'}\n  {cfg['output_dir'] / 'nhan_xet_theo_nhom.xlsx'}")
    return res


def cmd_report(cfg, groups, students, meta, peer_res, open_browser=True):
    from scoring import compare, dashboard, export
    from scoring.peer import REASON_SHEETS

    ai_results = load_ai_results(cfg, groups)
    ai = compare.ai_table(ai_results, cfg["rubric"])
    pg = peer_res["groups"] if peer_res else pd.DataFrame({"Group_ID": groups["group_id"]})
    merged, summary = compare.compare(ai, pg, cfg["rubric"])
    merged = merged[merged["Group_ID"].isin(groups["group_id"])]
    if merged["Duration"].isna().any():
        merged["Duration"] = merged["Duration"].fillna(merged["Group_ID"].map({k: v.get("duration_s") for k, v in meta.items()}))

    sheets = {"AI_Cham": merged.drop(columns=[c for c in merged.columns if c.endswith("_asp")])}
    det = compare.ai_detail(ai_results, cfg["rubric"])
    if len(det):
        sheets["AI_Chi_tiet"] = det
    from scoring.ai_grader import self_eval_from_cache

    se_det = peer_res.get("self_eval_detail") if peer_res else None
    if se_det is None:
        se_det = self_eval_from_cache(cfg, groups, students)[1]
    if len(se_det):
        sheets["Tu_danh_gia"] = se_det
    if peer_res:
        keep = lambda df: df.drop(columns=[c for c in df.columns if c.startswith("_") or c in ("Timestamp_", "Reviewer_Group_Key", "Target_Key")], errors="ignore")
        from scoring.peer import peer_spread

        sheets.update({"Group_Results": peer_res["groups"],
                       "Do_lech_cham_cheo": peer_spread(peer_res["clean"], groups, cfg["peer"]),
                       "Final_Output_Grades": peer_res["students"],
                       "Clean_Data": keep(peer_res["clean"])})
        sheets["Nhan_xet_theo_nhom"] = peer_res["feedback"].drop(columns=["Timestamp_", "_replies"], errors="ignore")
        if peer_res.get("replies") is not None:
            sheets["Phan_hoi_nhan_xet"] = peer_res["replies"]
        for k, name in REASON_SHEETS.items():
            sheets[name] = keep(peer_res[k])
    readme = [
        f"{cfg['course']} – {cfg['assignment']}",
        "AI_Cham: chấm theo rubric của đề: mỗi tiêu chí có điểm theo điểm tối đa (AI_*_diem: Nội dung /3, Thuyết trình /2, Sản phẩm /3, Báo cáo /2), mức kèm dải điểm (AI_*_muc, ví dụ Mức 4 = 2,5–3/3); AI_10 = cộng điểm các tiêu chí (mục V của đề), AI_xep_loai theo bảng xếp loại (Mức 4: 8,1–10). Cột AI_* là điểm quy về phiếu chấm chéo (×10) để đối chiếu, dẫn chứng có mốc thời gian, nhận xét, "
        "và đối chiếu với điểm chấm chéo. Thiếu báo cáo: tiêu chí Báo cáo Mức 1, 0 điểm. Dòng tô đỏ: lệch ≥ 15/100, nên xem lại.",
        "Group_Results: điểm nhóm theo SOP (G_self, G_peer cắt tỉa, σ, G_base = 0.8·G_peer + 0.2·G_self, G_final = G_base − λσ).",
        "Do_lech_cham_cheo: độ lệch giữa các phiếu chấm chéo của cùng một nhóm (thang 100), xếp từ lệch nhiều nhất. "
        "Sigma = STDEV.S sau khi bỏ 1 phiếu cao nhất và 1 thấp nhất (khi có trên 3 phiếu), chính là σ bị trừ vào G_final (cột Bi_tru = λ·σ); "
        "Khoang = phiếu cao nhất − thấp nhất (chưa cắt); He_so_bien_thien_% = σ / điểm TB. Canh_bao: σ ≥ 10, chênh ≥ 30 điểm, "
        "hoặc dưới 4 phiếu (σ tính từ quá ít phiếu, kém tin cậy). Cac_diem: tất cả điểm phiếu chéo của nhóm.",
        "Final_Output_Grades: điểm từng sinh viên (P_i, thưởng số lượng P_qty, thưởng chất lượng nhận xét P_qual, P_final).",
        "AI_Chi_tiet: mỗi dòng là một khía cạnh của rubric (vd. Nội dung – Phân tích ứng dụng): mức AI chọn, câu mô tả rubric khớp, nhóm đã làm gì, dẫn chứng có mốc thời gian, vì sao chưa đạt mức trên. Mức tiêu chí = trung vị mức các khía cạnh.",
        "Tu_danh_gia: bảng nhóm tự đánh giá đóng góp ở cuối báo cáo (AI chép lại). S_i = điểm nhóm đánh giá (thang 10; % đóng góp được quy về thang 10), "
        "dùng để tính P_i = G_final + (S_i − S̄)·K. Nhóm không có bảng: các thành viên nhận cùng điểm nhóm. Cột Khop_SV = 'không khớp danh sách' cần rà tay.",
        "Nhan_xet_theo_nhom: nhận xét xếp theo nhóm; cột Giu = False là ý kiến bị ẩn khỏi trang tra cứu (trống/sáo rỗng/trùng), xem cột Ly_do_an.",
        "Phan_hoi_nhan_xet: phản hồi của các nhóm qua Google Form; Trang_thai cho biết hợp lệ hay không (mã nhận xét không có, người gửi không thuộc nhóm được nhận xét...). Phản hồi hợp lệ được ghép vào sheet Nhan_xet_theo_nhom.",
        "Clean_Data: phiếu hợp lệ; cột Target_Repaired ghi các mã nhóm đã được tự sửa (nên rà lại). Log_Invalid_*: phiếu bị loại kèm lý do.",
        "Điểm AI chỉ để tham khảo và đối chiếu; giảng viên là người chốt điểm.",
    ]
    out_x = cfg["output_dir"] / "ket_qua_cham.xlsx"
    export.write_excel(out_x, sheets, readme)
    out_h = cfg["output_dir"] / "dashboard.html"
    dashboard.build(out_h, cfg, merged, summary, groups, peer_res["stats"] if peer_res else None)
    print(f"Đã xuất:\n  {out_x}\n  {out_h}")
    if summary.get("G_peer_100"):
        s = summary["G_peer_100"]
        print(f"AI vs chấm chéo ({summary['n']} nhóm): Pearson {s['pearson']:.2f}, Spearman {s['spearman']:.2f}, "
              f"lệch TB {s['mae']:.1f}/100, AI {'cao' if s['bias'] > 0 else 'thấp'} hơn {abs(s['bias']):.1f}; cần xem lại {summary['flagged']} nhóm")
    if open_browser:
        webbrowser.open(out_h.as_uri())


def main():
    load_env()
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("course", help="thư mục môn học (chứa config.yaml)")
    ap.add_argument("command", choices=["check", "ai", "peer", "report", "all"])
    ap.add_argument("--only", nargs="*", help="chỉ chấm các mã nhóm này")
    ap.add_argument("--limit", type=int, help="chỉ chấm N nhóm đầu (chạy thử)")
    ap.add_argument("--peer-source", help="file/link phiếu chấm chéo (ghi đè config)")
    ap.add_argument("--peer-sheet", help="tên sheet phiếu chấm chéo")
    ap.add_argument("--peer-students-sheet", help="lấy danh sách SV/nhóm từ sheet này trong file phiếu (vd. dữ liệu kỳ trước)")
    ap.add_argument("--out", help="thư mục xuất kết quả (tương đối với thư mục môn), mặc định output")
    ap.add_argument("--no-open", action="store_true", help="không tự mở dashboard")
    a = ap.parse_args()

    sys.path.insert(0, str(ROOT))
    from scoring.registry import load_registry
    from scoring.util import load_config

    cfg = load_config(a.course)
    if a.out:
        cfg["output_dir"] = (cfg["_dir"] / a.out).resolve()
        cfg["output_dir"].mkdir(parents=True, exist_ok=True)
    if a.peer_students_sheet:
        # dữ liệu kỳ khác: danh sách SV/nhóm lấy ngay trong file phiếu chấm, không dùng danh mục kỳ này
        from scoring.registry import groups_from_students, load_students
        from scoring.util import read_workbook

        xls = read_workbook(a.peer_source or cfg["peer"]["source"], cfg["_dir"], cfg["cache_dir"])
        students = load_students(xls, a.peer_students_sheet)
        groups = groups_from_students(students)
        groups["n_members"] = groups["group_key"].map(students.groupby("group_key").size()).fillna(0).astype(int)
        groups["members"] = ""
        peer_res = run_peer(cfg, groups, students, {}, a.peer_source, a.peer_sheet)
        if peer_res:
            cmd_report(cfg, groups, students, {}, peer_res, open_browser=not a.no_open)
        return
    groups, students = load_registry(cfg)
    from scoring.ai_grader import collect_meta

    meta = cmd_check(cfg, groups, students) if a.command in ("check", "all") else collect_meta(groups, cfg["cache_dir"])
    if a.command in ("ai", "all"):
        from scoring.ai_grader import grade_all

        only = a.only or (groups["group_id"].head(a.limit).tolist() if a.limit else None)
        grade_all(cfg, groups, meta, only)
    peer_res = None
    if a.command in ("peer", "report", "all"):
        peer_res = run_peer(cfg, groups, students, meta, a.peer_source, a.peer_sheet)
    if a.command in ("peer", "report", "all", "ai"):
        cmd_report(cfg, groups, students, meta, peer_res, open_browser=not a.no_open)


if __name__ == "__main__":
    main()

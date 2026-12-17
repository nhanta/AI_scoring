"""Chấm tự động theo rubric bằng Gemini (xem + nghe video YouTube trực tiếp, đọc báo cáo PDF/DOCX).

Nguyên tắc để chính xác và rẻ:
  * Thông tin đo được (thời lượng thật, tiêu đề, số thành viên) do code đo rồi đưa cho AI, không để AI đoán.
  * AI phải chọn MỨC 1-4 theo mô tả rubric và nêu dẫn chứng (mốc thời gian) trước khi cho điểm;
    điểm được code ép vào đúng dải điểm của mức đó; tổng điểm do code cộng.
  * Kết quả lưu cache theo nhóm: chạy lại không tốn thêm tiền, chỉ chấm bài mới/bài đã đổi link.
  * Độ phân giải thấp (~100 token/giây) là đủ để đọc slide, phụ đề và nghe giọng nói.
"""
from __future__ import annotations

import hashlib
import json
import math
import os
import statistics
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

from pydantic import BaseModel

from .media import download_drive, drive_video, manual_video, office_text, youtube_meta
from .registry import link_kind
from .util import fmt_duration

PROMPT_VERSION = "v5"  # v5: chấm từng khía cạnh × mức của rubric, có observed/evidence/why_not_higher  # v4: rubric nguyên văn, điểm theo tối đa 3/2/3/2, tổng thang 10  # v2: không trừ điểm số trang báo cáo; chép bảng tự đánh giá thành viên


# ---------------------------------------------------------------- lược đồ trả về
class AspectResult(BaseModel):
    aspect: str               # tên khía cạnh, đúng như rubric (vd. "Phân tích ứng dụng")
    observed: str             # nhóm đã làm gì ở khía cạnh này: mô tả cụ thể nội dung (ứng dụng nào, lợi ích/thách thức nêu ra, ví dụ, số liệu, nguồn...)
    evidence: list[str]       # 2-4 dẫn chứng, mỗi dẫn chứng có mốc mm:ss (video) hoặc mục/trang (báo cáo)
    level: int                # 1..4
    rubric_match: str         # câu mô tả của mức đã chọn, chép nguyên văn từ rubric
    why_not_higher: str       # vì sao chưa đạt mức trên (so với câu mô tả của mức trên); mức 4 thì ghi ""


class CriterionResult(BaseModel):
    key: str
    aspects: list[AspectResult]   # đúng các khía cạnh của tiêu chí, theo thứ tự trong rubric
    level: int                    # mức của tiêu chí (khớp phần lớn khía cạnh)
    score: float                  # theo điểm tối đa của tiêu chí (3/2/3/2), trong dải của mức, 1 chữ số thập phân
    summary: str                  # 1-2 câu kết luận cho tiêu chí


class MemberEval(BaseModel):
    student_id: str           # mã SV đúng như trong bảng (để trống nếu bảng không có)
    name: str
    self_score: float         # cột "SV tự đánh giá"; -1 nếu không có
    group_score: float        # cột điểm trung bình/điểm cuối cùng nhóm thống nhất; -1 nếu không có


class GradeResult(BaseModel):
    topic: str
    field: str
    applications: list[str]
    criteria: list[CriterionResult]
    strengths: list[str]
    weaknesses: list[str]
    suggestions: list[str]
    issues_for_teacher: list[str]   # điều bất thường cần GV xem lại (video không xem được, sai đề, đạo nhái...)
    confidence: str                 # cao / trung bình / thấp
    member_eval_unit: str           # "diem10" | "phantram" | "khong_co"
    member_evals: list[MemberEval]  # bảng tự đánh giá đóng góp ở cuối báo cáo (chỉ chép lại, không chấm)


# ---------------------------------------------------------------- prompt
def band(lvl: int, points: float, rubric: dict) -> tuple[float, float]:
    """Dải điểm của một mức trên điểm tối đa của tiêu chí (bước 0.1), ví dụ Mức 4 của tiêu chí 3 điểm: 2.5–3.0."""
    lo, hi = rubric["levels"][int(lvl)]
    return (0.0 if lo == 0 else math.ceil(round(lo * points * 10, 6)) / 10), math.floor(round(hi * points * 10, 6)) / 10


def points(c: dict) -> float:
    return float(c.get("points", c["max"] / 10))


def system_prompt(rubric: dict) -> str:
    total = sum(points(c) for c in rubric["criteria"])
    lines = [
        "Bạn là giảng viên chấm bài tập nhóm học phần VNU1001 (Nhập môn Công nghệ số và ứng dụng AI) cho sinh viên năm nhất.",
        "Chấm khách quan, nhất quán, bám sát TỪNG Ý trong mô tả mức của rubric dưới đây (chép nguyên văn từ đề bài). "
        "Không nâng điểm vì cảm tình, không hạ điểm vì phong cách cá nhân.",
        "",
        "YÊU CẦU BÀI TẬP:",
        rubric["task"].strip(),
        "",
        f"RUBRIC (tổng {total:g} điểm; điểm tối đa từng tiêu chí: "
        + ", ".join(f"{c['name']} {points(c):g}" for c in rubric["criteria"])
        + "). Mức của một tiêu chí tính theo tỉ lệ so với điểm tối đa của tiêu chí đó:",
    ]
    for k, (lo, hi) in rubric["levels"].items():
        lines.append(f"  Mức {k}: {int(round(lo * 100))}–{int(round(hi * 100))}%")
    for c in rubric["criteria"]:
        pt = points(c)
        lines.append(f"\n[{c['key']}] {c['name']} — tối đa {pt:g} điểm — chấm dựa trên: "
                     f"{'báo cáo quá trình' if c['source'] == 'report' else 'video'}")
        if c.get("focus"):
            lines.append(f"  Mô tả tiêu chí: {c['focus']}")
        lines.append("  Dải điểm: " + "; ".join(f"Mức {k} = {band(k, pt, rubric)[0]:g}–{band(k, pt, rubric)[1]:g}" for k in c["levels"]))
        if c.get("matrix"):
            for asp, lv in c["matrix"].items():
                lines.append(f"  ▸ Khía cạnh \"{asp}\":")
                for k, items in lv.items():
                    lines.append(f"      Mức {k}: " + " ".join(items))
        else:
            lines.append(f"  Khía cạnh: {c['aspects']}")
            for k, txt in c["levels"].items():
                lines.append(f"  Mức {k}: " + " ".join(txt if isinstance(txt, list) else [txt]))
    if rubric.get("overall"):
        lines.append("\nXẾP LOẠI THEO TỔNG ĐIỂM (để kiểm tra tính nhất quán của tổng):")
        lines += [f"  {o['label']} (Mức {o['level']}: {o['range']}): {o['description']}" for o in rubric["overall"]]
    lines += [
        "",
        "CÁCH CHẤM:",
        "1. Xem và nghe TOÀN BỘ video, đọc toàn bộ báo cáo. Phải HIỂU nội dung nhóm trình bày (họ nói gì, phân tích ra sao), không chỉ nhìn hình thức.",
        "2. Chấm TỪNG KHÍA CẠNH (▸) của từng tiêu chí, theo thứ tự sau:",
        "   a) observed: mô tả cụ thể nhóm đã làm gì ở khía cạnh đó. Ví dụ với 'Phân tích ứng dụng': nêu tên từng ứng dụng, lợi ích và "
        "thách thức nhóm đã nói, ví dụ/số liệu/nguồn họ đưa ra, và chỗ nào chỉ nói chung chung.",
        "   b) evidence: 2–4 dẫn chứng có mốc thời gian mm:ss (video) hoặc mục trong báo cáo; trích hoặc tóm tắt đúng lời nhóm nói.",
        "   c) Đối chiếu observed với câu mô tả của CẢ BỐN mức của khía cạnh đó, chọn level có câu mô tả đúng nhất; rubric_match chép nguyên văn câu đó.",
        "      Hiểu đúng từ ngữ rubric, ví dụ: 'có phân tích nhưng chưa sâu, ví dụ chưa rõ ràng' = có nêu lợi ích/thách thức nhưng chỉ liệt kê "
        "chung chung, không giải thích cơ chế, không gắn với trường hợp cụ thể hay số liệu; 'phân tích rõ ràng, có ví dụ minh họa cụ thể, chính xác' "
        "= mỗi lợi ích/thách thức có ví dụ hoặc dữ liệu cụ thể, đúng sự thật. Nếu nhóm nêu thông tin sai, ghi rõ trong observed.",
        "   d) why_not_higher: nêu cụ thể điều còn thiếu so với câu mô tả của mức ngay trên (mức 4 thì để trống).",
        "3. level của tiêu chí = mức khớp với phần lớn khía cạnh (trung vị các mức khía cạnh). score theo ĐIỂM TỐI ĐA CỦA TIÊU CHÍ, "
        "nằm trong dải điểm của level, một chữ số thập phân; trong dải, cho cao hơn khi các khía cạnh nghiêng về mức trên. summary: 1–2 câu kết luận.",
        "3. Thời lượng video là số đo chính xác được cung cấp, dùng nó cho khía cạnh 'Thời lượng'.",
        "   Video được gửi cho bạn ở độ phân giải thấp/đã nén để tiết kiệm chi phí: KHÔNG trừ điểm độ nét vì điều này; "
        "độ phân giải gốc (nếu có) được cung cấp bên dưới. Đánh giá chất lượng kỹ thuật qua độ rõ của chữ/slide, "
        "khung hình, ánh sáng, rung giật, âm thanh và tạp âm.",
        "4. Tiêu chí 'report' chỉ chấm theo báo cáo đính kèm. Nếu không có báo cáo thì vẫn trả đủ các khía cạnh với level 1, score 0 và ghi 'không có báo cáo' trong observed.",
        "5. Nhận xét (strengths / weaknesses / suggestions) viết tiếng Việt, cụ thể, mang tính sư phạm và khích lệ, mỗi mục 2–4 ý.",
        "   KHÔNG trừ điểm và KHÔNG nêu thành điểm yếu vì số trang/độ dài của báo cáo: báo cáo làm theo mẫu của giảng viên, bản thân mẫu đã khoảng 2 trang.",
        "   Bảng tự đánh giá đóng góp ở cuối báo cáo dùng để tính điểm cá nhân, KHÔNG dùng để chấm tiêu chí 'report'.",
        "5b. member_evals: chép lại NGUYÊN VĂN bảng nhóm tự đánh giá mức độ đóng góp ở cuối báo cáo, mỗi thành viên một dòng: "
        "student_id (mã SV, chỉ chữ số), name, self_score (cột SV tự đánh giá), group_score (cột điểm đánh giá trung bình / điểm "
        "cuối cùng của thành viên; nếu bảng chỉ có một cột điểm thì ghi vào group_score). Ô trống ghi -1. Không tự suy ra hay làm tròn. "
        "member_eval_unit = 'diem10' nếu điểm theo thang 10, 'phantram' nếu là % đóng góp, 'khong_co' (và member_evals rỗng) nếu không có bảng hoặc không có báo cáo.",
        "6. issues_for_teacher: chỉ ghi khi có vấn đề thật (không xem được video, sai chủ đề, nội dung sao chép, thiếu thành viên...). Không có thì để danh sách rỗng.",
        "Trả về đúng lược đồ JSON, mỗi tiêu chí một phần tử với key: " + ", ".join(c["key"] for c in rubric["criteria"]) + ".",
    ]
    return "\n".join(lines)


def facts_text(group: dict, meta: dict, report_status: str) -> str:
    d = meta.get("duration_s")
    lines = [f"Mã nhóm: {group['group_id']} (lớp {group.get('class_label', '')}), số thành viên theo danh sách: {group.get('n_members', '?')}."]
    if d:
        lines.append(f"Thời lượng video đo được: {fmt_duration(d)} ({d:.0f} giây). Yêu cầu 5–7 phút.")
    if meta.get("height"):
        lines.append(f"Độ phân giải gốc của video: {meta['height']}p.")
    if meta.get("title"):
        lines.append(f"Tiêu đề YouTube: {meta['title']}")
    if meta.get("has_subtitles"):
        lines.append("Video có phụ đề tải lên YouTube.")
    if group.get("note"):
        lines.append(f"Ghi chú của giảng viên: {group['note']}")
    lines.append(f"Báo cáo quá trình: {report_status}.")
    return "\n".join(lines)


# ---------------------------------------------------------------- chấm một nhóm
class Grader:
    def __init__(self, cfg: dict):
        from google import genai

        if not (os.environ.get("GEMINI_API_KEY") or os.environ.get("GOOGLE_API_KEY")):
            raise SystemExit("Chưa có GEMINI_API_KEY. Lấy key miễn phí tại https://aistudio.google.com/apikey rồi đặt vào file .env")
        self.cfg = cfg
        self.ai = cfg["ai"]
        self.rubric = cfg["rubric"]
        self.client = genai.Client()
        self.sys = system_prompt(self.rubric)
        self.cache = cfg["cache_dir"] / "ai"
        self.cache.mkdir(exist_ok=True)
        self.dl = cfg["cache_dir"] / "downloads"

    # -- nội dung gửi đi
    def _video_part(self, group: dict, meta: dict):
        from google.genai import types

        vm = types.VideoMetadata(fps=self.ai.get("fps", 1))
        kind = link_kind(group["video_url"])
        mpath, minfo = manual_video(group["group_id"], self.dl / "video")
        if mpath:
            kind, path, info = "manual", mpath, minfo
            meta["duration_s"], meta["height"] = info.get("duration_s"), info.get("height")
        if kind == "youtube" and meta.get("ok"):
            return types.Part(file_data=types.FileData(file_uri=meta["canonical_url"]), video_metadata=vm), None
        if kind in ("drive_file", "manual"):
            if kind == "drive_file":
                path, info = drive_video(group["video_url"], self.dl / "video")
            if path and path.suffix in (".mp4", ".webm", ".dat", ".bin"):
                meta["duration_s"] = info.get("duration_s")
                meta["height"] = info.get("height")
                f = self.client.files.upload(file=str(path))
                while f.state and f.state.name == "PROCESSING":
                    time.sleep(5)
                    f = self.client.files.get(name=f.name)
                if f.state and f.state.name == "FAILED":
                    raise RuntimeError("Gemini không xử lý được file video")
                return types.Part(file_data=types.FileData(file_uri=f.uri, mime_type=f.mime_type), video_metadata=vm), f.name
        return None, None

    def _report_part(self, group: dict):
        from google.genai import types

        if not self.ai.get("grade_report", True) or not group.get("report_url"):
            return None, "không có link báo cáo", ""
        path = download_drive(group["report_url"], self.dl / "report")
        if not path:
            return None, "không tải được báo cáo (link chưa chia sẻ công khai?)", ""
        digest = hashlib.sha1(path.read_bytes()).hexdigest()[:12]
        if path.suffix == ".pdf":
            return types.Part.from_bytes(data=path.read_bytes(), mime_type="application/pdf"), "đính kèm (PDF)", digest
        text = office_text(path)
        if text.strip():
            return types.Part(text="BÁO CÁO QUÁ TRÌNH CỦA NHÓM:\n" + text[:30000]), f"đính kèm ({path.suffix})", digest
        return None, f"định dạng {path.suffix} không đọc được", digest

    # -- gọi model
    def _call(self, parts) -> tuple[GradeResult, dict]:
        from google.genai import errors, types

        conf = types.GenerateContentConfig(
            system_instruction=self.sys,
            response_mime_type="application/json",
            response_schema=GradeResult,
            temperature=0,
            media_resolution=f"MEDIA_RESOLUTION_{self.ai.get('media_resolution', 'low').upper()}",
        )
        for attempt in range(5):
            try:
                r = self.client.models.generate_content(model=self.ai["model"], contents=parts, config=conf)
                res = r.parsed if isinstance(r.parsed, GradeResult) else GradeResult.model_validate_json(r.text)
                u = r.usage_metadata
                usage = {"in": u.prompt_token_count or 0,
                         "out": (u.candidates_token_count or 0) + (getattr(u, "thoughts_token_count", 0) or 0)}
                return res, usage
            except errors.APIError as e:
                if getattr(e, "code", 0) in (429, 500, 503) and attempt < 4:
                    time.sleep(15 * (attempt + 1))
                    continue
                raise

    def grade(self, group: dict, meta: dict) -> dict:
        from google.genai import types

        report_part, report_status, report_hash = self._report_part(group)
        mpath, minfo = manual_video(group["group_id"], self.dl / "video")
        vid_src = f"tay:{minfo.get('source')}:{mpath.stat().st_size}" if mpath else group["video_url"]
        key_src = json.dumps([PROMPT_VERSION, self.ai["model"], self.ai.get("fps"), self.ai.get("media_resolution"),
                              self.ai.get("runs", 1), self.sys, vid_src, report_hash], ensure_ascii=False)
        key = hashlib.sha1(key_src.encode()).hexdigest()[:16]
        cache_file = self.cache / f"{group['group_id']}.json"
        if cache_file.exists():
            cached = json.loads(cache_file.read_text(encoding="utf-8"))
            if cached.get("cache_key") == key:
                return cached

        video_part, uploaded = self._video_part(group, meta)
        if video_part is None:
            return {"group_id": group["group_id"], "status": "không chấm được",
                    "error": meta.get("error") or f"link video loại '{link_kind(group['video_url'])}' cần xử lý tay"}
        parts = [video_part]
        if report_part is not None:
            parts.append(report_part)
        parts.append(types.Part(text=facts_text(group, meta, report_status) + "\n\nHãy chấm bài theo rubric."))

        runs, usage = [], {"in": 0, "out": 0}
        try:
            for _ in range(max(1, int(self.ai.get("runs", 1)))):
                res, u = self._call(parts)
                runs.append(res)
                usage = {k: usage[k] + u[k] for k in usage}
        finally:
            if uploaded:
                try:
                    self.client.files.delete(name=uploaded)
                except Exception:
                    pass
        out = self._finalize(group, runs, report_part is not None)
        out.update(cache_key=key, usage=usage, report_status=report_status, duration_s=meta.get("duration_s"),
                   model=self.ai["model"], status="ok")
        cache_file.write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
        return out

    # -- gộp nhiều lần chấm, ép điểm vào dải mức, cộng tổng
    def _finalize(self, group: dict, runs: list[GradeResult], has_report: bool) -> dict:
        crit = {}
        for c in self.rubric["criteria"]:
            items = [x for r in runs for x in r.criteria if x.key == c["key"]]
            if c["source"] == "report" and not has_report:
                # rubric Mức 1: "Báo cáo thiếu, không đầy đủ các thông tin cần thiết" -> 0 điểm, vẫn cộng vào tổng
                crit[c["key"]] = {"level": 1, "score": 0.0, "points": 0.0, "evidence": ["không có báo cáo (hoặc không mở được link)"]}
                continue
            if not items:
                crit[c["key"]] = {"level": None, "score": None, "points": None, "evidence": []}
                continue
            # mức tiêu chí = trung vị mức các khía cạnh ("khớp phần lớn khía cạnh"), lấy trung vị qua các lần chấm
            def crit_level(x):
                al = [min(4, max(1, a.level)) for a in x.aspects]
                return statistics.median_low(al) if al else min(4, max(1, x.level))
            lvl = int(round(statistics.median(crit_level(i) for i in items)))
            # điểm theo rubric (tối đa 3/2/3/2, trong dải của mức, bước 0.1) -> điểm phiếu chấm = × max/points
            pt = points(c)
            lo_b, hi_b = band(lvl, pt, self.rubric)
            sr = min(max(round(statistics.median(i.score for i in items), 1), lo_b), hi_b)
            best = min(items, key=lambda i: abs(crit_level(i) - lvl))   # lần chấm có mức khớp mức chung để lấy lời giải thích
            crit[c["key"]] = {"level": lvl, "points": sr, "score": round(sr * c["max"] / pt, 2),
                              "aspects": [a.model_dump() for a in best.aspects], "summary": best.summary,
                              "evidence": [f"{a.aspect} – Mức {a.level}: {a.observed}" for a in best.aspects],
                              "spread": max(i.score for i in items) - min(i.score for i in items) if len(items) > 1 else 0}
        # Mục V của đề: "Cộng điểm của tất cả các tiêu chí lại để có điểm tổng kết" (thang 10), không quy đổi
        complete = all(v["points"] is not None for v in crit.values())
        total10 = round(sum(v["points"] for v in crit.values()), 1) if complete else None
        first = runs[0]
        return {
            "group_id": group["group_id"], "criteria": crit, "total_10": total10,
            "total_100": None if total10 is None else round(total10 * 10, 1),
            "total_scaled_100": None if total10 is None else round(total10 * 10, 1),  # giữ tên cũ cho phần đối chiếu
            "topic": first.topic, "field": first.field, "applications": first.applications,
            "strengths": first.strengths, "weaknesses": first.weaknesses, "suggestions": first.suggestions,
            "issues": sorted({i for r in runs for i in r.issues_for_teacher}), "confidence": first.confidence,
            "member_eval_unit": first.member_eval_unit,
            "member_evals": [m.model_dump() for m in first.member_evals] if has_report else [],
        }


# ---------------------------------------------------------------- chạy cả lớp
def collect_meta(groups, cache_dir: Path, refresh: bool = False) -> dict:
    """Thời lượng/tiêu đề mọi video YouTube (miễn phí, có cache)."""
    f = cache_dir / "video_meta.json"
    meta = {} if refresh or not f.exists() else json.loads(f.read_text(encoding="utf-8"))
    todo = [g for g in groups.to_dict("records")
            if link_kind(g["video_url"]) == "youtube"
            and (meta.get(g["group_id"], {}).get("url") != g["video_url"] or not meta[g["group_id"]].get("ok"))]
    with ThreadPoolExecutor(4) as ex:
        futs = {ex.submit(youtube_meta, g["video_url"]): g for g in todo}
        for fu in as_completed(futs):
            g = futs[fu]
            meta[g["group_id"]] = {**fu.result(), "url": g["video_url"]}
    for g in groups.to_dict("records"):
        meta.setdefault(g["group_id"], {"ok": False, "kind": link_kind(g["video_url"])})
    f.write_text(json.dumps(meta, ensure_ascii=False, indent=1), encoding="utf-8")
    return meta


def grade_all(cfg: dict, groups, meta: dict, only: list[str] | None = None, log=print) -> list[dict]:
    grader = Grader(cfg)
    rows = groups.to_dict("records")
    if only:
        rows = [g for g in rows if g["group_id"] in only]
    results = []
    price = cfg["ai"].get("price_per_m", {"input": 0.75, "output": 3.75})
    with ThreadPoolExecutor(int(cfg["ai"].get("workers", 4))) as ex:
        futs = {ex.submit(grader.grade, g, dict(meta.get(g["group_id"], {}))): g for g in rows}
        for i, fu in enumerate(as_completed(futs), 1):
            g = futs[fu]
            try:
                r = fu.result()
            except Exception as e:
                r = {"group_id": g["group_id"], "status": "lỗi", "error": str(e)[:300]}
            results.append(r)
            tot = r.get("total_100")
            log(f"[{i}/{len(rows)}] {g['group_id']}: {r.get('status')} {'' if tot is None else f'{tot:.1f}/100'} {r.get('error', '')}")
    used_in = sum(r.get("usage", {}).get("in", 0) for r in results)
    used_out = sum(r.get("usage", {}).get("out", 0) for r in results)
    log(f"Token lần chạy này (gồm cả bài lấy từ cache): vào {used_in:,} / ra {used_out:,} "
        f"≈ {used_in / 1e6 * price['input'] + used_out / 1e6 * price['output']:.2f} USD")
    return sorted(results, key=lambda r: r["group_id"])


# ---------------------------------------------------------------- bảng tự đánh giá -> S_i
def self_eval_from_cache(cfg: dict, groups, students):
    """S_i (thang 10) cho từng SV từ bảng tự đánh giá AI đã chép trong cache/ai. Trả về (bảng S_i, bảng chi tiết)."""
    import pandas as pd

    from .util import fold, student_id

    rows = []
    by_group = students.groupby("group_id")
    for gid in groups["group_id"]:
        f = cfg["cache_dir"] / "ai" / f"{gid}.json"
        r = json.loads(f.read_text(encoding="utf-8")) if f.exists() else {}
        evals, unit = r.get("member_evals") or [], r.get("member_eval_unit", "khong_co")
        mem = by_group.get_group(gid) if gid in by_group.groups else students.iloc[0:0]
        n = max(len(mem), 1)
        names = {fold(x): sid for x, sid in zip(mem["name"], mem["student_id"])}
        for e in evals:
            sid = student_id(e.get("student_id")) or ""
            match = "mã SV" if sid in set(mem["student_id"]) else ""
            if not match and fold(e.get("name", "")) in names:
                sid, match = names[fold(e["name"])], "họ tên"
            raw = e.get("group_score", -1)
            raw = raw if raw is not None and raw >= 0 else e.get("self_score", -1)
            s_i = None if raw is None or raw < 0 else (min(10.0, raw * n / 10) if unit == "phantram" else float(raw))
            rows.append({"Group_ID": gid, "Student_ID": sid, "Ten_trong_bao_cao": e.get("name", ""),
                         "Tu_danh_gia": e.get("self_score"), "Diem_nhom_danh_gia": e.get("group_score"),
                         "Don_vi": unit, "S_i": s_i, "Khop_SV": match or "không khớp danh sách"})
    det = pd.DataFrame(rows, columns=["Group_ID", "Student_ID", "Ten_trong_bao_cao", "Tu_danh_gia",
                                      "Diem_nhom_danh_gia", "Don_vi", "S_i", "Khop_SV"])
    ok = det[(det["Khop_SV"] != "không khớp danh sách") & det["S_i"].notna()]
    return pd.DataFrame({"Student_ID": ok["Student_ID"], "Self_Score": ok["S_i"]}).drop_duplicates("Student_ID"), det

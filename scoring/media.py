"""Lấy thông tin video (thời lượng thật, tiêu đề, phụ đề) và tải báo cáo/video từ Google Drive.

Thời lượng đo bằng yt-dlp / ffprobe chứ không nhờ AI đoán -> chính xác tuyệt đối và miễn phí.
"""
from __future__ import annotations

import json
import re
import subprocess
from pathlib import Path

import requests

_DRIVE_ID = re.compile(r"(?:/d/|[?&]id=|/folders/)([\w-]{20,})")


def drive_id(url: str) -> str | None:
    m = _DRIVE_ID.search(url or "")
    return m.group(1) if m else None


# ---------------------------------------------------------------- YouTube
class _Silent:
    def debug(self, msg): pass
    def info(self, msg): pass
    def warning(self, msg): pass
    def error(self, msg): pass


def youtube_meta(url: str) -> dict:
    import yt_dlp

    base = {"skip_download": True, "quiet": True, "no_warnings": True, "noplaylist": True,
            "ignore_no_formats_error": True, "logger": _Silent()}
    info, err = None, ""
    # client mặc định đôi khi báo "not available" với video công khai -> thử client khác
    for client in (None, "web_safari", "mweb"):
        opts = dict(base)
        if client:
            opts["extractor_args"] = {"youtube": {"player_client": [client]}}
        try:
            with yt_dlp.YoutubeDL(opts) as ydl:
                info = ydl.extract_info(url, download=False)
            if info and info.get("duration"):
                break
        except Exception as e:  # video riêng tư / đã xóa / link sai
            err = str(e).splitlines()[-1][:200]
    if not info:
        return {"ok": False, "error": err}
    return {
        "ok": True,
        "duration_s": info.get("duration"),
        "title": info.get("title"),
        "availability": info.get("availability"),
        "has_subtitles": bool(info.get("subtitles")),   # phụ đề tải lên (không tính phụ đề tự động / chữ in trong hình)
        "height": info.get("height"),
        "upload_date": info.get("upload_date"),
        "canonical_url": f"https://www.youtube.com/watch?v={info.get('id')}",
    }


# ---------------------------------------------------------------- Drive
def download_drive(url: str, dest_dir: Path) -> Path | None:
    """Tải file Drive công khai (video hoặc báo cáo). Google Docs gốc thì xuất PDF."""
    fid = drive_id(url)
    if not fid or "/folders/" in url:
        return None
    dest_dir.mkdir(parents=True, exist_ok=True)
    for old in dest_dir.glob(f"{fid}.*"):
        if old.stat().st_size > 0:
            return old
    # 1) file tải lên Drive (pdf, docx, mp4...) — kể cả file Office mở bằng Docs (rtpof=true)
    try:
        import gdown

        tmp = dest_dir / f"{fid}.bin"
        got = gdown.download(id=fid, output=str(tmp), quiet=True)
        if got and tmp.exists() and tmp.stat().st_size > 0 and not _is_html(tmp):
            return _rename_by_magic(tmp)
        tmp.unlink(missing_ok=True)
    except Exception:
        pass
    # 2) Google Docs gốc -> xuất PDF
    if "docs.google.com/document" in url:
        r = requests.get(f"https://docs.google.com/document/d/{fid}/export?format=pdf", timeout=60)
        if r.ok and r.content[:4] == b"%PDF":
            p = dest_dir / f"{fid}.pdf"
            p.write_bytes(r.content)
            return p
    return None


def _is_html(p: Path) -> bool:
    head = p.read_bytes()[:512].lstrip().lower()
    return head.startswith(b"<!doctype html") or head.startswith(b"<html")


def _rename_by_magic(p: Path) -> Path:
    head = p.read_bytes()[:16]
    if head.startswith(b"%PDF"):
        ext = ".pdf"
    elif head.startswith(b"PK"):
        import zipfile

        names = zipfile.ZipFile(p).namelist()
        ext = ".docx" if any(n.startswith("word/") for n in names) else ".pptx" if any(n.startswith("ppt/") for n in names) else ".zip"
    elif head[4:8] == b"ftyp":
        ext = ".mp4"
    elif head.startswith(b"\x1a\x45\xdf\xa3"):
        ext = ".webm"
    else:
        ext = ".dat"
    q = p.with_suffix(ext)
    p.replace(q)
    return q


def local_duration(path: Path) -> float | None:
    try:
        out = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "json", str(path)],
                             capture_output=True, text=True, timeout=60)
        return float(json.loads(out.stdout)["format"]["duration"])
    except Exception:
        return None


def local_height(path: Path) -> int | None:
    try:
        out = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries", "stream=height",
                              "-of", "json", str(path)], capture_output=True, text=True, timeout=60)
        return int(json.loads(out.stdout)["streams"][0]["height"])
    except Exception:
        return None


def shrink_video(path: Path, max_mb: int = 40) -> Path:
    """Nén video lớn về 480p trước khi gửi Gemini (model chỉ xem ~1 khung/giây ở độ phân giải thấp,
    nên không mất thông tin chấm, nhưng gửi nhanh hơn hàng chục lần)."""
    if path.stat().st_size <= max_mb * 1024 * 1024:
        return path
    out = path.with_name(path.stem + "_480p.mp4")
    if out.exists() and out.stat().st_size > 0:
        return out
    cmd = ["ffmpeg", "-y", "-v", "error", "-i", str(path), "-vf", "scale=-2:'min(480,ih)'", "-r", "10",
           "-c:v", "libx264", "-preset", "veryfast", "-crf", "30", "-c:a", "aac", "-b:a", "64k", "-ac", "1", str(out)]
    try:
        subprocess.run(cmd, check=True, timeout=1800)
        return out
    except Exception:
        out.unlink(missing_ok=True)
        return path


def drive_video(url: str, dest_dir: Path) -> tuple[Path | None, dict]:
    """Video trên Drive, chỉ giữ bản 480p để đỡ tốn ổ đĩa.

    Lần đầu: tải về, đo thời lượng và độ phân giải gốc (ghi <id>.json), nén 480p rồi xóa bản gốc.
    Các lần sau dùng lại bản 480p và số đo đã ghi. Trả về (đường dẫn, {duration_s, height})."""
    import json

    fid = drive_id(url)
    if not fid or "/folders/" in url:
        return None, {}
    info_p = dest_dir / f"{fid}.json"
    small = dest_dir / f"{fid}_480p.mp4"
    if info_p.exists() and small.exists() and small.stat().st_size > 0:
        return small, json.loads(info_p.read_text(encoding="utf-8"))
    path = download_drive(url, dest_dir)
    if not path or path.suffix not in (".mp4", ".webm", ".dat", ".bin"):
        return path, {}
    info = {"duration_s": local_duration(path), "height": local_height(path), "size_mb": round(path.stat().st_size / 2**20, 1)}
    info_p.write_text(json.dumps(info), encoding="utf-8")
    out = shrink_video(path)
    if out != path and out.exists() and out.stat().st_size > 0:
        path.unlink(missing_ok=True)
    return out, info


def manual_video(gid: str, video_dir: Path) -> tuple[Path | None, dict]:
    """Video cô tải tay cho nhóm (khi link là thư mục Drive hoặc không tải tự động được):
    <video_dir>/tay/<mã nhóm>_480p.mp4 kèm <mã nhóm>.json. Có thì dùng thay cho link trong danh mục."""
    import json

    d = video_dir / "tay"
    p, j = d / f"{gid}_480p.mp4", d / f"{gid}.json"
    if p.exists() and j.exists():
        return p, json.loads(j.read_text(encoding="utf-8"))
    return None, {}


def import_manual_video(src: Path, gid: str, video_dir: Path) -> tuple[Path, dict]:
    """Nhận một file video tải tay cho nhóm gid: đo thời lượng, độ phân giải gốc, nén 480p vào <video_dir>/tay.
    File gốc giữ nguyên."""
    import json

    d = video_dir / "tay"
    d.mkdir(parents=True, exist_ok=True)
    info = {"duration_s": local_duration(src), "height": local_height(src),
            "size_mb": round(src.stat().st_size / 2**20, 1), "source": src.name}
    out = d / f"{gid}_480p.mp4"
    cmd = ["ffmpeg", "-y", "-v", "error", "-i", str(src), "-vf", "scale=-2:'min(480,ih)'", "-r", "10",
           "-c:v", "libx264", "-preset", "veryfast", "-crf", "30", "-c:a", "aac", "-b:a", "64k", "-ac", "1", str(out)]
    subprocess.run(cmd, check=True, timeout=3600)
    (d / f"{gid}.json").write_text(json.dumps(info, ensure_ascii=False), encoding="utf-8")
    return out, info


def office_text(path: Path) -> str:
    """Trích chữ từ .docx/.pptx (Gemini đọc PDF trực tiếp, còn Office thì gửi dạng chữ)."""
    if path.suffix == ".docx":
        import docx

        d = docx.Document(str(path))
        parts = [p.text for p in d.paragraphs if p.text.strip()]
        for t in d.tables:
            for row in t.rows:
                parts.append(" | ".join(c.text.strip() for c in row.cells))
        return "\n".join(parts)
    if path.suffix == ".pptx":
        from pptx import Presentation

        return "\n".join(sh.text for s in Presentation(str(path)).slides for sh in s.shapes if getattr(sh, "has_text_frame", False))
    return ""

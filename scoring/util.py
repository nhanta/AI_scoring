"""Hàm dùng chung: đọc cấu hình, tải Google Sheet, chuẩn hóa mã nhóm / thời lượng / văn bản."""
from __future__ import annotations

import io
import re
import unicodedata
from pathlib import Path

import pandas as pd
import requests
import yaml


# ---------------------------------------------------------------- cấu hình
def _merge(base: dict, over: dict) -> None:
    for k, v in over.items():
        if isinstance(v, dict) and isinstance(base.get(k), dict):
            _merge(base[k], v)
        else:
            base[k] = v


def load_config(course_dir: str | Path) -> dict:
    course_dir = Path(course_dir).resolve()
    cfg = yaml.safe_load((course_dir / "config.yaml").read_text(encoding="utf-8"))
    local = course_dir / "config.local.yaml"  # link dữ liệu thật, URL web app: không đưa lên git
    if local.exists():
        _merge(cfg, yaml.safe_load(local.read_text(encoding="utf-8")) or {})
    cfg["_dir"] = course_dir
    cfg["rubric"] = yaml.safe_load((course_dir / cfg.get("rubric", "rubric.yaml")).read_text(encoding="utf-8"))
    for key in ("output_dir", "cache_dir"):
        p = course_dir / cfg.get(key, key.split("_")[0])
        p.mkdir(parents=True, exist_ok=True)
        cfg[key] = p
    return cfg


# ---------------------------------------------------------------- đọc bảng
_SHEET_ID = re.compile(r"/spreadsheets/d/([\w-]+)")


def read_workbook(source: str | Path, base_dir: Path, cache_dir: Path | None = None) -> pd.ExcelFile:
    """Mở workbook từ link Google Sheet (chế độ ai có link đều xem) hoặc file .xlsx cục bộ."""
    source = str(source)
    m = _SHEET_ID.search(source)
    if m:
        url = f"https://docs.google.com/spreadsheets/d/{m.group(1)}/export?format=xlsx"
        r = requests.get(url, timeout=60)
        r.raise_for_status()
        if "spreadsheetml" not in r.headers.get("content-type", ""):
            raise RuntimeError(f"Không tải được Google Sheet (cần chia sẻ 'Bất kỳ ai có đường liên kết'): {source}")
        if cache_dir:
            (cache_dir / f"sheet_{m.group(1)}.xlsx").write_bytes(r.content)
        return pd.ExcelFile(io.BytesIO(r.content))
    path = Path(source)
    if not path.is_absolute():
        path = base_dir / path
    return pd.ExcelFile(path)


def read_table(xls: pd.ExcelFile, sheet: str, must_have: str) -> pd.DataFrame:
    """Đọc một sheet, tự tìm dòng tiêu đề (dòng đầu tiên chứa chữ `must_have`)."""
    raw = pd.read_excel(xls, sheet_name=sheet, header=None, dtype=str)
    key = fold(must_have)
    for i in range(min(15, len(raw))):
        if any(key in fold(v) for v in raw.iloc[i].dropna()):
            df = raw.iloc[i + 1:].copy()
            df.columns = [str(c).strip() if pd.notna(c) else f"_c{j}" for j, c in enumerate(raw.iloc[i])]
            df = df.loc[:, ~df.columns.duplicated()]
            return df.dropna(how="all").reset_index(drop=True)
    raise ValueError(f"Sheet '{sheet}' không có cột chứa '{must_have}'")


def find_col(df: pd.DataFrame, *keywords: str, required: bool = True) -> str | None:
    """Tìm cột theo từ khóa (không phân biệt hoa thường, dấu)."""
    for kw in keywords:
        k = fold(kw)
        for c in df.columns:
            if k in fold(c):
                return c
    if required:
        raise KeyError(f"Không tìm thấy cột nào khớp {keywords}. Các cột: {list(df.columns)}")
    return None


# ---------------------------------------------------------------- chuẩn hóa
def fold(s) -> str:
    """Chữ thường, bỏ dấu tiếng Việt, gộp khoảng trắng — để so khớp mềm."""
    if s is None or (isinstance(s, float) and pd.isna(s)):
        return ""
    s = unicodedata.normalize("NFD", str(s)).replace("đ", "d").replace("Đ", "D")
    s = "".join(ch for ch in s if unicodedata.category(ch) != "Mn")
    return re.sub(r"\s+", " ", s).strip().lower()


def clean_name(s) -> str:
    return re.sub(r"\s+", " ", unicodedata.normalize("NFC", str(s or ""))).strip().title()


def student_id(s) -> str:
    """'26001234.0' / ' 26001234 ' -> '26001234'."""
    if s is None or (isinstance(s, float) and pd.isna(s)):
        return ""
    s = str(s).strip()
    s = re.sub(r"\.0+$", "", s)
    digits = re.sub(r"\D", "", s)
    return digits if 6 <= len(digits) <= 12 else ""


def class_num(s) -> int | None:
    """'QHT.5' / 'QHT5' / 'A07 - UET (mã ...)' -> 5 / 5 / 7. Lấy số đầu tiên."""
    m = re.search(r"\d+", str(s or ""))
    return int(m.group()) if m else None


def parse_group(raw, class_hint=None) -> tuple[int, int] | None:
    """Chuẩn hóa mã nhóm sinh viên tự gõ về (lớp, nhóm).

    'A07.N01' 'A09.n19' 'A5.01' '9.2' '7.28' 'A07 - N12' -> (lớp, nhóm)
    'N12' / '12' + class_hint=7 -> (7, 12);   'A08.' -> None (thiếu số nhóm)
    """
    if raw is None or (isinstance(raw, float) and pd.isna(raw)):
        return None
    s = str(raw).strip()
    f = fold(s)
    m_g = re.search(r"nh[oa][mn]\s*(?:so\s*)?(\d+)", f)        # 'Nhóm 6 lớp A07', 'nhón 6'
    m_c = re.search(r"lop\s*\D{0,4}(\d+)", f)
    if m_g and m_c:
        return int(m_c.group(1)), int(m_g.group(1))
    if m_g and class_hint is not None and not re.search(r"\d+\D+\d+", f.replace(m_g.group(0), "")):
        return int(class_hint), int(m_g.group(1))
    m4 = re.fullmatch(r"\s*(\d{2})(\d{2})\s*", s)           # '0906' = lớp 09 nhóm 06
    if m4 and (class_hint is None or int(m4.group(1)) == int(class_hint)):
        return int(m4.group(1)), int(m4.group(2))
    nums = [int(x) for x in re.findall(r"\d+", s)]
    if len(nums) >= 2:
        return nums[0], nums[-1]
    if len(nums) == 1 and class_hint is not None:
        # chỉ một số: chấp nhận khi có dấu hiệu là số nhóm ('N12', '12'), không phải mã lớp ('A08.')
        if re.fullmatch(r"\s*[Nn]?\s*\d+\s*", s) or re.search(r"[Nn]\s*\d+", s):
            return int(class_hint), nums[0]
    return None


def parse_duration(raw) -> int | None:
    """Thời lượng sinh viên khai -> giây. '6:20' '06:59' '8mm47ss' '10 - phút, 30 - giây' '5.07' '7'."""
    if raw is None or (isinstance(raw, float) and pd.isna(raw)):
        return None
    s = str(raw).strip()
    m = re.match(r"^\d{4}-\d{2}-\d{2} (\d{2}):(\d{2}):(\d{2})", s)  # Excel đôi khi đổi '06:59' thành giờ
    if m:
        h, mi, se = map(int, m.groups())
        return (h * 60 + mi) if se == 0 else (h * 3600 + mi * 60 + se)
    m = re.match(r"^(\d{1,2}):(\d{2}):(\d{2})$", s)
    if m:
        h, mi, se = map(int, m.groups())
        return (h * 60 + mi) if se == 0 and h < 20 else (h * 3600 + mi * 60 + se)
    nums = [int(x) for x in re.findall(r"\d+", s)]
    if not nums:
        return None
    if len(nums) == 1:
        return nums[0] * 60 if nums[0] < 30 else nums[0]
    mi, se = nums[0], nums[1]
    return mi * 60 + se if se < 60 else None


def fmt_duration(sec) -> str:
    if sec is None or (isinstance(sec, float) and pd.isna(sec)):
        return ""
    sec = int(round(sec))
    return f"{sec // 60}:{sec % 60:02d}"


def word_count(s) -> int:
    return len(re.findall(r"\w+", str(s or "")))

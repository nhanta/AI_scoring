"""Danh mục nhóm (Group_Registry) và danh sách sinh viên (Student_Master)."""
from __future__ import annotations

import pandas as pd

from .util import (class_num, clean_name, find_col, parse_group, read_table, read_workbook,
                   student_id)


def load_students(xls: pd.ExcelFile, sheet: str) -> pd.DataFrame:
    """Chuẩn hóa sheet sinh viên về: student_id, name, email, cls, group_key, group_id."""
    df = read_table(xls, sheet, "Họ và tên")
    c_id = find_col(df, "Mã SV", "Mã sinh viên", "MSSV")
    c_name = find_col(df, "Họ và tên", "Họ tên")
    c_group = find_col(df, "Lớp-Nhóm", "Mã nhóm", "Nhóm")
    c_cls = find_col(df, "Lớp", required=False)
    c_mail = find_col(df, "Email", required=False)
    out = pd.DataFrame({
        "student_id": df[c_id].map(student_id),
        "name": df[c_name].map(clean_name),
        "email": df[c_mail].fillna("").str.strip().str.lower() if c_mail else "",
        "group_id": df[c_group].fillna("").str.strip(),
    })
    hint = df[c_cls].map(class_num) if c_cls else pd.Series([None] * len(df))
    out["group_key"] = [parse_group(g, h) for g, h in zip(out["group_id"], hint)]
    out["cls"] = [k[0] if k else h for k, h in zip(out["group_key"], hint)]
    return out[out["student_id"] != ""].drop_duplicates("student_id").reset_index(drop=True)


def load_groups(xls: pd.ExcelFile, sheet: str) -> pd.DataFrame:
    """Sheet nhóm: group_id, group_key, cls, class_label, video_url, report_url, note."""
    df = read_table(xls, sheet, "Mã nhóm")
    c_gid = find_col(df, "Mã nhóm")
    c_cls = find_col(df, "Lớp", required=False)
    c_vid = find_col(df, "Link video", "Video", "Link sản phẩm")
    c_rep = find_col(df, "Link báo cáo", "Báo cáo", required=False)
    c_note = find_col(df, "Ghi chú", required=False)
    out = pd.DataFrame({
        "group_id": df[c_gid].fillna("").str.strip(),
        "class_label": df[c_cls].fillna("").str.strip() if c_cls else "",
        "video_url": df[c_vid].fillna("").str.strip(),
        "report_url": df[c_rep].fillna("").str.strip() if c_rep else "",
        "note": df[c_note].fillna("").str.strip() if c_note else "",
    })
    out = out[out["group_id"] != ""]
    out["group_key"] = [parse_group(g, class_num(c)) for g, c in zip(out["group_id"], out["class_label"])]
    out["cls"] = [k[0] if k else None for k in out["group_key"]]
    # một nhóm có thể xuất hiện 2 lần (nộp lại): giữ dòng cuối cùng
    return out.drop_duplicates("group_id", keep="last").reset_index(drop=True)


def groups_from_students(students: pd.DataFrame) -> pd.DataFrame:
    """Khi không có sheet nhóm riêng (dữ liệu kỳ trước): suy ra danh mục nhóm từ sinh viên."""
    g = students.dropna(subset=["group_key"]).drop_duplicates("group_key")
    return pd.DataFrame({"group_id": g["group_id"], "group_key": g["group_key"], "cls": g["cls"],
                         "class_label": g["cls"].astype(str), "video_url": "", "report_url": "",
                         "note": ""}).reset_index(drop=True)


def load_registry(cfg: dict) -> tuple[pd.DataFrame, pd.DataFrame]:
    reg = cfg["registry"]
    xls = read_workbook(reg["source"], cfg["_dir"], cfg["cache_dir"])
    groups = load_groups(xls, reg["groups_sheet"])
    students = load_students(xls, reg["students_sheet"])
    members = students.groupby("group_key").apply(
        lambda d: "; ".join(d["name"]), include_groups=False).rename("members")
    groups = groups.merge(members, left_on="group_key", right_index=True, how="left")
    groups["n_members"] = groups["group_key"].map(students.groupby("group_key").size()).fillna(0).astype(int)
    return groups, students


def link_kind(url: str) -> str:
    u = (url or "").lower()
    if "youtu" in u:
        return "youtube"
    if "drive.google.com/drive/folders" in u:
        return "drive_folder"
    if "drive.google.com" in u or "docs.google.com" in u:
        return "drive_file"
    return "none" if not u else "other"

"""Xuất một file Excel tổng hợp (không trộn ô, dòng 1 là tiêu đề — đúng quy ước SOP)."""
from __future__ import annotations

from pathlib import Path

import pandas as pd
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

HEAD = PatternFill("solid", fgColor="1F3A5F")
FLAG = PatternFill("solid", fgColor="FDE2E1")
WRAP_COLS = ("evidence", "Strengths", "Weaknesses", "Suggestions", "Issues", "Comment", "Reason", "Note", "Applications", "Q_reason")


def _style(ws, df: pd.DataFrame):
    ws.freeze_panes = "B2"
    for j, col in enumerate(df.columns, 1):
        cell = ws.cell(1, j)
        cell.fill, cell.font = HEAD, Font(bold=True, color="FFFFFF")
        cell.alignment = Alignment(wrap_text=True, vertical="center")
        wrap = any(w in str(col) for w in WRAP_COLS)
        width = 60 if wrap else min(28, max(9, len(str(col)) + 2, *(len(str(v)) + 1 for v in df[col].head(200).fillna(""))))
        ws.column_dimensions[get_column_letter(j)].width = width
        if wrap:
            for i in range(2, len(df) + 2):
                ws.cell(i, j).alignment = Alignment(wrap_text=True, vertical="top")
    ws.auto_filter.ref = ws.dimensions
    if "Flag" in df.columns:
        fj = list(df.columns).index("Flag") + 1
        for i in range(2, len(df) + 2):
            if ws.cell(i, fj).value:
                for j in range(1, len(df.columns) + 1):
                    ws.cell(i, j).fill = FLAG


def write_excel(path: Path, sheets: dict[str, pd.DataFrame], readme: list[str]):
    with pd.ExcelWriter(path, engine="openpyxl") as xw:
        pd.DataFrame({"Hướng dẫn": readme}).to_excel(xw, sheet_name="Huong_dan", index=False)
        xw.sheets["Huong_dan"].column_dimensions["A"].width = 120
        for name, df in sheets.items():
            if df is None:
                continue
            df = df.copy()
            for c in df.columns:  # Excel không nhận tuple/list
                if df[c].map(lambda v: isinstance(v, (tuple, list, dict))).any():
                    df[c] = df[c].astype(str)
                if pd.api.types.is_datetime64tz_dtype(df[c]) if hasattr(pd.api.types, "is_datetime64tz_dtype") else False:
                    df[c] = df[c].dt.tz_localize(None)
            df.to_excel(xw, sheet_name=name[:31], index=False)
            _style(xw.sheets[name[:31]], df)

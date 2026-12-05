from __future__ import annotations

import calendar
import io
from typing import Any

from openpyxl import Workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter

from tgbot.utils.formatting import RU_MONTHS


def build_attendance_workbook(report_data: dict[str, Any]) -> io.BytesIO:
    """Generates an Excel attendance report from backend report payload."""
    year = int(report_data["year"])
    month = int(report_data["month"])
    group_name = str(report_data.get("group_name", ""))
    grey_days = {int(d) for d in report_data.get("grey_days", [])}
    students = list(report_data.get("students", []))
    records = list(report_data.get("records", []))

    _, last_day = calendar.monthrange(year, month)

    data: dict[int, dict[int, list[int]]] = {}
    for rec in records:
        user_id = int(rec["user_id"])
        day = int(rec["day"])
        status_code = int(rec["status"])
        data.setdefault(user_id, {}).setdefault(day, []).append(status_code)

    wb = Workbook()
    ws = wb.active
    assert ws is not None
    ws.title = "Ведомость"

    bold_font = Font(bold=True)
    center_align = Alignment(horizontal="center", vertical="center", wrap_text=True)
    thin_side = Side(style="thin")
    border = Border(left=thin_side, right=thin_side, top=thin_side, bottom=thin_side)

    grey_fill = PatternFill(start_color="E7E6E6", end_color="E7E6E6", fill_type="solid")
    red_fill = PatternFill(start_color="FFCCCC", end_color="FFCCCC", fill_type="solid")
    yellow_fill = PatternFill(
        start_color="FFFFCC", end_color="FFFFCC", fill_type="solid"
    )

    ws.column_dimensions["A"].width = 3
    start_col = 2
    start_row = 3

    group_suffix = f" ({group_name})" if group_name else ""
    ws.cell(
        row=2,
        column=start_col,
        value=f"ВЕДОМОСТЬ учета учебных часов{group_suffix} за {RU_MONTHS[month]} {year} года",
    ).font = Font(size=14, bold=True)
    ws.merge_cells(
        start_row=2,
        start_column=start_col,
        end_row=2,
        end_column=start_col + last_day + 4,
    )

    ws.cell(row=start_row, column=start_col, value="№ п/п").font = bold_font
    ws.merge_cells(
        start_row=start_row,
        start_column=start_col,
        end_row=start_row + 1,
        end_column=start_col,
    )
    ws.column_dimensions[get_column_letter(start_col)].width = 4

    ws.cell(row=start_row, column=start_col + 1, value="ФИО").font = bold_font
    ws.merge_cells(
        start_row=start_row,
        start_column=start_col + 1,
        end_row=start_row + 1,
        end_column=start_col + 1,
    )
    ws.column_dimensions[get_column_letter(start_col + 1)].width = 25

    for d in range(1, last_day + 1):
        col_idx = start_col + 1 + d
        cell = ws.cell(row=start_row, column=col_idx, value=d)
        cell.font = bold_font
        ws.merge_cells(
            start_row=start_row,
            start_column=col_idx,
            end_row=start_row + 1,
            end_column=col_idx,
        )
        ws.column_dimensions[get_column_letter(col_idx)].width = 4
        if d in grey_days:
            cell.fill = grey_fill

    tot_col = start_col + last_day + 2
    ws.cell(row=start_row, column=tot_col, value="Итого").font = bold_font
    ws.merge_cells(
        start_row=start_row,
        start_column=tot_col,
        end_row=start_row + 1,
        end_column=tot_col,
    )
    ws.cell(row=start_row, column=tot_col + 1, value="Из них").font = bold_font
    ws.merge_cells(
        start_row=start_row,
        start_column=tot_col + 1,
        end_row=start_row,
        end_column=tot_col + 2,
    )
    ws.cell(row=start_row + 1, column=tot_col + 1, value="уваж.")
    ws.cell(row=start_row + 1, column=tot_col + 2, value="не уваж.")

    for r in range(start_row, start_row + 2):
        for col in range(start_col, tot_col + 3):
            ws.cell(row=r, column=col).border = border

    row_idx = start_row + 2
    day_totals = {d: 0 for d in range(1, last_day + 1)}
    grand_total_nb = 0
    grand_total_uv = 0

    sorted_students = sorted(students, key=lambda item: str(item.get("full_name", "")))
    for idx, student in enumerate(sorted_students, 1):
        sid = int(student["id"])
        ws.cell(row=row_idx, column=start_col, value=idx).border = border
        ws.cell(
            row=row_idx, column=start_col + 1, value=student["full_name"]
        ).border = border

        s_nb = 0
        s_uv = 0
        student_days = data.get(sid, {})
        for d in range(1, last_day + 1):
            cell = ws.cell(row=row_idx, column=start_col + 1 + d)
            cell.border = border
            cell.alignment = center_align
            if d in student_days:
                statuses = student_days[d]
                hours = len(statuses) * 2
                day_totals[d] += hours
                for st in statuses:
                    if st == 1:
                        s_nb += 2
                    elif st == 2:
                        s_uv += 2
                cell.value = hours
                cell.fill = red_fill if 1 in statuses else yellow_fill
            elif d in grey_days:
                cell.fill = grey_fill

        grand_total_nb += s_nb
        grand_total_uv += s_uv
        ws.cell(row=row_idx, column=tot_col, value=s_nb + s_uv).border = border
        ws.cell(row=row_idx, column=tot_col + 1, value=s_uv).border = border
        ws.cell(row=row_idx, column=tot_col + 2, value=s_nb).border = border
        row_idx += 1

    ws.cell(row=row_idx, column=start_col, value="Итого").font = bold_font
    ws.merge_cells(
        start_row=row_idx,
        start_column=start_col,
        end_row=row_idx,
        end_column=start_col + 1,
    )
    ws.cell(row=row_idx, column=start_col).border = border
    ws.cell(row=row_idx, column=start_col + 1).border = border
    for d in range(1, last_day + 1):
        cell = ws.cell(row=row_idx, column=start_col + 1 + d, value=day_totals[d])
        cell.font = bold_font
        cell.border = border

    ws.cell(
        row=row_idx, column=tot_col, value=grand_total_nb + grand_total_uv
    ).font = bold_font
    ws.cell(row=row_idx, column=tot_col).border = border
    ws.cell(row=row_idx, column=tot_col + 1, value=grand_total_uv).font = bold_font
    ws.cell(row=row_idx, column=tot_col + 1).border = border
    ws.cell(row=row_idx, column=tot_col + 2, value=grand_total_nb).font = bold_font
    ws.cell(row=row_idx, column=tot_col + 2).border = border

    output = io.BytesIO()
    wb.save(output)
    output.seek(0)
    return output

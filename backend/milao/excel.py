"""The month's report as an Excel workbook."""

import io

from openpyxl import Workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter
from sqlalchemy import select
from sqlalchemy.orm import Session

from . import reports
from .config import Settings
from .db import CaseRow, JournalRow
from .domain import local_day
from .say import Say, safe, told
from .words import KINDS, STATUS, account_name

HEAD = PatternFill("solid", fgColor="0F4A3C")
MONEY = '#,##0.00;[Red]-#,##0.00'  # fmt: skip
THIN = Border(bottom=Side(style="thin", color="C9D3CE"))


def workbook(session: Session, settings: Settings, month: str, lang: str) -> bytes:
    data = reports.figures(session, settings, month)
    first, after = reports.month_bounds(month)
    names = {code: c.name for code, c in settings.contracts.items()}

    def t(en: str, bn: str) -> str:
        return told(Say(en, bn), lang)

    book = Workbook()
    book.properties.creator = "Milao"
    sheet = book.active
    sheet.title = t("Summary", "সারাংশ")
    _table(
        sheet,
        [t("Provider", "প্রোভাইডার"), t("Payments", "পেমেন্ট"), t("Received", "এসেছে"),
         t("Refunded", "রিফান্ড"), t("Fees taken", "ফি কেটেছে"), t("Paid out", "দিয়েছে")],
        [[p["name"], p["payments"], _taka(p["received"]), _taka(p["refunded"]), _taka(p["fee"]),
          _taka(p["paid_out"])] for p in data["providers"].values()],
        money=(3, 4, 5, 6),
        total=t("Total", "মোট"),
    )  # fmt: skip
    note = sheet.max_row + 2
    checks = (
        (t("Books checked", "খাতা যাচাই"), data["books"]),
        (t("History checked", "ইতিহাস যাচাই"), data["history"]),
    )
    for i, (label, check) in enumerate(checks):
        sheet.cell(note + i, 1, label)
        sheet.cell(
            note + i, 2, t("Unchanged", "অপরিবর্তিত") if check["ok"] else t("ALTERED", "বদলানো")
        )
        sheet.cell(note + i, 3, check.get("latest_hash", ""))

    _table(
        book.create_sheet(t("Problems", "সমস্যা")),
        [t("Problem", "সমস্যা"), t("Found", "পাওয়া গেছে"), t("Amount", "টাকা"),
         t("Still open", "এখনও খোলা"), t("Open amount", "খোলা টাকা")],
        [[told(KINDS[k], lang), p["found"], _taka(p["amount"]), p["open"], _taka(p["open_amount"])]
         for k, p in data["problems"].items()],
        money=(3, 5),
        total=t("Total", "মোট"),
    )  # fmt: skip

    begins, ends = reports.start_of(first), reports.start_of(after)
    cases = session.scalars(
        select(CaseRow)
        .where(CaseRow.opened_at >= begins, CaseRow.opened_at < ends)
        .order_by(CaseRow.id)
    )
    _table(
        book.create_sheet(t("Cases", "কেস")),
        [t("Case", "কেস"), t("Problem", "সমস্যা"), t("About", "বিষয়"), t("Provider", "প্রোভাইডার"),
         t("Amount", "টাকা"), t("Status", "অবস্থা"), t("Opened", "শুরু"), t("Decided by", "কার সিদ্ধান্ত")],
        [[c.id, told(KINDS[c.kind], lang), safe(c.subject), names.get(c.provider, c.provider),
          _taka(c.amount), told(STATUS[c.status], lang), local_day(c.opened_at), safe(c.decided_by)]
         for c in cases],
        money=(5,),
    )  # fmt: skip

    entries = session.scalars(
        select(JournalRow)
        .where(JournalRow.at >= begins, JournalRow.at < ends)
        .order_by(JournalRow.seq)
    )
    _table(
        book.create_sheet(t("Books", "খাতা")),
        [t("Entry", "এন্ট্রি"), t("Date", "তারিখ"), t("What", "কী"), t("Account", "হিসাব"),
         t("Debit", "ডেবিট"), t("Credit", "ক্রেডিট"), t("By", "কে")],
        [[e.seq, local_day(e.at), safe(e.memo), told(account_name(code, names), lang),
          _taka(amount) if amount > 0 else None, _taka(-amount) if amount < 0 else None,
          safe(e.posted_by)]
         for e in entries for code, amount in e.lines.items()],
        money=(5, 6),
        total=t("Total", "মোট"),
    )  # fmt: skip
    out = io.BytesIO()
    book.save(out)
    return out.getvalue()


def _taka(paisa: int) -> float:
    # Excel has no whole-paisa type. Two decimals survive a float far beyond any shop's size.
    return paisa / 100


def _table(sheet, head: list, rows: list[list], money: tuple = (), total: str = "") -> None:
    sheet.append(head)
    for row in rows:
        sheet.append(row)
    for cell in sheet[1]:
        cell.fill, cell.font = HEAD, Font(bold=True, color="FFFFFF")
        cell.alignment = Alignment(vertical="center", wrap_text=True)
    last = len(rows) + 1
    if total and rows:
        numeric = [i for i, v in enumerate(rows[0], 1) if i > 1 and isinstance(v, int | float)]
        columns = sorted({*money, *(i for i in numeric if head[i - 1])})
        sheet.append([total])
        for i in columns:
            letter = get_column_letter(i)
            sheet.cell(last + 1, i, f"=SUM({letter}2:{letter}{last})")
        for cell in sheet[last + 1]:
            cell.font = Font(bold=True)
    for column in money:
        for cells in sheet.iter_rows(min_row=2, min_col=column, max_col=column):
            cells[0].number_format = MONEY
    for cells in sheet.iter_rows(min_row=2, max_row=last):
        for cell in cells:
            cell.border = THIN
    for i in range(1, len(head) + 1):
        widest = max(len(str(r[i - 1] or "")) for r in [head, *rows[:300]])
        sheet.column_dimensions[get_column_letter(i)].width = min(48, max(11, widest + 3))
    sheet.freeze_panes = "A2"
    if rows:
        sheet.auto_filter.ref = f"A1:{get_column_letter(len(head))}{last}"

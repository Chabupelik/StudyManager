from __future__ import annotations

import html
import re

from aiogram.types import BufferedInputFile

from tgbot.repositories.backend_api import BackendApiRepository
from tgbot.schemas.response import BotReply
from tgbot.utils.excel import build_attendance_workbook

_REPORT_ARG_RE = re.compile(r"^report_(\d{4})_(\d{1,2})(?:_(\d+))?$")


class ReportService:
    """Handles /start commands and Excel attendance report deep links."""

    def __init__(self, backend_api: BackendApiRepository) -> None:
        self.backend_api = backend_api

    async def handle_start(self, tg_user_id: int, args: str | None) -> BotReply:
        if args and args.startswith("report_"):
            return await self._generate_report_reply(tg_user_id, args)

        return BotReply(
            answer=(
                "👋 <b>Привет!</b> Я бот StudyManager.\n"
                "Нажми /help чтобы узнать доступные команды."
            )
        )

    async def _generate_report_reply(self, tg_user_id: int, args: str) -> BotReply:
        match = _REPORT_ARG_RE.match(args.strip())
        if not match:
            return BotReply(answer="⚠️ Неверный формат ссылки на отчет.")

        year = int(match.group(1))
        month = int(match.group(2))
        group_id = int(match.group(3)) if match.group(3) else None

        if not (2020 <= year <= 2100 and 1 <= month <= 12):
            return BotReply(answer="⚠️ Неверный период для отчета.")

        try:
            status_code, data = await self.backend_api.get_attendance_report(
                year=year,
                month=month,
                tg_user_id=tg_user_id,
                group_id=group_id,
            )
        except Exception as exc:
            return BotReply(answer=f"⚠️ Не удалось связаться с сервером: {exc}")

        if status_code == 403:
            return BotReply(answer="⛔️ Только администраторы могут скачивать отчеты.")
        if status_code == 404:
            return BotReply(answer="❌ Группа не найдена.")
        if status_code != 200 or not isinstance(data, dict):
            return BotReply(
                answer=f"⚠️ Не удалось создать отчет (ошибка {status_code})."
            )

        excel_stream = build_attendance_workbook(data)
        group_name = str(data.get("group_name") or "")
        filename = f"Ведомость_{year}_{month:02d}.xlsx"
        group_label = f" ({html.escape(group_name)})" if group_name else ""
        return BotReply(
            chat_action="upload_document",
            document=BufferedInputFile(excel_stream.getvalue(), filename=filename),
            caption=f"✅ Ваш отчет за {month:02d}-{year}{group_label} готов!",
        )

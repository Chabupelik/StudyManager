from __future__ import annotations

from aiogram import F, Router, types
from aiogram.types import CallbackQuery

from tgbot.schemas.response import BotReply
from tgbot.services.duty_undo_service import DutyUndoService

router = Router(name="callbacks")


@router.callback_query(F.data.startswith("web_undo:"))
async def web_undo_callback(
    call: CallbackQuery, duty_undo_service: DutyUndoService
) -> BotReply:
    return await duty_undo_service.undo(
        call.data or "",
        call.from_user.id,
        call.message.chat.id if call.message else None,
        call.message.html_text if isinstance(call.message, types.Message) else None,
    )

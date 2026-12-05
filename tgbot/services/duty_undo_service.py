from __future__ import annotations

import logging

from tgbot.repositories.backend_api import BackendApiRepository
from tgbot.repositories.vk_api import VkApiRepository
from tgbot.schemas.response import BotReply
from tgbot.services.context_service import BotContextService

logger = logging.getLogger(__name__)


class DutyUndoService:
    """Handles inline undo callbacks for web duty assignments via the backend internal API."""

    def __init__(
        self,
        backend_api: BackendApiRepository,
        vk_api: VkApiRepository,
        context_service: BotContextService,
    ) -> None:
        self.backend_api = backend_api
        self.vk_api = vk_api
        self.context_service = context_service

    async def undo(
        self,
        callback_data: str,
        tg_user_id: int,
        tg_chat_id: int | None,
        original_html: str | None,
    ) -> BotReply:
        if ":" not in callback_data:
            return BotReply(
                alert="⏳ Невозможно отменить",
                show_alert=True,
                clear_reply_markup=True,
            )
        undo_id = callback_data.split(":", 1)[1]

        try:
            status_code, data = await self.backend_api.undo_duties(undo_id, tg_user_id)
        except Exception as exc:
            logger.error("Failed to call backend undo_duties: %s", exc)
            return BotReply(alert="❌ Ошибка сервера", show_alert=True)

        if status_code == 403:
            return BotReply(alert="⛔️ Нет прав", show_alert=True)
        if status_code in (400, 404):
            return BotReply(
                alert="⏳ Невозможно отменить",
                show_alert=True,
                clear_reply_markup=True,
            )
        if status_code != 200 or not isinstance(data, dict):
            return BotReply(alert="❌ Ошибка сервера", show_alert=True)

        vk_peer_id = data.get("vk_peer_id")
        if not vk_peer_id and tg_chat_id is not None:
            vk_peer_id = self.context_service.get_vk_peer_id(tg_chat_id)

        if vk_peer_id and self.vk_api.is_configured:
            try:
                await self.vk_api.send_message(
                    "🔄 Назначение дежурных с сайта отменено.",
                    peer_id=int(vk_peer_id),
                )
            except Exception as exc:
                logger.warning("Failed to send duty undo notice to VK: %s", exc)

        base_html = original_html or ""
        updated_text = f"{base_html}\n\n❌ <b>ОТМЕНЕНО</b>".strip()
        return BotReply(
            edit=updated_text,
            clear_reply_markup=True,
            alert="Изменения отменены",
        )

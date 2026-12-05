from __future__ import annotations

from aiogram import Router, types

from tgbot.filters.bridge import IsBridgedEditFilter, IsBridgedMessageFilter
from tgbot.services.bridge_service import BridgeService

router = Router(name="chat_bridge")


@router.message(IsBridgedMessageFilter())
async def tg_to_vk_handler(
    message: types.Message, bridge_service: BridgeService
) -> None:
    await bridge_service.handle_tg_message(message)


@router.edited_message(IsBridgedEditFilter())
async def tg_edit_to_vk_handler(
    message: types.Message, bridge_service: BridgeService
) -> None:
    await bridge_service.handle_tg_edit(message)

from __future__ import annotations

from collections.abc import Awaitable, Callable
from typing import Any

from aiogram import BaseMiddleware, types
from aiogram.dispatcher.event.bases import UNHANDLED
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery

from tgbot.schemas.response import BotReply
from tgbot.utils.telegram import schedule_delete


class ResponseMiddleware(BaseMiddleware):
    """Executes declarative BotReply actions returned from 1-line aiogram router handlers."""

    async def __call__(
        self,
        handler: Callable[[types.TelegramObject, dict[str, Any]], Awaitable[Any]],
        event: types.TelegramObject,
        data: dict[str, Any],
    ) -> Any:
        result = await handler(event, data)
        if result is UNHANDLED or not isinstance(result, BotReply):
            return result

        state: FSMContext | None = data.get("state")
        await self._apply_state(state, result)

        if isinstance(event, types.Message):
            await self._handle_message_reply(event, result)
        elif isinstance(event, CallbackQuery):
            await self._handle_callback_reply(event, result)

        return None

    @staticmethod
    async def _apply_state(state: FSMContext | None, reply: BotReply) -> None:
        if state is None:
            return
        if reply.clear_state:
            await state.clear()
            return
        if reply.state_data:
            await state.update_data(**reply.state_data)
        if reply.next_state is not None:
            await state.set_state(reply.next_state)
        elif reply.exit_state:
            await state.set_state(None)

    @staticmethod
    async def _handle_message_reply(message: types.Message, reply: BotReply) -> None:
        if reply.chat_action and message.bot is not None:
            try:
                await message.bot.send_chat_action(
                    chat_id=message.chat.id, action=reply.chat_action
                )
            except Exception:
                pass

        kwargs: dict[str, Any] = {}
        if reply.reply_markup is not None:
            kwargs["reply_markup"] = reply.reply_markup
        if reply.parse_mode is not None:
            kwargs["parse_mode"] = reply.parse_mode
        if reply.disable_notification:
            kwargs["disable_notification"] = True

        sent: types.Message | None = None
        if reply.document is not None:
            sent = await message.answer_document(
                document=reply.document,
                caption=reply.caption,
                **kwargs,
            )
        elif reply.answer is not None:
            sent = await message.answer(reply.answer, **kwargs)

        if reply.auto_delete_trigger or (reply.auto_delete_sent and sent is not None):
            schedule_delete(
                message if reply.auto_delete_trigger else None,
                sent if reply.auto_delete_sent else None,
                delay=reply.auto_delete_delay,
            )

    @staticmethod
    async def _handle_callback_reply(call: CallbackQuery, reply: BotReply) -> None:
        if reply.alert is not None or reply.answer_callback:
            try:
                await call.answer(reply.alert, show_alert=reply.show_alert)
            except Exception:
                pass

        msg = call.message
        if not isinstance(msg, types.Message):
            return

        kwargs: dict[str, Any] = {}
        if reply.clear_reply_markup:
            kwargs["reply_markup"] = None
        elif reply.reply_markup is not None:
            kwargs["reply_markup"] = reply.reply_markup
        if reply.parse_mode is not None:
            kwargs["parse_mode"] = reply.parse_mode

        if reply.edit is not None:
            await msg.edit_text(reply.edit, **kwargs)
        elif reply.clear_reply_markup:
            try:
                await msg.edit_reply_markup(reply_markup=None)
            except Exception:
                pass

        if reply.answer is not None:
            answer_kwargs: dict[str, Any] = {}
            if reply.reply_markup is not None:
                answer_kwargs["reply_markup"] = reply.reply_markup
            if reply.parse_mode is not None:
                answer_kwargs["parse_mode"] = reply.parse_mode
            if reply.disable_notification:
                answer_kwargs["disable_notification"] = True
            sent = await msg.answer(reply.answer, **answer_kwargs)
            if reply.auto_delete_sent:
                schedule_delete(sent, delay=reply.auto_delete_delay)

        if reply.delete_source:
            try:
                await msg.delete()
            except Exception:
                pass

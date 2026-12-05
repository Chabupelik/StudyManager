from __future__ import annotations

import asyncio
import contextlib
import html
import logging
import uuid
from collections import deque
from typing import Any

from aiogram import Bot, types
from aiogram.types import BufferedInputFile, InputMediaPhoto

from tgbot.repositories.backend_api import BackendApiRepository
from tgbot.repositories.vk_api import VkApiRepository
from tgbot.services.context_service import BotContextService
from tgbot.utils.formatting import (
    collect_vk_attachments,
    format_tg_quote_block,
    format_vk_author_header,
    format_vk_forwards,
    format_vk_reply_quote,
    format_vk_video_link,
)
from tgbot.utils.telegram import safe_download_tg_file

logger = logging.getLogger(__name__)

_TG_CAPTION_MAX_LEN = 1024


class BridgeService:
    """Bidirectional TG <-> VK message and edit bridge service."""

    def __init__(
        self,
        backend_api: BackendApiRepository,
        vk_api: VkApiRepository,
        context_service: BotContextService,
        vk_group_id: int = 0,
        *,
        album_delay: float = 1.5,
        media_fetch_delay: float = 4.5,
        text_fetch_delay: float = 0.1,
    ) -> None:
        self.backend_api = backend_api
        self.vk_api = vk_api
        self.context_service = context_service
        self.vk_group_id = vk_group_id
        self.album_delay = album_delay
        self.media_fetch_delay = media_fetch_delay
        self.text_fetch_delay = text_fetch_delay

        self._album_cache: dict[str, list[types.Message]] = {}
        self._tasks: set[asyncio.Task[None]] = set()
        self._processed_vk_queue: deque[tuple[int, int]] = deque(maxlen=2000)
        self._processed_vk_set: set[tuple[int, int]] = set()

    def _track_task(self, task: asyncio.Task[None]) -> None:
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)

    async def stop(self) -> None:
        tasks = list(self._tasks)
        for task in tasks:
            task.cancel()
        for task in tasks:
            with contextlib.suppress(asyncio.CancelledError):
                await task
        self._tasks.clear()
        self._album_cache.clear()

    async def resolve_vk_author_name(self, vk_user_id: int) -> str:
        mapped = self.context_service.get_vk_display_name(vk_user_id)
        if mapped:
            return mapped
        return await self.vk_api.fetch_user_name(vk_user_id)

    def _mark_vk_msg_seen(self, vk_peer_id: int, msg_hash: int) -> bool:
        key = (vk_peer_id, msg_hash)
        if key in self._processed_vk_set:
            return False
        if (
            self._processed_vk_queue.maxlen is not None
            and len(self._processed_vk_queue) == self._processed_vk_queue.maxlen
        ):
            evicted = self._processed_vk_queue.popleft()
            self._processed_vk_set.discard(evicted)
        self._processed_vk_queue.append(key)
        self._processed_vk_set.add(key)
        return True

    # ---- Telegram -> VK ----

    async def handle_tg_message(self, message: types.Message) -> None:
        if not message.from_user or message.from_user.is_bot:
            return
        target_vk_peer = self.context_service.get_vk_peer_id(message.chat.id)
        if target_vk_peer is None:
            return

        if message.media_group_id:
            group_id = message.media_group_id
            if group_id not in self._album_cache:
                self._album_cache[group_id] = []
                task = asyncio.create_task(
                    self._flush_album_later(group_id, target_vk_peer)
                )
                self._track_task(task)
            self._album_cache[group_id].append(message)
            return

        await self.forward_tg_batch_to_vk([message], target_vk_peer)

    async def _flush_album_later(self, media_group_id: str, peer_id: int) -> None:
        await asyncio.sleep(self.album_delay)
        msgs = self._album_cache.pop(media_group_id, [])
        if msgs:
            await self.forward_tg_batch_to_vk(msgs, peer_id)

    async def forward_tg_batch_to_vk(
        self, messages: list[types.Message], target_vk_peer: int
    ) -> None:
        first_msg = messages[0]
        if not first_msg.from_user:
            return
        bot = first_msg.bot

        tg_user_id = first_msg.from_user.id
        name = self.context_service.get_tg_display_name(
            tg_user_id, first_msg.from_user.full_name
        )

        if first_msg.from_user.username:
            vk_text_parts = [f"✈️ [TG] {name} ({first_msg.from_user.username})"]
        else:
            vk_text_parts = [f"✈️ [TG] {name}"]

        text_content = ""
        for msg in messages:
            if msg.text or msg.caption:
                text_content = msg.text or msg.caption or ""
                break

        if first_msg.reply_to_message:
            reply_msg = first_msg.reply_to_message
            if reply_msg.from_user:
                reply_user = self.context_service.get_tg_display_name(
                    reply_msg.from_user.id, reply_msg.from_user.full_name
                )
            else:
                reply_user = "Кого-то"
            orig_text = reply_msg.text or reply_msg.caption or "[Медиафайл/Вложение]"
            vk_text_parts.append(format_tg_quote_block(reply_user, orig_text))

        attachments: list[str] = []

        def handle_upload_result(att_result: str, fname: str, icon: str) -> None:
            if att_result == "VK_REJECTED":
                vk_text_parts.append(
                    f"{icon} <i>[ВКонтакте отклонил файл {fname} (формат запрещен в ВК)]</i>"
                )
            elif att_result:
                attachments.append(att_result)

        for msg in messages:
            if bot is None:
                break
            try:
                if msg.photo:
                    photo_bytes = await safe_download_tg_file(
                        bot, msg.photo[-1].file_id
                    )
                    if isinstance(photo_bytes, bytes):
                        if attachments:
                            await asyncio.sleep(1.5)
                        att = await self.vk_api.upload_photo(
                            photo_bytes, target_vk_peer
                        )
                        if att:
                            attachments.append(att)

                elif msg.document:
                    doc_bytes = await safe_download_tg_file(bot, msg.document.file_id)
                    fname = msg.document.file_name or f"file_{uuid.uuid4().hex[:6]}"
                    if isinstance(doc_bytes, bytes):
                        att = await self.vk_api.upload_document(
                            doc_bytes, fname, target_vk_peer
                        )
                        handle_upload_result(att, fname, "📄")
                    elif doc_bytes == "TOO_BIG":
                        vk_text_parts.append(
                            f"📄 <i>[Файл {fname} больше 20МБ (лимит Telegram бота)]</i>"
                        )

                elif msg.audio:
                    audio_bytes = await safe_download_tg_file(bot, msg.audio.file_id)
                    fname = msg.audio.file_name or "audio.mp3"
                    if isinstance(audio_bytes, bytes):
                        att = await self.vk_api.upload_document(
                            audio_bytes, fname, target_vk_peer
                        )
                        handle_upload_result(att, fname, "🎵")
                    elif audio_bytes == "TOO_BIG":
                        vk_text_parts.append(
                            f"🎵 <i>[Аудиофайл {fname} больше 20МБ]</i>"
                        )
                    if not text_content:
                        text_content = "🎵 [Аудиофайл]"

                elif msg.voice:
                    voice_bytes = await safe_download_tg_file(bot, msg.voice.file_id)
                    if isinstance(voice_bytes, bytes):
                        att = await self.vk_api.upload_voice(
                            voice_bytes, target_vk_peer
                        )
                        if att:
                            attachments.append(att)
                    if not text_content:
                        text_content = "🎤"

                elif msg.video:
                    video_bytes = await safe_download_tg_file(bot, msg.video.file_id)
                    fname = msg.video.file_name or f"video_{uuid.uuid4().hex[:6]}.mp4"
                    if isinstance(video_bytes, bytes):
                        att = await self.vk_api.upload_document(
                            video_bytes, fname, target_vk_peer
                        )
                        handle_upload_result(att, fname, "🎥")
                    elif video_bytes == "TOO_BIG":
                        vk_text_parts.append(
                            f"🎥 <i>[Видео {fname} больше 20МБ (лимит Telegram бота)]</i>"
                        )

                elif msg.sticker:
                    sticker_bytes = await safe_download_tg_file(
                        bot, msg.sticker.file_id
                    )
                    fname = f"sticker_{uuid.uuid4().hex[:6]}.webp"
                    if isinstance(sticker_bytes, bytes):
                        att = await self.vk_api.upload_document(
                            sticker_bytes, fname, target_vk_peer
                        )
                        if att and att != "VK_REJECTED":
                            attachments.append(att)
                            emoji = msg.sticker.emoji or "✨"
                            if not text_content:
                                text_content = f"{emoji} [Стикер из Telegram]"
                        elif att == "VK_REJECTED":
                            handle_upload_result(att, fname, "✨")

                elif msg.video_note:
                    if not text_content:
                        text_content = "[Видеосообщение ⭕️]"

            except Exception as exc:
                logger.error("Failed to process TG media for VK: %s", exc)

        if text_content:
            vk_text_parts.append(text_content)

        vk_text = "\n\n".join(vk_text_parts)
        attachment_str = ",".join(attachments)
        vk_msg_id = await self.vk_api.send_message(
            vk_text, target_vk_peer, attachment_str
        )
        if vk_msg_id:
            await self.backend_api.save_bridge_links(
                [m.message_id for m in messages], vk_msg_id
            )

    async def handle_tg_edit(self, message: types.Message) -> None:
        if not message.from_user or message.from_user.is_bot:
            return
        target_vk_peer = self.context_service.get_vk_peer_id(message.chat.id)
        if target_vk_peer is None:
            return

        vk_msg_id = await self.backend_api.get_vk_by_tg(message.message_id)
        if not vk_msg_id:
            return

        name = self.context_service.get_tg_display_name(
            message.from_user.id, message.from_user.full_name
        )
        text_content = message.text or message.caption or "[Изменено на медиа-файл]"
        new_vk_text = f"✈️ [TG] {name}:\n{text_content} ✏️"
        try:
            old_attachments = await self.vk_api.get_attachments_str(
                vk_msg_id, peer_id=target_vk_peer
            )
            await self.vk_api.edit_message(
                vk_msg_id, target_vk_peer, new_vk_text, old_attachments
            )
        except Exception as exc:
            logger.error("Failed to edit message in VK: %s", exc)

    # ---- VK -> Telegram ----

    async def handle_vk_update(self, update: dict[str, Any], bot: Bot) -> None:
        update_type = update.get("type")
        if update_type == "message_new":
            await self._handle_vk_new_message(update, bot)
        elif update_type == "message_edit":
            await self._handle_vk_edit_message(update, bot)

    async def _handle_vk_new_message(self, update: dict[str, Any], bot: Bot) -> None:
        msg = update.get("object", {}).get("message", {})
        if not msg:
            return

        from_id = int(msg.get("from_id", 0))
        if self.vk_group_id and from_id == -self.vk_group_id:
            return

        vk_peer_id = int(msg.get("peer_id", 0))
        tg_target_chat = self.context_service.get_tg_chat_id(vk_peer_id)
        if tg_target_chat is None:
            return

        vk_msg_hash = int(msg.get("conversation_message_id") or msg.get("id") or 0)
        if vk_msg_hash and not self._mark_vk_msg_seen(vk_peer_id, vk_msg_hash):
            return

        has_attachments = any(
            [
                msg.get("attachments"),
                msg.get("fwd_messages"),
                msg.get("reply_message"),
            ]
        )
        delay = self.media_fetch_delay if has_attachments else self.text_fetch_delay
        task = asyncio.create_task(
            self._process_delayed_vk_msg(msg, tg_target_chat, delay, bot)
        )
        self._track_task(task)

    async def _format_vk_message_html(
        self, msg: dict[str, Any], *, edited: bool = False
    ) -> tuple[str, list[dict[str, Any]]]:
        from_id = int(msg.get("from_id", 0))
        name = await self.resolve_vk_author_name(from_id)
        parts = [format_vk_author_header(from_id, name, edited=edited)]

        if "reply_message" in msg:
            reply_msg = msg["reply_message"]
            reply_author = await self.resolve_vk_author_name(
                int(reply_msg.get("from_id", 0))
            )
            parts.append(
                format_vk_reply_quote(reply_author, str(reply_msg.get("text", "")))
            )

        if msg.get("fwd_messages"):
            fwd_lines = await format_vk_forwards(
                msg["fwd_messages"], self.resolve_vk_author_name
            )
            parts.append("<b>✉️ Пересланные сообщения:</b>\n" + "\n".join(fwd_lines))

        text = str(msg.get("text", ""))
        if text:
            parts.append(html.escape(text))

        tg_text = "\n\n".join(parts)
        all_attachments = collect_vk_attachments(msg)
        for att in all_attachments:
            if att.get("type") == "video" and "video" in att:
                tg_text += f"\n\n{format_vk_video_link(att['video'])}"

        return tg_text, all_attachments

    async def _process_delayed_vk_msg(
        self,
        original_msg: dict[str, Any],
        target_chat: int,
        delay: float,
        bot: Bot,
    ) -> None:
        if delay > 0:
            await asyncio.sleep(delay)

        current_msg = original_msg
        try:
            vk_id = int(original_msg.get("id", 0))
            conv_id = original_msg.get("conversation_message_id")
            if vk_id != 0:
                refreshed = await self.vk_api.get_message_by_id(vk_id)
            elif conv_id:
                refreshed = await self.vk_api.get_message_by_conversation_id(
                    int(original_msg.get("peer_id", 0)), int(conv_id)
                )
            else:
                refreshed = None

            if refreshed:
                current_msg = refreshed
        except Exception as exc:
            logger.error("Failed to refresh VK message details: %s", exc)

        tg_text, all_attachments = await self._format_vk_message_html(
            current_msg, edited=False
        )

        photos: list[BufferedInputFile] = []
        docs: list[BufferedInputFile] = []
        voices: list[BufferedInputFile] = []

        for att in all_attachments:
            try:
                att_type = att.get("type")
                if att_type == "photo":
                    sizes = att["photo"]["sizes"]
                    photo_url = sorted(sizes, key=lambda x: x["width"])[-1]["url"]
                    file_bytes = await self.vk_api.download_file_to_bytes(photo_url)
                    if file_bytes:
                        photos.append(
                            BufferedInputFile(
                                file_bytes,
                                filename=f"photo_{uuid.uuid4().hex[:6]}.jpg",
                            )
                        )
                elif att_type == "doc":
                    doc_url = att["doc"]["url"]
                    doc_title = att["doc"].get("title", f"file_{uuid.uuid4().hex[:6]}")
                    file_bytes = await self.vk_api.download_file_to_bytes(doc_url)
                    if file_bytes:
                        docs.append(BufferedInputFile(file_bytes, filename=doc_title))
                elif att_type == "audio_message":
                    voice_url = att["audio_message"]["link_ogg"]
                    file_bytes = await self.vk_api.download_file_to_bytes(voice_url)
                    if file_bytes:
                        voices.append(
                            BufferedInputFile(
                                file_bytes,
                                filename=f"voice_{uuid.uuid4().hex[:6]}.ogg",
                            )
                        )
            except Exception as exc:
                logger.error("Failed to download VK attachment: %s", exc)

        try:
            sent_msgs: list[types.Message] = []
            caption_used = False
            has_media = bool(photos or docs or voices)

            if has_media and len(tg_text) > _TG_CAPTION_MAX_LEN:
                sent_msgs.append(await bot.send_message(target_chat, tg_text))
                caption_used = True

            if photos:
                for i in range(0, len(photos), 10):
                    chunk = photos[i : i + 10]
                    caption = tg_text if not caption_used else None
                    if len(chunk) == 1:
                        sent_msgs.append(
                            await bot.send_photo(
                                target_chat, photo=chunk[0], caption=caption
                            )
                        )
                    else:
                        media = [
                            InputMediaPhoto(
                                media=photo,
                                caption=caption if idx == 0 else None,
                            )
                            for idx, photo in enumerate(chunk)
                        ]
                        sent_msgs.extend(
                            await bot.send_media_group(target_chat, media=media)
                        )
                    caption_used = True

            for doc in docs:
                sent_msgs.append(
                    await bot.send_document(
                        target_chat,
                        document=doc,
                        caption=tg_text if not caption_used else None,
                    )
                )
                caption_used = True

            for voice in voices:
                sent_msgs.append(
                    await bot.send_voice(
                        target_chat,
                        voice=voice,
                        caption=tg_text if not caption_used else None,
                    )
                )
                caption_used = True

            if not caption_used:
                sent_msgs.append(await bot.send_message(target_chat, tg_text))

            if sent_msgs:
                vk_save_id = current_msg.get("id")
                if not vk_save_id:
                    vk_save_id = current_msg.get("conversation_message_id")
                if vk_save_id:
                    await self.backend_api.save_bridge_links(
                        [sent_msgs[0].message_id], int(vk_save_id)
                    )
        except Exception as exc:
            logger.error("Error forwarding VK message to TG: %s", exc)

    async def _handle_vk_edit_message(self, update: dict[str, Any], bot: Bot) -> None:
        msg_obj = update.get("object", {})
        msg = msg_obj.get("message", msg_obj)
        if not msg:
            return

        from_id = int(msg.get("from_id", 0))
        if self.vk_group_id and from_id == -self.vk_group_id:
            return

        vk_peer_id = int(msg.get("peer_id", 0))
        tg_target_chat = self.context_service.get_tg_chat_id(vk_peer_id)
        if tg_target_chat is None:
            return

        vk_search_id = msg.get("id") or msg.get("conversation_message_id")
        if not vk_search_id:
            return

        tg_msg_id = await self.backend_api.get_tg_by_vk(int(vk_search_id))
        if tg_msg_id is None:
            logger.warning(
                "VK edit: TG bridge link not found for VK msg %s", vk_search_id
            )
            return

        tg_text, _ = await self._format_vk_message_html(msg, edited=True)
        try:
            await bot.edit_message_caption(
                chat_id=tg_target_chat,
                message_id=tg_msg_id,
                caption=tg_text,
            )
        except Exception as cap_exc:
            try:
                await bot.edit_message_text(
                    tg_text,
                    chat_id=tg_target_chat,
                    message_id=tg_msg_id,
                )
            except Exception as text_exc:
                logger.error(
                    "Failed to edit TG message %s (cap=%s, text=%s)",
                    tg_msg_id,
                    cap_exc,
                    text_exc,
                )

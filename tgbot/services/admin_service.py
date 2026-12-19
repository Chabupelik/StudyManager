from __future__ import annotations

import asyncio
import contextlib
import html
import logging

from aiogram import Bot

from tgbot.repositories.backend_api import BackendApiRepository
from tgbot.repositories.vk_api import VkApiRepository
from tgbot.schemas.response import BotReply
from tgbot.services.context_service import BotContextService
from tgbot.utils.formatting import format_vk_author_header, format_vk_reply_quote

logger = logging.getLogger(__name__)


class AdminService:
    """Admin commands: /help, /vk_names, and /clear_media."""

    def __init__(
        self,
        backend_api: BackendApiRepository,
        vk_api: VkApiRepository,
        context_service: BotContextService | None = None,
    ) -> None:
        self.backend_api = backend_api
        self.vk_api = vk_api
        self.context_service = context_service

    def help_reply(self, tg_user_id: int = 0, tg_chat_id: int | None = None) -> BotReply:
        is_admin = bool(
            self.context_service and self.context_service.is_chat_admin(tg_user_id, tg_chat_id)
        )
        is_group = tg_chat_id is not None and tg_chat_id < 0

        lines = [
            "📖 <b>СПРАВОЧНАЯ ИНФОРМАЦИЯ</b>",
            "━━━━━━━━━━━━━━━━━━",
            "",
            "Бот <b>StudyManager</b> работает вместе с Mini App: отправляет уведомления о дежурствах и синхронизирует сообщения между чатами Telegram и ВКонтакте.",
            "",
            "🔹 <b>Доступные команды:</b>",
            "• <code>/start</code> — запуск бота",
            "• <code>/help</code> — показать эту справку",
        ]

        if is_admin:
            lines.extend(
                [
                    "",
                    "🟠 <b>ДЛЯ АДМИНИСТРАТОРОВ:</b>",
                    "🔸 <code>/vk_names</code> — проверить сопоставление пользователей с VK.",
                    "🔸 <code>/clear_media</code> — очистить медиа из пересланных сообщений VK (ответом на сообщение в группе).",
                    "🔸 Выгрузка месячной ведомости в <code>.xlsx</code> запускается из вкладки статистики в Mini App.",
                ]
            )
        else:
            lines.extend(
                [
                    "",
                    "Расписание, посещаемость и дежурства доступны в мини-приложении StudyManager.",
                ]
            )

        return BotReply(
            answer="\n".join(lines),
            disable_notification=is_group,
            auto_delete_trigger=is_group,
            auto_delete_sent=is_group,
            auto_delete_delay=60,
        )

    async def check_vk_names(self, tg_user_id: int, tg_chat_id: int) -> BotReply:
        try:
            status_code, data = await self.backend_api.get_vk_names_users(
                tg_user_id=tg_user_id,
                tg_chat_id=tg_chat_id,
            )
        except Exception as exc:
            logger.error("Failed to fetch vk_names users: %s", exc)
            return BotReply(answer=f"❌ Ошибка связи с сервером: {exc}")

        if status_code == 403:
            return BotReply(answer="⛔️ У вас нет прав.")
        if status_code == 404:
            return BotReply(answer="❌ Группа для этого чата не найдена.")
        if status_code != 200 or not isinstance(data, dict):
            return BotReply(answer=f"❌ Ошибка сервера (код {status_code}).")

        users = list(data.get("users", []))
        scope_name = str(data.get("scope_name") or "")

        with_vk_id = [u for u in users if u.get("vk_user_id")]
        no_vk_id = [u for u in users if not u.get("vk_user_id")]

        found_list: list[str] = []
        error_id_list: list[str] = []

        try:
            if with_vk_id:
                vk_ids = [int(u["vk_user_id"]) for u in with_vk_id]
                vk_users = await self.vk_api.get_users_info(vk_ids)
                vk_response_map = {
                    int(u["id"]): f"{u['first_name']} {u['last_name']}".strip() for u in vk_users
                }
                for u in with_vk_id:
                    vk_id = int(u["vk_user_id"])
                    name = html.escape(str(u["full_name"]))
                    if vk_id in vk_response_map:
                        vk_name = html.escape(vk_response_map[vk_id])
                        found_list.append(f"✅ {name} → <b>{vk_name}</b>")
                    else:
                        error_id_list.append(f"❌ {name} (ID: <code>{vk_id}</code>)")
        except Exception as exc:
            logger.error("VK API error during /vk_names: %s", exc)
            return BotReply(answer=f"❌ Ошибка VK API: {html.escape(str(exc))}")

        header = f"📊 <b>ПРОВЕРКА СПИСКА VK</b> ({html.escape(scope_name)})\n"
        report = [header]

        if found_list:
            report.append("<b>Успешно сопоставлены:</b>")
            report.extend(found_list)
            report.append("")

        if error_id_list:
            report.append("<b>Неверные ID (профиль не найден):</b>")
            report.extend(error_id_list)
            report.append("")

        if no_vk_id:
            report.append("<b>VK ID не указан:</b>")
            report.extend(f"⚠️ {html.escape(str(u['full_name']))}" for u in no_vk_id)

        if not found_list and not error_id_list and not no_vk_id:
            report.append("Список участников пуст.")

        return BotReply(answer="\n".join(report))

    async def clear_media(
        self,
        bot: Bot | None,
        tg_user_id: int,
        tg_chat_id: int,
        reply_to_msg_id: int | None,
    ) -> BotReply | None:
        if reply_to_msg_id is None:
            return BotReply(answer="⚠️ Ответь на сообщение, с которого начать.")

        try:
            status_code, data = await self.backend_api.get_bridge_links_for_clear(
                from_tg_msg_id=reply_to_msg_id,
                tg_user_id=tg_user_id,
                tg_chat_id=tg_chat_id,
            )
        except Exception as exc:
            logger.error("Failed to fetch bridge links for clear_media: %s", exc)
            return BotReply(answer=f"❌ Ошибка связи с сервером: {exc}")

        if status_code == 403:
            return None
        if status_code == 404 or not isinstance(data, dict):
            return BotReply(answer="❌ Чат не сопоставлен с VK.")

        vk_peer_id = int(data["vk_peer_id"])
        links = list(data.get("links", []))
        if not links:
            return BotReply(answer="❌ Сообщения не найдены в базе.")

        if bot is None:
            return None

        status_msg = await bot.send_message(
            chat_id=tg_chat_id,
            text=f"⏳ Проверяю {len(links)} сообщений...",
            disable_notification=True,
        )

        success_count = 0
        try:
            for row in links:
                tg_mid = int(row["tg_msg_id"])
                vk_id = row.get("vk_msg_id")
                if not vk_id:
                    continue
                vk_id_int = int(vk_id)

                try:
                    vk_msg = await self.vk_api.get_message_by_conversation_id(vk_peer_id, vk_id_int)
                    if vk_msg is None:
                        candidate = await self.vk_api.get_message_by_id(vk_id_int)
                        if candidate and candidate.get("peer_id") in (None, vk_peer_id):
                            vk_msg = candidate

                    if not vk_msg:
                        continue

                    from_id = int(vk_msg.get("from_id", 0))
                    if from_id < 0:
                        continue

                    name = await self.vk_api.fetch_user_name(from_id)
                    parts = [format_vk_author_header(from_id, name)]

                    if "reply_message" in vk_msg:
                        reply_msg = vk_msg["reply_message"]
                        reply_name = await self.vk_api.fetch_user_name(
                            int(reply_msg.get("from_id", 0))
                        )
                        reply_text = reply_msg.get("text") or "[Вложение]"
                        parts.append(format_vk_reply_quote(reply_name, reply_text))

                    if vk_msg.get("text"):
                        parts.append(html.escape(str(vk_msg["text"])))

                    sent = await bot.send_message(
                        chat_id=tg_chat_id,
                        text="\n\n".join(parts),
                        disable_notification=True,
                    )
                    await self.backend_api.save_bridge_links([sent.message_id], vk_id_int)
                    await bot.delete_message(tg_chat_id, tg_mid)
                    success_count += 1
                    await asyncio.sleep(0.3)
                except Exception as exc:
                    logger.error("Error replacing TG message %s: %s", tg_mid, exc)
        finally:
            with contextlib.suppress(Exception):
                await status_msg.delete()

        return BotReply(
            answer=f"✅ Очищено сообщений из ВК: {success_count}.",
            auto_delete_trigger=True,
            auto_delete_sent=True,
            auto_delete_delay=5,
        )

from __future__ import annotations

import asyncio
import io
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

from aiogram import Bot, types
from aiogram.filters import CommandObject
from aiogram.types import (
    BotCommandScopeAllChatAdministrators,
    BotCommandScopeAllGroupChats,
    BotCommandScopeAllPrivateChats,
    BotCommandScopeChat,
    BotCommandScopeChatMember,
    BotCommandScopeDefault,
)
from openpyxl import load_workbook

from tgbot.core.config import BotSettings
from tgbot.filters.bridge import IsBridgedEditFilter, IsBridgedMessageFilter
from tgbot.main import create_container, create_dispatcher
from tgbot.middlewares.response import ResponseMiddleware
from tgbot.repositories.vk_api import VkApiRepository
from tgbot.routers.admin import vk_names_command
from tgbot.routers.callbacks import web_undo_callback
from tgbot.routers.common import help_command, start_command
from tgbot.services.admin_service import AdminService
from tgbot.services.bridge_service import BridgeService
from tgbot.services.commands_service import (
    ADMIN_GROUP_COMMANDS,
    ADMIN_PRIVATE_COMMANDS,
    USER_PRIVATE_COMMANDS,
    BotCommandsService,
)
from tgbot.services.context_service import BotContextService
from tgbot.services.duty_undo_service import DutyUndoService
from tgbot.services.report_service import ReportService, build_attendance_workbook


class FakeBackendApiRepo:
    def __init__(self) -> None:
        self.context_status = 200
        self.context_data = {
            "groups": [
                {
                    "id": 1,
                    "name": "37/1",
                    "tg_chat_id": -100111,
                    "vk_peer_id": 2000000001,
                },
                {
                    "id": 2,
                    "name": "37/2",
                    "tg_chat_id": -100222,
                    "vk_peer_id": 2000000002,
                },
            ],
            "tg_names": {"101": "Иван Иванов"},
            "vk_names": {"501": "Петр Петров"},
            "superadmin_tg_ids": [999],
            "group_admin_tg_ids": {"1": [101], "2": [202]},
        }
        self.report_response: tuple[int, object] = (
            200,
            {
                "group_id": 2,
                "group_name": "37/2",
                "year": 2026,
                "month": 12,
                "grey_days": [6, 13, 20, 27],
                "students": [
                    {"id": 10, "full_name": "Борисов Борис"},
                    {"id": 11, "full_name": "Алексеев Алексей"},
                ],
                "records": [
                    {"day": 1, "user_id": 10, "status": 1},
                    {"day": 1, "user_id": 11, "status": 2},
                    {"day": 2, "user_id": 10, "status": 2},
                ],
            },
        )
        self.vk_names_response: tuple[int, object] = (
            200,
            {
                "scope_name": "37/2",
                "users": [
                    {"id": 10, "full_name": "Алексеев <А>", "vk_user_id": 501},
                    {"id": 11, "full_name": "Борисов Б", "vk_user_id": 99999},
                    {"id": 12, "full_name": "Сидоров В", "vk_user_id": None},
                ],
            },
        )
        self.undo_response: tuple[int, object] = (
            200,
            {"status": "ok", "group_id": 2, "vk_peer_id": 2000000002},
        )
        self.clear_links_response: tuple[int, object] = (
            200,
            {
                "group_id": 2,
                "vk_peer_id": 2000000002,
                "links": [
                    {"tg_msg_id": 700, "vk_msg_id": 41},
                    {"tg_msg_id": 701, "vk_msg_id": 42},
                ],
            },
        )
        self.saved_links: list[tuple[list[int], int]] = []
        self.vk_by_tg: dict[int, int] = {555: 888}
        self.tg_by_vk: dict[int, int] = {777: 666}

    async def open(self) -> None:
        return None

    async def close(self) -> None:
        return None

    async def get_bot_context(self) -> tuple[int, object]:
        return self.context_status, self.context_data

    async def get_attendance_report(
        self,
        year: int,
        month: int,
        tg_user_id: int,
        group_id: int | None = None,
    ) -> tuple[int, object]:
        return self.report_response

    async def get_vk_names_users(
        self, tg_user_id: int, tg_chat_id: int | None = None
    ) -> tuple[int, object]:
        return self.vk_names_response

    async def undo_duties(self, undo_id: str, tg_user_id: int) -> tuple[int, object]:
        return self.undo_response

    async def save_bridge_links(self, tg_msg_ids: list[int], vk_msg_id: int) -> bool:
        self.saved_links.append((tg_msg_ids, vk_msg_id))
        return True

    async def get_bridge_links_for_clear(
        self, from_tg_msg_id: int, tg_user_id: int, tg_chat_id: int
    ) -> tuple[int, object]:
        return self.clear_links_response

    async def get_vk_by_tg(self, tg_msg_id: int) -> int | None:
        return self.vk_by_tg.get(tg_msg_id)

    async def get_tg_by_vk(self, vk_msg_id: int) -> int | None:
        return self.tg_by_vk.get(vk_msg_id)


class FakeVkApiRepo:
    def __init__(self) -> None:
        self.is_configured = True
        self.sent_messages: list[tuple[str, int, str]] = []
        self.edited_messages: list[tuple[int, int, str, str]] = []
        self.next_vk_msg_id = 9001
        self.users_info = [{"id": 501, "first_name": "Petr", "last_name": "Petrov & Co"}]
        self.messages_by_id: dict[int, dict] = {}
        self.messages_by_conv_id: dict[tuple[int, int], dict] = {}
        self.attachments_str = "photo1_2"
        self.upload_doc_result = "doc1_2"
        self.upload_photo_result = "photo1_9"
        self.downloaded_bytes: bytes | None = b"fake-bytes"

    async def open(self) -> None:
        return None

    async def close(self) -> None:
        return None

    async def get_users_info(self, user_ids: list[int]) -> list[dict]:
        return list(self.users_info)

    async def fetch_user_name(self, user_id: int) -> str:
        return f"VK User {user_id}"

    async def send_message(self, text: str, peer_id: int, attachment: str = "") -> int | None:
        self.sent_messages.append((text, peer_id, attachment))
        self.next_vk_msg_id += 1
        return self.next_vk_msg_id

    async def edit_message(
        self, vk_msg_id: int, peer_id: int, new_text: str, attachment: str = ""
    ) -> bool:
        self.edited_messages.append((vk_msg_id, peer_id, new_text, attachment))
        return True

    async def get_message_by_id(self, vk_msg_id: int) -> dict | None:
        return self.messages_by_id.get(vk_msg_id)

    async def get_message_by_conversation_id(self, peer_id: int, conv_msg_id: int) -> dict | None:
        return self.messages_by_conv_id.get((peer_id, conv_msg_id))

    async def get_attachments_str(self, vk_msg_id: int, peer_id: int | None = None) -> str:
        return self.attachments_str

    async def upload_photo(self, photo_bytes: bytes, peer_id: int, retry_count: int = 3) -> str:
        return self.upload_photo_result

    async def upload_document(self, file_bytes: bytes, filename: str, peer_id: int) -> str:
        return self.upload_doc_result

    async def upload_voice(self, voice_bytes: bytes, peer_id: int) -> str:
        return "audio_message1_5"

    async def download_file_to_bytes(self, url: str) -> bytes | None:
        return self.downloaded_bytes


class BotArchitectureAndLogicTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self) -> None:
        self.settings = BotSettings(
            bot_token="123:test",
            backend_url="http://backend:8000",
            internal_secret="secret",
            vk_token="vk-token",
            vk_group_id=555000,
        )
        self.backend_api = FakeBackendApiRepo()
        self.vk_api = FakeVkApiRepo()
        self.context = BotContextService(self.backend_api)

    async def test_context_service_refresh_and_lookups(self) -> None:
        ok = await self.context.refresh()
        self.assertTrue(ok)
        self.assertEqual(self.context.bridged_groups_count, 2)
        self.assertEqual(self.context.get_vk_peer_id(-100111), 2000000001)
        self.assertEqual(self.context.get_tg_chat_id(2000000002), -100222)
        self.assertEqual(self.context.get_group_id_by_tg_chat(-100222), 2)
        self.assertEqual(self.context.get_tg_display_name(101, "Fallback"), "Иван Иванов")
        self.assertEqual(self.context.get_tg_display_name(777, "Fallback"), "Fallback")
        self.assertEqual(self.context.get_vk_display_name(501), "Петр Петров")
        self.assertTrue(self.context.is_any_admin(999))
        self.assertTrue(self.context.is_any_admin(101))
        self.assertFalse(self.context.is_any_admin(888))

    async def test_report_service_and_excel_generation(self) -> None:
        service = ReportService(self.backend_api)

        welcome = await service.handle_start(101, None)
        self.assertIn("StudyManager", welcome.answer or "")

        bad_fmt = await service.handle_start(101, "report_bad")
        self.assertIn("Неверный формат", bad_fmt.answer or "")

        self.backend_api.report_response = (403, {"detail": "Forbidden"})
        forbidden = await service.handle_start(101, "report_2026_12_2")
        self.assertIn("Только администраторы", forbidden.answer or "")

        self.backend_api.report_response = (
            200,
            {
                "group_id": 2,
                "group_name": "37/2",
                "year": 2026,
                "month": 12,
                "grey_days": [6],
                "students": [
                    {"id": 10, "full_name": "Борисов Борис"},
                    {"id": 11, "full_name": "Алексеев Алексей"},
                ],
                "records": [
                    {"day": 1, "user_id": 10, "status": 1},
                    {"day": 1, "user_id": 11, "status": 2},
                    {"day": 2, "user_id": 10, "status": 2},
                ],
            },
        )
        reply = await service.handle_start(202, "report_2026_12_2")
        self.assertIsNotNone(reply.document)
        self.assertEqual(reply.chat_action, "upload_document")
        self.assertIn("37/2", reply.caption or "")

        wb = load_workbook(io.BytesIO(reply.document.data))
        ws = wb["Ведомость"]
        # Row 5 = Алексеев Алексей (sorted alphabetically before Борисов Борис)
        self.assertEqual(ws.cell(row=5, column=3).value, "Алексеев Алексей")
        self.assertEqual(ws.cell(row=5, column=4).value, 2)  # day 1: uv=2
        self.assertEqual(ws.cell(row=6, column=3).value, "Борисов Борис")
        self.assertEqual(ws.cell(row=6, column=4).value, 2)  # day 1: nb=2
        self.assertEqual(ws.cell(row=6, column=5).value, 2)  # day 2: uv=2
        # Totals column for day 1 (col 4): 2 + 2 = 4 hours
        self.assertEqual(ws.cell(row=7, column=4).value, 4)
        # Grey day 6 header fill (col = 3 + 6 = 9)
        self.assertEqual(ws.cell(row=3, column=9).fill.start_color.rgb, "00E7E6E6")

    async def test_build_attendance_workbook_direct(self) -> None:
        buf = build_attendance_workbook(
            {
                "group_name": "Test",
                "year": 2026,
                "month": 2,
                "grey_days": [1],
                "students": [{"id": 1, "full_name": "Иванов И."}],
                "records": [{"day": 2, "user_id": 1, "status": 1}],
            }
        )
        wb = load_workbook(buf)
        ws = wb.active
        self.assertIsNotNone(ws)
        self.assertEqual(ws.cell(row=5, column=5).value, 2)

    async def test_admin_service_vk_names_and_clear_media(self) -> None:
        await self.context.refresh()
        admin = AdminService(self.backend_api, self.vk_api, self.context)

        user_help = admin.help_reply(888, 888)
        self.assertIn("/start", user_help.answer or "")
        self.assertIn("/help", user_help.answer or "")
        self.assertNotIn("/vk_names", user_help.answer or "")
        self.assertNotIn("/clear_media", user_help.answer or "")
        self.assertFalse(user_help.auto_delete_sent)

        admin_group_help = admin.help_reply(202, -100222)
        self.assertIn("/vk_names", admin_group_help.answer or "")
        self.assertIn("/clear_media", admin_group_help.answer or "")
        self.assertTrue(admin_group_help.disable_notification)
        self.assertTrue(admin_group_help.auto_delete_trigger)
        self.assertTrue(admin_group_help.auto_delete_sent)

        foreign_admin_help = admin.help_reply(101, -100222)
        self.assertNotIn("/vk_names", foreign_admin_help.answer or "")
        self.assertNotIn("/clear_media", foreign_admin_help.answer or "")

        res_ok = await admin.check_vk_names(202, -100222)
        self.assertIn("Алексеев &lt;А&gt;", res_ok.answer or "")
        self.assertIn("Petrov &amp; Co", res_ok.answer or "")
        self.assertIn("99999", res_ok.answer or "")
        self.assertIn("Сидоров В", res_ok.answer or "")

        self.backend_api.vk_names_response = (403, {"detail": "Forbidden"})
        res_403 = await admin.check_vk_names(888, -100222)
        self.assertIn("нет прав", res_403.answer or "")

        # clear_media without reply
        res_no_reply = await admin.clear_media(None, 202, -100222, None)
        self.assertIn("Ответь на сообщение", res_no_reply.answer or "")

        # clear_media processes user message and skips negative community bot message
        self.vk_api.messages_by_conv_id[(2000000002, 41)] = {
            "peer_id": 2000000002,
            "from_id": 501,
            "text": "Привет <world>",
        }
        self.vk_api.messages_by_conv_id[(2000000002, 42)] = {
            "peer_id": 2000000002,
            "from_id": -555000,
            "text": "Bot message",
        }
        bot = MagicMock(spec=Bot)
        status_msg = AsyncMock()
        replacement_msg = SimpleNamespace(message_id=950)
        bot.send_message = AsyncMock(side_effect=[status_msg, replacement_msg])
        bot.delete_message = AsyncMock()

        res_clear = await admin.clear_media(bot, 202, -100222, 700)
        self.assertIsNotNone(res_clear)
        self.assertIn("Очищено сообщений из ВК: 1", res_clear.answer or "")
        bot.delete_message.assert_awaited_once_with(-100222, 700)
        status_msg.delete.assert_awaited_once()
        self.assertEqual(self.backend_api.saved_links, [([950], 41)])

    async def test_duty_undo_service(self) -> None:
        await self.context.refresh()
        svc = DutyUndoService(self.backend_api, self.vk_api, self.context)

        ok_reply = await svc.undo("web_undo:abc123", 202, -100222, "🔔 <b>Назначены</b>")
        self.assertEqual(ok_reply.alert, "Изменения отменены")
        self.assertTrue(ok_reply.clear_reply_markup)
        self.assertIn("ОТМЕНЕНО", ok_reply.edit or "")
        self.assertEqual(
            self.vk_api.sent_messages[-1],
            ("🔄 Назначение дежурных с сайта отменено.", 2000000002, ""),
        )

        self.backend_api.undo_response = (403, {"detail": "Forbidden"})
        denied = await svc.undo("web_undo:abc123", 888, -100222, "text")
        self.assertEqual(denied.alert, "⛔️ Нет прав")
        self.assertTrue(denied.show_alert)

        self.backend_api.undo_response = (404, {"detail": "Not found"})
        missing = await svc.undo("web_undo:missing", 202, -100222, "text")
        self.assertTrue(missing.clear_reply_markup)
        self.assertTrue(missing.show_alert)

    async def test_bridge_service_tg_to_vk_and_vk_to_tg(self) -> None:
        await self.context.refresh()
        bridge = BridgeService(
            self.backend_api,
            self.vk_api,
            self.context,
            vk_group_id=555000,
            album_delay=0.02,
            media_fetch_delay=0.0,
            text_fetch_delay=0.0,
        )
        bot = MagicMock(spec=Bot)
        bot.get_file = AsyncMock(return_value=SimpleNamespace(file_path="files/a.webp"))
        bot.download_file = AsyncMock(return_value=io.BytesIO(b"sticker-data"))
        bot.send_message = AsyncMock(return_value=SimpleNamespace(message_id=321))
        bot.edit_message_caption = AsyncMock(side_effect=RuntimeError("no caption"))
        bot.edit_message_text = AsyncMock()

        # TG -> VK message with quote and rejected sticker
        self.vk_api.upload_doc_result = "VK_REJECTED"
        tg_msg = MagicMock(spec=types.Message)
        tg_msg.chat = SimpleNamespace(id=-100111)
        tg_msg.message_id = 555
        tg_msg.media_group_id = None
        tg_msg.from_user = SimpleNamespace(
            id=101, is_bot=False, full_name="Ivan TG", username="ivan"
        )
        tg_msg.text = "Привет из ТГ"
        tg_msg.caption = None
        tg_msg.photo = None
        tg_msg.document = None
        tg_msg.audio = None
        tg_msg.voice = None
        tg_msg.video = None
        tg_msg.sticker = SimpleNamespace(file_id="stk-1", emoji="🔥")
        tg_msg.video_note = None
        tg_msg.reply_to_message = SimpleNamespace(
            from_user=SimpleNamespace(id=101, full_name="Ivan TG"),
            text="Старое сообщение",
            caption=None,
        )
        tg_msg.bot = bot

        await bridge.handle_tg_message(tg_msg)
        sent_text, peer_id, att_str = self.vk_api.sent_messages[-1]
        self.assertEqual(peer_id, 2000000001)
        self.assertEqual(att_str, "")
        self.assertIn("✈️ [TG] Иван Иванов (ivan)", sent_text)
        self.assertIn("┃ 👤 Иван Иванов", sent_text)
        self.assertIn("Привет из ТГ", sent_text)
        self.assertEqual(self.backend_api.saved_links[-1], ([555], 9002))

        # TG edit -> VK edit
        await bridge.handle_tg_edit(tg_msg)
        self.assertEqual(self.vk_api.edited_messages[-1][0], 888)
        self.assertIn("✏️", self.vk_api.edited_messages[-1][2])

        # VK -> TG deduplication scoped per peer_id
        update_g1 = {
            "type": "message_new",
            "object": {
                "message": {
                    "id": 1001,
                    "conversation_message_id": 1,
                    "peer_id": 2000000001,
                    "from_id": 501,
                    "text": "Сообщение 1",
                }
            },
        }
        update_g2 = {
            "type": "message_new",
            "object": {
                "message": {
                    "id": 1002,
                    "conversation_message_id": 1,
                    "peer_id": 2000000002,
                    "from_id": 501,
                    "text": "Сообщение 2",
                }
            },
        }
        await bridge.handle_vk_update(update_g1, bot)
        await bridge.handle_vk_update(update_g1, bot)  # duplicate ignored
        await bridge.handle_vk_update(update_g2, bot)  # different peer must NOT collide!
        await asyncio.sleep(0.05)

        self.assertEqual(bot.send_message.await_count, 2)
        sent_calls = [c.args for c in bot.send_message.await_args_list]
        self.assertEqual(sent_calls[0][0], -100111)
        self.assertIn("Петр Петров", sent_calls[0][1])
        self.assertEqual(sent_calls[1][0], -100222)

        # VK edit -> TG edit fallback to edit_message_text
        await bridge.handle_vk_update(
            {
                "type": "message_edit",
                "object": {
                    "message": {
                        "id": 777,
                        "peer_id": 2000000001,
                        "from_id": 501,
                        "text": "Обновлено",
                    }
                },
            },
            bot,
        )
        bot.edit_message_text.assert_awaited_once()
        self.assertIn("(изменено)", bot.edit_message_text.await_args.args[0])
        await bridge.stop()

    async def test_filters_middleware_and_dispatcher_router_order(self) -> None:
        await self.context.refresh()

        msg_filter = IsBridgedMessageFilter()
        edit_filter = IsBridgedEditFilter()

        bridged_msg = SimpleNamespace(
            chat=SimpleNamespace(id=-100111),
            from_user=SimpleNamespace(id=101, is_bot=False),
            text="hello",
        )
        cmd_msg = SimpleNamespace(
            chat=SimpleNamespace(id=-100111),
            from_user=SimpleNamespace(id=101, is_bot=False),
            text="/vk_names",
        )
        unbridged_msg = SimpleNamespace(
            chat=SimpleNamespace(id=-999999),
            from_user=SimpleNamespace(id=101, is_bot=False),
            text="hello",
        )
        self.assertTrue(await msg_filter(bridged_msg, self.context))
        self.assertFalse(await msg_filter(cmd_msg, self.context))
        self.assertFalse(await msg_filter(unbridged_msg, self.context))
        self.assertTrue(await edit_filter(bridged_msg, self.context))

        # Test ResponseMiddleware executing 1-line routers
        mw = ResponseMiddleware()
        report_svc = ReportService(self.backend_api)
        admin_svc = AdminService(self.backend_api, self.vk_api, self.context)
        undo_svc = DutyUndoService(self.backend_api, self.vk_api, self.context)

        sent_msg = SimpleNamespace(message_id=44)
        message = MagicMock(spec=types.Message)
        message.chat = SimpleNamespace(id=-100222)
        message.from_user = SimpleNamespace(id=202)
        message.answer = AsyncMock(return_value=sent_msg)
        message.answer_document = AsyncMock(return_value=sent_msg)
        message.bot = MagicMock(spec=Bot)
        message.bot.send_chat_action = AsyncMock()

        async def start_h(ev, data):
            return await start_command(
                ev, CommandObject(command="start", args="report_2026_12_2"), report_svc
            )

        res = await mw(start_h, message, {})
        self.assertIsNone(res)
        message.bot.send_chat_action.assert_awaited_once()
        message.answer_document.assert_awaited_once()

        async def help_h(ev, data):
            return await help_command(ev, admin_svc)

        with patch("tgbot.middlewares.response.schedule_delete") as mock_del:
            await mw(help_h, message, {})
        mock_del.assert_called_once_with(message, sent_msg, delay=60)

        async def vk_names_h(ev, data):
            return await vk_names_command(ev, admin_svc)

        await mw(vk_names_h, message, {})
        self.assertIn("ПРОВЕРКА СПИСКА VK", message.answer.await_args.args[0])

        call_msg = MagicMock(spec=types.Message)
        call_msg.chat = SimpleNamespace(id=-100222)
        call_msg.html_text = "🔔 Дежурство"
        call_msg.edit_text = AsyncMock()
        call_msg.answer = AsyncMock()
        call_msg.delete = AsyncMock()

        call = MagicMock(spec=types.CallbackQuery)
        call.data = "web_undo:abc123"
        call.from_user = SimpleNamespace(id=202)
        call.message = call_msg
        call.answer = AsyncMock()

        async def undo_h(ev, data):
            return await web_undo_callback(ev, undo_svc)

        await mw(undo_h, call, {})
        call.answer.assert_awaited_once_with("Изменения отменены", show_alert=False)
        call_msg.edit_text.assert_awaited_once()

        container = create_container(self.settings, self.backend_api, self.vk_api)
        dp = create_dispatcher(container)
        self.assertEqual(
            [r.name for r in dp.sub_routers],
            ["common_commands", "admin_commands", "callbacks", "chat_bridge"],
        )

    async def test_bot_commands_service_sync_and_diff(self) -> None:
        await self.context.refresh()
        svc = BotCommandsService(self.context)
        bot = MagicMock(spec=Bot)

        async def fail_for_101(commands, scope=None, **kwargs):
            if isinstance(scope, BotCommandScopeChat) and scope.chat_id == 101:
                raise RuntimeError("chat not found")

        bot.set_my_commands = AsyncMock(side_effect=fail_for_101)
        bot.delete_my_commands = AsyncMock()

        await svc.sync(bot)

        set_calls = [
            (call.args[0], call.kwargs["scope"]) for call in bot.set_my_commands.await_args_list
        ]
        del_scopes = [call.kwargs["scope"] for call in bot.delete_my_commands.await_args_list]

        self.assertIn((USER_PRIVATE_COMMANDS, BotCommandScopeDefault()), set_calls)
        self.assertIn((USER_PRIVATE_COMMANDS, BotCommandScopeAllPrivateChats()), set_calls)
        self.assertIn(([], BotCommandScopeAllGroupChats()), set_calls)
        self.assertEqual(del_scopes, [BotCommandScopeAllChatAdministrators()])

        for admin_id in (101, 202, 999):
            self.assertIn(
                (ADMIN_PRIVATE_COMMANDS, BotCommandScopeChat(chat_id=admin_id)), set_calls
            )

        for chat_id, admin_id in ((-100111, 101), (-100111, 999), (-100222, 202), (-100222, 999)):
            self.assertIn(
                (
                    ADMIN_GROUP_COMMANDS,
                    BotCommandScopeChatMember(chat_id=chat_id, user_id=admin_id),
                ),
                set_calls,
            )

        # Second sync with unchanged context makes 0 additional API calls
        bot.set_my_commands.reset_mock()
        bot.delete_my_commands.reset_mock()
        await svc.sync(bot)
        bot.set_my_commands.assert_not_awaited()
        bot.delete_my_commands.assert_not_awaited()

        # Revoke admin 202 from group 2 and refresh
        self.backend_api.context_data["group_admin_tg_ids"] = {"1": [101], "2": []}
        await self.context.refresh()
        await svc.sync(bot)

        bot.set_my_commands.assert_not_awaited()
        revoked_scopes = [call.kwargs["scope"] for call in bot.delete_my_commands.await_args_list]
        self.assertIn(BotCommandScopeChat(chat_id=202), revoked_scopes)
        self.assertIn(BotCommandScopeChatMember(chat_id=-100222, user_id=202), revoked_scopes)
        self.assertEqual(len(revoked_scopes), 2)

    async def test_vk_upload_photo_retries_on_empty_body(self) -> None:
        class FakeResp:
            def __init__(self, status: int, body: str) -> None:
                self.status = status
                self._body = body

            async def text(self) -> str:
                return self._body

            async def __aenter__(self) -> FakeResp:
                return self

            async def __aexit__(self, *args: object) -> None:
                return None

        repo = VkApiRepository(token="vk-test", group_id=1)
        fake_session = MagicMock()
        fake_session.closed = False
        repo._session = fake_session

        # Attempt 1: empty body (HTTP 200), Attempt 2: valid upload response
        fake_session.post = MagicMock(
            side_effect=[
                FakeResp(200, ""),
                FakeResp(200, '{"photo": "p1", "server": 42, "hash": "abc"}'),
            ]
        )
        repo.api_call = AsyncMock(
            side_effect=[
                {"response": {"upload_url": "https://pu.vk.com/upload1"}},
                {"response": {"upload_url": "https://pu.vk.com/upload2"}},
                {"response": [{"owner_id": -1, "id": 777}]},
            ]
        )
        with patch("tgbot.repositories.vk_api.asyncio.sleep", new=AsyncMock()):
            att = await repo.upload_photo(b"img-bytes", 2000000001, retry_count=2)
        self.assertEqual(att, "photo-1_777")
        self.assertEqual(fake_session.post.call_count, 2)
        self.assertEqual(repo.api_call.await_count, 3)

        # All attempts fail with empty body -> returns "" cleanly
        fake_session.post = MagicMock(
            side_effect=[
                FakeResp(502, ""),
                FakeResp(200, ""),
            ]
        )
        repo.api_call = AsyncMock(
            side_effect=[
                {"response": {"upload_url": "https://pu.vk.com/u1"}},
                {"response": {"upload_url": "https://pu.vk.com/u2"}},
            ]
        )
        with patch("tgbot.repositories.vk_api.asyncio.sleep", new=AsyncMock()):
            att_fail = await repo.upload_photo(b"img-bytes", 2000000001, retry_count=1)
        self.assertEqual(att_fail, "")

    async def test_bridge_adds_notice_when_photo_upload_fails(self) -> None:
        await self.context.refresh()
        self.vk_api.upload_photo_result = ""
        bridge = BridgeService(
            backend_api=self.backend_api,
            vk_api=self.vk_api,
            context_service=self.context,
            vk_group_id=555000,
            media_fetch_delay=0.0,
            text_fetch_delay=0.0,
        )
        bot = MagicMock(spec=Bot)
        msg = SimpleNamespace(
            message_id=901,
            bot=bot,
            chat=SimpleNamespace(id=-100111),
            from_user=SimpleNamespace(
                id=101,
                first_name="Иван",
                last_name="",
                full_name="Иван",
                username="ivan",
            ),
            sender_chat=None,
            photo=[SimpleNamespace(file_id="ph1")],
            document=None,
            audio=None,
            voice=None,
            video=None,
            sticker=None,
            video_note=None,
            caption="Подпись",
            text=None,
            media_group_id=None,
            reply_to_message=None,
            forward_origin=None,
        )
        with patch(
            "tgbot.services.bridge_service.safe_download_tg_file",
            new=AsyncMock(return_value=b"jpeg-bytes"),
        ):
            await bridge.forward_tg_batch_to_vk([msg], 2000000001)

        self.assertEqual(len(self.vk_api.sent_messages), 1)
        sent_text, sent_peer, sent_att = self.vk_api.sent_messages[0]
        self.assertEqual(sent_peer, 2000000001)
        self.assertEqual(sent_att, "")
        self.assertIn("Не удалось загрузить фото из Telegram", sent_text)
        self.assertIn("Подпись", sent_text)


if __name__ == "__main__":
    unittest.main()

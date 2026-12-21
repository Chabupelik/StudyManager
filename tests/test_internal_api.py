from __future__ import annotations

import datetime as dt
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

from fastapi import HTTPException
from fastapi.testclient import TestClient

from app.api.dependencies import require_internal_network, verify_internal_secret
from app.core.config import Settings
from app.main import app as fastapi_app
from app.models.override import Override
from app.models.schedule_new import Lesson
from app.schemas.internal import BotContextResponse
from app.services.duty_service import DutyService
from app.services.internal_service import InternalService, get_internal_service
from app.services.stats_service import StatsService, compute_inactive_month_days
from app.services.user_service import AuthUser


class InternalApiAndStatsTests(unittest.IsolatedAsyncioTestCase):
    def test_compute_inactive_month_days_respects_flags_and_overrides(self) -> None:
        # 2026-12-01 is Tuesday (weekday=1), 2026-12-02 is Wednesday (weekday=2)
        base_lessons = [
            (
                Lesson(
                    schedule_id=1,
                    lesson_number=1,
                    name="Математика",
                    start_time=dt.time(8, 30),
                    end_time=dt.time(10, 0),
                    is_homeroom=0,
                    is_hidden=0,
                ),
                1,  # Tuesday
            ),
            (
                Lesson(
                    schedule_id=2,
                    lesson_number=1,
                    name="Классный час",
                    start_time=dt.time(8, 30),
                    end_time=dt.time(9, 30),
                    is_homeroom=1,
                    is_hidden=0,
                ),
                2,  # Wednesday - only homeroom -> inactive!
            ),
            (
                Lesson(
                    schedule_id=3,
                    lesson_number=1,
                    name="Скрытая пара",
                    start_time=dt.time(8, 30),
                    end_time=dt.time(10, 0),
                    is_homeroom=0,
                    is_hidden=1,
                ),
                3,  # Thursday - only hidden -> inactive!
            ),
        ]
        overrides = [
            # Cancel 2026-12-01 (Tuesday) -> becomes inactive (grey)
            Override(group_id=1, date="2026-12-01", time="08:30", is_canceled=1),
            # Add extra pair on 2026-12-05 (Saturday, weekday=5) -> becomes active!
            Override(
                group_id=1,
                date="2026-12-05",
                time="10:15",
                new_name="Доп. пара",
                is_canceled=0,
            ),
        ]

        grey_days = compute_inactive_month_days(overrides, base_lessons, 2026, 12)
        self.assertIn(1, grey_days)  # canceled Tuesday
        self.assertIn(2, grey_days)  # homeroom-only Wednesday
        self.assertIn(3, grey_days)  # hidden-only Thursday
        self.assertNotIn(5, grey_days)  # added extra Saturday
        self.assertNotIn(8, grey_days)  # normal Tuesday

    def test_verify_internal_secret(self) -> None:
        with patch(
            "app.api.dependencies.get_settings",
            return_value=Settings(internal_secret="top-secret"),
        ):
            verify_internal_secret("top-secret")
            with self.assertRaises(HTTPException) as ctx:
                verify_internal_secret("wrong")
            self.assertEqual(ctx.exception.status_code, 403)

    def test_require_internal_network_and_quiet_logs(self) -> None:
        # Allowed: local / private Docker IP without proxy headers
        local_req = SimpleNamespace(headers={}, client=SimpleNamespace(host="172.30.0.1"))
        require_internal_network(local_req)  # type: ignore[arg-type]

        # Blocked (404): Cloudflare header, public X-Real-IP, spoofed X-Forwarded-For, public peer
        blocked_requests = [
            SimpleNamespace(
                headers={"cf-connecting-ip": "1.2.3.4"},
                client=SimpleNamespace(host="172.30.0.1"),
            ),
            SimpleNamespace(
                headers={"x-real-ip": "8.8.8.8"},
                client=SimpleNamespace(host="172.30.0.1"),
            ),
            SimpleNamespace(
                headers={"x-forwarded-for": "127.0.0.1, 8.8.8.8"},
                client=SimpleNamespace(host="172.30.0.1"),
            ),
            SimpleNamespace(
                headers={},
                client=SimpleNamespace(host="8.8.8.8"),
            ),
        ]
        for req in blocked_requests:
            with self.assertRaises(HTTPException) as ctx:
                require_internal_network(req)  # type: ignore[arg-type]
            self.assertEqual(ctx.exception.status_code, 404)

        client = TestClient(fastapi_app)
        with self.assertLogs("studymanager_api", level="INFO") as logs:
            # /health internal -> 200 (quiet)
            r_health = client.get("/health")
            self.assertEqual(r_health.status_code, 200)

            # /health external -> 404 (logged)
            r_ext_health = client.get("/health", headers={"X-Forwarded-For": "8.8.8.8"})
            self.assertEqual(r_ext_health.status_code, 404)

            # /ready external -> 404 (logged)
            r_ext_ready = client.get("/ready", headers={"CF-Connecting-IP": "1.2.3.4"})
            self.assertEqual(r_ext_ready.status_code, 404)

        log_output = "\n".join(logs.output)
        self.assertNotIn('"GET /health" 200', log_output)
        self.assertIn('"GET /health" 404', log_output)
        self.assertIn('"GET /ready" 404', log_output)

        # /internal/bot/context 200 is quiet; 403 is still logged
        fake_internal_svc = MagicMock()
        fake_internal_svc.get_bot_context = AsyncMock(
            return_value=BotContextResponse(
                groups=[],
                tg_names={},
                vk_names={},
                superadmin_tg_ids=[],
                group_admin_tg_ids={},
            )
        )
        fastapi_app.dependency_overrides[get_internal_service] = lambda: fake_internal_svc
        try:
            with (
                patch(
                    "app.api.dependencies.get_settings",
                    return_value=Settings(internal_secret="sec"),
                ),
                self.assertLogs("studymanager_api", level="INFO") as ctx_logs,
            ):
                ok_ctx = client.get("/internal/bot/context", headers={"X-Internal-Secret": "sec"})
                self.assertEqual(ok_ctx.status_code, 200)

                bad_ctx = client.get("/internal/bot/context", headers={"X-Internal-Secret": "bad"})
                self.assertEqual(bad_ctx.status_code, 403)
        finally:
            fastapi_app.dependency_overrides.pop(get_internal_service, None)

        ctx_log_output = "\n".join(ctx_logs.output)
        self.assertNotIn('"GET /internal/bot/context" 200', ctx_log_output)
        self.assertIn('"GET /internal/bot/context" 403', ctx_log_output)

    async def test_internal_service_permissions_and_filtering(self) -> None:
        session = AsyncMock()
        redis = AsyncMock()
        settings = Settings(developer_id=999)

        group_repo = MagicMock()
        group_repo.get_by_id = AsyncMock(
            return_value=SimpleNamespace(
                id=2, name="37/2", tg_chat_id=-100222, vk_peer_id=2000000002
            )
        )
        group_repo.get_by_tg_chat_id = AsyncMock(
            return_value=SimpleNamespace(
                id=2, name="37/2", tg_chat_id=-100222, vk_peer_id=2000000002
            )
        )
        group_repo.get_all_ordered_by_name = AsyncMock(return_value=[])

        member_repo = MagicMock()
        member_repo.get_members_with_users = AsyncMock(
            return_value=[
                (
                    SimpleNamespace(id=10, full_name="Студент А", vk_user_id=501),
                    SimpleNamespace(role="student"),
                )
            ]
        )

        user_repo = MagicMock()
        user_repo.get_group_students = AsyncMock(
            return_value=[SimpleNamespace(id=10, full_name="Студент А")]
        )

        att_repo = MagicMock()
        # Includes a record for exempt student 99 which must be filtered out
        att_repo.get_stats_for_month = AsyncMock(
            return_value=[
                SimpleNamespace(date="2026-12-08", user_id=10, status=1),
                SimpleNamespace(date="2026-12-08", user_id=99, status=1),
            ]
        )

        ovr_repo = MagicMock()
        ovr_repo.get_for_group = AsyncMock(return_value=[])

        schedule_repo = MagicMock()
        schedule_repo.get_lessons_with_days = AsyncMock(return_value=[])

        bridge_repo = MagicMock()
        bridge_repo.get_links_from = AsyncMock(
            return_value=[SimpleNamespace(tg_msg_id=500, vk_msg_id=12)]
        )

        duty_service = MagicMock()

        svc = InternalService(
            session=session,
            redis=redis,
            settings=settings,
            group_repo=group_repo,
            member_repo=member_repo,
            user_repo=user_repo,
            att_repo=att_repo,
            ovr_repo=ovr_repo,
            schedule_repo=schedule_repo,
            bridge_repo=bridge_repo,
            duty_service=duty_service,
        )

        # Headman of group 1 CANNOT fetch report for group 2
        with patch(
            "app.services.internal_service.get_user_permissions",
            return_value={
                "is_superadmin": False,
                "groups": {"1": "headman"},
                "full_name": "H1",
            },
        ):
            with self.assertRaises(HTTPException) as ctx:
                await svc.get_attendance_report(2026, 12, tg_user_id=101, group_id=2)
            self.assertEqual(ctx.exception.status_code, 403)

        # Headman of group 2 CAN fetch report for group 2, and exempt student 99 is excluded
        with patch(
            "app.services.internal_service.get_user_permissions",
            return_value={
                "is_superadmin": False,
                "groups": {"2": "headman"},
                "full_name": "H2",
            },
        ):
            report = await svc.get_attendance_report(2026, 12, tg_user_id=202, group_id=2)
            self.assertEqual(report.group_id, 2)
            self.assertEqual(len(report.records), 1)
            self.assertEqual(report.records[0].user_id, 10)
            ovr_repo.get_for_group.assert_awaited_with(2)

            vk_users = await svc.get_vk_names_users(tg_user_id=202, tg_chat_id=-100222)
            self.assertEqual(vk_users.scope_name, "37/2")
            self.assertEqual(len(vk_users.users), 1)

    async def test_duty_service_undo_checks_permissions_before_delete(self) -> None:
        session = AsyncMock()
        duty_repo = MagicMock()
        duty_repo.get_undo_data = AsyncMock(
            return_value=[{"id": 10, "group_id": 2, "date": "2026-12-01"}]
        )
        duty_repo.delete_undo = AsyncMock(return_value=True)
        duty_repo.restore = AsyncMock()

        user_repo = MagicMock()
        user_repo.get_by_ids = AsyncMock(
            return_value=[SimpleNamespace(id=10, full_name="Студент А")]
        )
        group_repo = MagicMock()
        group_repo.get_by_id = AsyncMock(return_value=SimpleNamespace(id=2, vk_peer_id=2000000002))
        audit_repo = MagicMock()
        audit_repo.log_action = AsyncMock(return_value=None)

        duty_svc = DutyService(
            session=session,
            duty_repo=duty_repo,
            att_repo=MagicMock(),
            ovr_repo=MagicMock(),
            user_repo=user_repo,
            group_repo=group_repo,
            audit_repo=audit_repo,
            settings=Settings(developer_id=999),
        )

        # Student or admin of group 1 gets 403 and WebUndo is NOT deleted
        user_group1 = AuthUser(id=101, full_name="Admin 1", groups_roles={"1": "headman"})
        with self.assertRaises(HTTPException) as ctx:
            await duty_svc.undo_duties("u1", user_group1)
        self.assertEqual(ctx.exception.status_code, 403)
        duty_repo.delete_undo.assert_not_awaited()

        # Admin of group 2 succeeds and broadcasts WS updates
        user_group2 = AuthUser(id=202, full_name="Admin 2", groups_roles={"2": "headman"})
        with (
            patch(
                "app.services.duty_service.WebSocketService.broadcast_duties",
                new_callable=AsyncMock,
            ) as mock_ws_duties,
            patch(
                "app.services.duty_service.WebSocketService.broadcast_new_log",
                new_callable=AsyncMock,
            ),
        ):
            res = await duty_svc.undo_duties("u1", user_group2)

        self.assertEqual(res["status"], "ok")
        self.assertEqual(res["group_id"], 2)
        self.assertEqual(res["vk_peer_id"], 2000000002)
        duty_repo.delete_undo.assert_awaited_once_with("u1")
        duty_repo.restore.assert_awaited_once_with(2, 10, "2026-12-01")
        mock_ws_duties.assert_awaited_once()

    async def test_stats_service_caps_total_hours_to_today(self) -> None:
        # Base schedule: 1 active lesson every Tuesday (weekday=1), valid from 2026-12-01
        # Plus 1 homeroom lesson on Tuesday (excluded) and 1 hidden lesson on Wednesday (excluded)
        base_lessons = [
            (
                Lesson(
                    schedule_id=1,
                    lesson_number=1,
                    name="Математика",
                    start_time=dt.time(8, 30),
                    end_time=dt.time(10, 0),
                    valid_from=dt.date(2026, 12, 1),
                    is_homeroom=0,
                    is_hidden=0,
                ),
                1,
            ),
            (
                Lesson(
                    schedule_id=2,
                    lesson_number=2,
                    name="Классный час",
                    start_time=dt.time(10, 15),
                    end_time=dt.time(11, 15),
                    valid_from=dt.date(2026, 12, 1),
                    is_homeroom=1,
                    is_hidden=0,
                ),
                1,
            ),
            (
                Lesson(
                    schedule_id=3,
                    lesson_number=1,
                    name="Скрытая пара",
                    start_time=dt.time(8, 30),
                    end_time=dt.time(10, 0),
                    valid_from=dt.date(2026, 12, 1),
                    is_homeroom=0,
                    is_hidden=1,
                ),
                2,
            ),
        ]
        # Cancel 2026-12-08 (Tuesday), add extra lesson on 2026-12-10 (Thursday)
        overrides = [
            Override(group_id=1, date="2026-12-08", time="08:30", is_canceled=1),
            Override(
                group_id=1,
                date="2026-12-10",
                time="12:00",
                new_name="Доп. пара",
                is_canceled=0,
            ),
        ]

        att_repo = MagicMock()
        att_repo.get_stats_for_period = AsyncMock(return_value=[])
        att_repo.get_stats_for_month = AsyncMock(return_value=[])
        ovr_repo = MagicMock()
        ovr_repo.get_for_group = AsyncMock(return_value=overrides)
        user_repo = MagicMock()
        user_repo.get_group_students = AsyncMock(return_value=[])
        schedule_repo = MagicMock()
        schedule_repo.get_lessons_with_days = AsyncMock(return_value=base_lessons)

        stats_svc = StatsService(
            session=AsyncMock(),
            att_repo=att_repo,
            ovr_repo=ovr_repo,
            user_repo=user_repo,
            schedule_repo=schedule_repo,
            redis=None,
        )
        user = AuthUser(id=202, full_name="Admin", groups_roles={"1": "headman"})

        class FakeDateTime(dt.datetime):
            @classmethod
            def now(cls, tz=None):
                return cls(2026, 12, 15, 12, 0, tzinfo=tz)

        # Up to 2026-12-15:
        # Tuesdays: Dec 1 (active), Dec 8 (canceled), Dec 15 (active) -> 2 * 2 = 4h
        # Extra lesson: Dec 10 -> 2h
        # Total elapsed in Dec and in Fall 2026 semester (valid_from=Dec 1) = 6h
        with patch("app.services.stats_service.datetime", FakeDateTime):
            res_cur = await stats_svc.get_stats("2026", "12", user, group_id=1)
            self.assertEqual(res_cur["total_month_hours"], 6)
            self.assertEqual(res_cur["total_semester_hours"], 6)

            # Future semester (Jan-Aug 2027) -> 0h elapsed
            res_future = await stats_svc.get_stats("2027", "02", user, group_id=1)
            self.assertEqual(res_future["total_month_hours"], 0)
            self.assertEqual(res_future["total_semester_hours"], 0)


if __name__ == "__main__":
    unittest.main()

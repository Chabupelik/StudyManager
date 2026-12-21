from __future__ import annotations

import unittest
from unittest.mock import AsyncMock, MagicMock, patch

from fastapi import BackgroundTasks, HTTPException
from fastapi.testclient import TestClient

from app.api.dependencies import get_current_user
from app.main import app as fastapi_app
from app.models.override import Override
from app.models.schedule_new import Lesson, Schedule
from app.schemas.schedule import (
    BaseLessonCreateRequest,
    BaseLessonUpdateRequest,
    OverrideUpdateRequest,
)
from app.services.schedule_service import (
    ScheduleService,
    build_schedule,
    get_schedule_service,
)
from app.services.user_service import AuthUser


class ScheduleOverridesTests(unittest.IsolatedAsyncioTestCase):
    def _admin_user(self, group_id: int = 1) -> AuthUser:
        return AuthUser(
            id=100,
            full_name="Админ Тестовый",
            groups_roles={str(group_id): "headman"},
        )

    def _make_service(
        self,
    ) -> tuple[ScheduleService, AsyncMock, MagicMock, MagicMock]:
        session = AsyncMock()
        schedule_repo = MagicMock()
        att_repo = MagicMock()
        att_repo.delete_for_lesson = AsyncMock()
        att_repo.move_lesson_time = AsyncMock()
        ovr_repo = MagicMock()
        ovr_repo.get_for_date = AsyncMock(return_value=[])
        ovr_repo.get_one = AsyncMock(return_value=None)
        ovr_repo.upsert = AsyncMock()
        ovr_repo.delete_for_slot = AsyncMock(return_value=True)
        svc = ScheduleService(
            session=session,
            schedule_repo=schedule_repo,
            att_repo=att_repo,
            ovr_repo=ovr_repo,
            redis=None,
        )
        return svc, session, att_repo, ovr_repo

    async def test_build_schedule_classroom_and_is_custom(self) -> None:
        base_lessons = [
            {
                "time": "08:30",
                "name": "Математика",
                "teacher": "Иванов И.И.",
                "classroom": "101",
                "is_homeroom": False,
                "is_hidden": False,
            },
            {
                "time": "10:15",
                "name": "Физика",
                "teacher": "Петров П.П.",
                "classroom": "202",
                "is_homeroom": False,
                "is_hidden": False,
            },
            {
                "time": "12:00",
                "name": "История",
                "teacher": "Сидоров С.С.",
                "classroom": "303",
                "is_homeroom": False,
                "is_hidden": False,
            },
        ]
        overrides = [
            # Base lesson 08:30 with name change only -> inherits classroom "101"
            Override(
                group_id=1,
                date="2026-12-07",
                time="08:30",
                new_name="Алгебра",
                new_teacher=None,
                new_classroom=None,
                is_canceled=0,
            ),
            # Base lesson 10:15 with overridden classroom "305"
            Override(
                group_id=1,
                date="2026-12-07",
                time="10:15",
                new_name="Физика",
                new_teacher="Петров П.П.",
                new_classroom="305",
                is_canceled=0,
            ),
            # Base lesson 12:00 with explicitly cleared classroom ""
            Override(
                group_id=1,
                date="2026-12-07",
                time="12:00",
                new_name="История",
                new_teacher="Сидоров С.С.",
                new_classroom="",
                is_canceled=0,
            ),
            # Custom added lesson 15:00 with classroom "410"
            Override(
                group_id=1,
                date="2026-12-07",
                time="15:00",
                new_name="Доп. практика",
                new_teacher="Смирнова Л.Н.",
                new_classroom="410",
                is_canceled=0,
            ),
        ]

        with patch(
            "app.services.schedule_service.get_base_lessons_for_date",
            new=AsyncMock(return_value=base_lessons),
        ):
            lessons = await build_schedule(
                AsyncMock(),
                group_id=1,
                date_str="2026-12-07",
                overrides=overrides,
                absent_counts={},
            )

        by_time = {l["time"]: l for l in lessons}
        self.assertEqual(by_time["08:30"]["classroom"], "101")
        self.assertFalse(by_time["08:30"]["is_custom"])
        self.assertEqual(by_time["10:15"]["classroom"], "305")
        self.assertFalse(by_time["10:15"]["is_custom"])
        self.assertIsNone(by_time["12:00"]["classroom"])
        self.assertFalse(by_time["12:00"]["is_custom"])
        self.assertEqual(by_time["15:00"]["classroom"], "410")
        self.assertTrue(by_time["15:00"]["is_custom"])

    async def test_update_override_classroom_and_cancel_preserves_classroom(
        self,
    ) -> None:
        svc, session, att_repo, ovr_repo = self._make_service()
        user = self._admin_user(1)
        bg = BackgroundTasks()

        req = OverrideUpdateRequest(
            date="2026-12-07",
            time="15:00",
            group_id=1,
            new_name="Практика",
            new_teacher="Смирнова Л.Н.",
            new_classroom=" 412 ",
            is_canceled=0,
        )

        with (
            patch(
                "app.services.stats_service.invalidate_group_stats_cache",
                new=AsyncMock(),
            ) as mock_inv,
            patch(
                "app.services.schedule_service.WebSocketService.broadcast_override",
                new=AsyncMock(),
            ) as mock_ws,
        ):
            res = await svc.update_override(req, user, bg)

        self.assertEqual(res, {"status": "ok"})
        ovr_repo.upsert.assert_awaited_once_with(
            group_id=1,
            date="2026-12-07",
            time="15:00",
            new_name="Практика",
            new_teacher="Смирнова Л.Н.",
            is_canceled=0,
            new_classroom="412",
        )
        session.commit.assert_awaited_once()
        mock_inv.assert_awaited_once_with(None, 1)
        mock_ws.assert_awaited_once_with("2026-12-07")

        # Now cancel without sending new_classroom -> preserves "412"
        ovr_repo.upsert.reset_mock()
        ovr_repo.get_for_date.return_value = [
            Override(
                group_id=1,
                date="2026-12-07",
                time="08:30",
                new_name="Математика",
                new_teacher="Иванов И.И.",
                new_classroom="412",
                is_canceled=0,
            )
        ]
        cancel_req = OverrideUpdateRequest(
            date="2026-12-07",
            time="08:30",
            group_id=1,
            new_name="Математика",
            is_canceled=1,
        )
        with (
            patch(
                "app.services.stats_service.invalidate_group_stats_cache",
                new=AsyncMock(),
            ),
            patch(
                "app.services.schedule_service.WebSocketService.broadcast_override",
                new=AsyncMock(),
            ),
        ):
            await svc.update_override(cancel_req, user, bg)

        ovr_repo.upsert.assert_awaited_once_with(
            group_id=1,
            date="2026-12-07",
            time="08:30",
            new_name="Математика",
            new_teacher="Иванов И.И.",
            is_canceled=1,
            new_classroom="412",
        )
        att_repo.delete_for_lesson.assert_awaited_once_with(1, "2026-12-07", "08:30")

    async def test_move_custom_lesson_migrates_attendance_and_deletes_old_override(
        self,
    ) -> None:
        svc, _, att_repo, ovr_repo = self._make_service()
        user = self._admin_user(1)
        bg = BackgroundTasks()
        ovr_repo.get_for_date.return_value = [
            Override(
                group_id=1,
                date="2026-12-07",
                time="15:00",
                new_name="Практика",
                new_teacher="Смирнова Л.Н.",
                new_classroom="410",
                is_canceled=0,
            )
        ]
        req = OverrideUpdateRequest(
            date="2026-12-07",
            time="15:00",
            new_time="15:30",
            group_id=1,
            new_name="Практика Плюс",
            new_teacher="Смирнова Л.Н.",
            new_classroom="415",
            is_canceled=0,
        )

        with (
            patch(
                "app.services.schedule_service.get_base_lessons_for_date",
                new=AsyncMock(return_value=[]),
            ),
            patch(
                "app.services.stats_service.invalidate_group_stats_cache",
                new=AsyncMock(),
            ),
            patch(
                "app.services.schedule_service.WebSocketService.broadcast_override",
                new=AsyncMock(),
            ),
        ):
            res = await svc.update_override(req, user, bg)

        self.assertEqual(res, {"status": "ok"})
        att_repo.move_lesson_time.assert_awaited_once_with(1, "2026-12-07", "15:00", "15:30")
        ovr_repo.delete_for_slot.assert_awaited_once_with(1, "2026-12-07", "15:00")
        ovr_repo.upsert.assert_awaited_once_with(
            group_id=1,
            date="2026-12-07",
            time="15:30",
            new_name="Практика Плюс",
            new_teacher="Смирнова Л.Н.",
            new_classroom="415",
            is_canceled=0,
        )

    async def test_move_base_lesson_cancels_old_slot_after_migrating_attendance(
        self,
    ) -> None:
        svc, _, att_repo, ovr_repo = self._make_service()
        user = self._admin_user(1)
        bg = BackgroundTasks()
        call_order: list[str] = []

        async def record_move(*args: object, **kwargs: object) -> None:
            call_order.append("move_attendance")

        async def record_upsert(*args: object, **kwargs: object) -> None:
            call_order.append(f"upsert:{kwargs.get('time')}:{kwargs.get('is_canceled')}")

        att_repo.move_lesson_time = AsyncMock(side_effect=record_move)
        ovr_repo.upsert = AsyncMock(side_effect=record_upsert)

        base_lessons = [
            {
                "time": "08:30",
                "name": "Математика",
                "teacher": "Иванов И.И.",
                "classroom": "101",
                "is_homeroom": False,
                "is_hidden": False,
            }
        ]
        req = OverrideUpdateRequest(
            date="2026-12-07",
            time="08:30",
            new_time="09:00",
            group_id=1,
            is_canceled=0,
        )

        with (
            patch(
                "app.services.schedule_service.get_base_lessons_for_date",
                new=AsyncMock(return_value=base_lessons),
            ),
            patch(
                "app.services.stats_service.invalidate_group_stats_cache",
                new=AsyncMock(),
            ),
            patch(
                "app.services.schedule_service.WebSocketService.broadcast_override",
                new=AsyncMock(),
            ),
        ):
            await svc.update_override(req, user, bg)

        self.assertEqual(
            call_order,
            ["move_attendance", "upsert:08:30:1", "upsert:09:00:0"],
        )
        att_repo.delete_for_lesson.assert_not_awaited()
        second_upsert_kwargs = ovr_repo.upsert.await_args_list[1].kwargs
        self.assertEqual(second_upsert_kwargs["new_name"], "Математика")
        self.assertEqual(second_upsert_kwargs["new_teacher"], "Иванов И.И.")
        self.assertEqual(second_upsert_kwargs["new_classroom"], "101")

    async def test_move_onto_occupied_slot_raises_409(self) -> None:
        svc, _, _, _ = self._make_service()
        user = self._admin_user(1)
        bg = BackgroundTasks()
        base_lessons = [
            {
                "time": "08:30",
                "name": "Математика",
                "teacher": "Иванов И.И.",
                "classroom": "101",
                "is_homeroom": False,
                "is_hidden": False,
            },
            {
                "time": "10:15",
                "name": "Физика",
                "teacher": "Петров П.П.",
                "classroom": "202",
                "is_homeroom": False,
                "is_hidden": False,
            },
        ]
        req = OverrideUpdateRequest(
            date="2026-12-07",
            time="08:30",
            new_time="10:15",
            group_id=1,
            is_canceled=0,
        )

        with patch(
            "app.services.schedule_service.get_base_lessons_for_date",
            new=AsyncMock(return_value=base_lessons),
        ):
            with self.assertRaises(HTTPException) as ctx:
                await svc.update_override(req, user, bg)
            self.assertEqual(ctx.exception.status_code, 409)

    async def test_delete_override_custom_base_and_missing(self) -> None:
        svc, session, att_repo, ovr_repo = self._make_service()
        user = self._admin_user(1)
        bg = BackgroundTasks()

        base_lessons = [
            {
                "time": "08:30",
                "name": "Математика",
                "teacher": "Иванов И.И.",
                "classroom": "101",
                "is_homeroom": False,
                "is_hidden": False,
            }
        ]
        ovr_repo.get_one.return_value = Override(
            group_id=1,
            date="2026-12-07",
            time="15:00",
            new_name="Практика",
            new_teacher="Смирнова Л.Н.",
            new_classroom="410",
            is_canceled=0,
        )

        with (
            patch(
                "app.services.schedule_service.get_base_lessons_for_date",
                new=AsyncMock(return_value=base_lessons),
            ),
            patch(
                "app.services.stats_service.invalidate_group_stats_cache",
                new=AsyncMock(),
            ) as mock_inv,
            patch(
                "app.services.schedule_service.WebSocketService.broadcast_override",
                new=AsyncMock(),
            ) as mock_ws,
        ):
            # Delete custom override -> ok
            res = await svc.delete_override("2026-12-07", "15:00", user, bg, group_id=1)
            self.assertEqual(res, {"status": "ok"})
            ovr_repo.delete_for_slot.assert_awaited_once_with(1, "2026-12-07", "15:00")
            att_repo.delete_for_lesson.assert_awaited_once_with(1, "2026-12-07", "15:00")
            session.commit.assert_awaited_once()
            mock_inv.assert_awaited_once_with(None, 1)
            mock_ws.assert_awaited_once_with("2026-12-07")

            # Attempt to delete base lesson -> 400
            with self.assertRaises(HTTPException) as ctx_base:
                await svc.delete_override("2026-12-07", "08:30", user, bg, group_id=1)
            self.assertEqual(ctx_base.exception.status_code, 400)

            # Delete non-existent custom override -> 404
            ovr_repo.get_one.return_value = None
            with self.assertRaises(HTTPException) as ctx_missing:
                await svc.delete_override("2026-12-07", "16:30", user, bg, group_id=1)
            self.assertEqual(ctx_missing.exception.status_code, 404)

    def test_delete_override_api_route_smoke(self) -> None:
        user = self._admin_user(2)
        fake_svc = MagicMock()
        fake_svc.delete_override = AsyncMock(return_value={"status": "ok"})
        fastapi_app.dependency_overrides[get_current_user] = lambda: user
        fastapi_app.dependency_overrides[get_schedule_service] = lambda: fake_svc
        try:
            client = TestClient(fastapi_app)
            resp = client.delete(
                "/api/override",
                params={"date": "2026-12-07", "time": "15:00", "group_id": 2},
            )
            self.assertEqual(resp.status_code, 200)
            self.assertEqual(resp.json(), {"status": "ok"})
            fake_svc.delete_override.assert_awaited_once()
            call_args = fake_svc.delete_override.await_args
            self.assertEqual(call_args.args[0], "2026-12-07")
            self.assertEqual(call_args.args[1], "15:00")
            self.assertEqual(call_args.args[2], user)
            self.assertEqual(call_args.args[4], 2)
        finally:
            fastapi_app.dependency_overrides.clear()

    async def test_base_lesson_semester_validation_and_persistence(self) -> None:
        import datetime as dt

        from pydantic import ValidationError

        # Valid semester values
        create_ok = BaseLessonCreateRequest(
            name="Математика",
            start_time="08:30",
            end_time="10:00",
            semester=6,
        )
        self.assertEqual(create_ok.semester, 6)

        create_none = BaseLessonCreateRequest(
            name="Математика",
            start_time="08:30",
            end_time="10:00",
            semester=None,
        )
        self.assertIsNone(create_none.semester)

        update_ok = BaseLessonUpdateRequest(semester=1)
        self.assertEqual(update_ok.semester, 1)

        # Out-of-range semester rejected
        for bad_sem in (0, 13):
            with self.assertRaises(ValidationError):
                BaseLessonCreateRequest(
                    name="Математика",
                    start_time="08:30",
                    end_time="10:00",
                    semester=bad_sem,
                )
            with self.assertRaises(ValidationError):
                BaseLessonUpdateRequest(semester=bad_sem)

        # Service passes semester on create and returns it in get_base_schedule
        session = AsyncMock()
        schedule_repo = MagicMock()
        schedule_repo.get_or_create_schedule = AsyncMock(
            return_value=Schedule(id=10, group_id=1, day_of_week=1)
        )
        created_lesson = Lesson(
            id=77,
            schedule_id=10,
            lesson_number=1,
            name="Математика",
            start_time=dt.time(8, 30),
            end_time=dt.time(10, 0),
            semester=6,
            is_homeroom=0,
            is_hidden=0,
        )
        schedule_repo.create_lesson = AsyncMock(return_value=created_lesson)
        schedule_repo.get_base_lessons_with_schedules = AsyncMock(
            return_value=([Schedule(id=10, group_id=1, day_of_week=1)], [created_lesson])
        )
        svc = ScheduleService(
            session=session,
            schedule_repo=schedule_repo,
            att_repo=MagicMock(),
            ovr_repo=MagicMock(),
            redis=None,
        )
        user = self._admin_user(1)

        res = await svc.create_base_lesson(1, 1, create_ok, user)
        self.assertEqual(res, {"status": "ok", "id": 77})
        self.assertEqual(schedule_repo.create_lesson.await_args.kwargs["semester"], 6)

        base = await svc.get_base_schedule(1, user)
        tuesday = next(d for d in base if d.day_of_week == 1)
        self.assertEqual(len(tuesday.lessons), 1)
        self.assertEqual(tuesday.lessons[0].semester, 6)


if __name__ == "__main__":
    unittest.main()

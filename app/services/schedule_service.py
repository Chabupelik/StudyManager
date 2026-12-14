from __future__ import annotations

import json
import logging
from datetime import datetime, timedelta
from typing import Annotated
from zoneinfo import ZoneInfo

from fastapi import BackgroundTasks, Depends, HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.database import DbSession, async_session_maker
from app.db.redis_client import RedisClient
from app.models.override import Override
from app.models.schedule_new import Lesson
from app.repositories.attendance_repo import AttendanceRepository
from app.repositories.override_repo import OverrideRepository
from app.repositories.schedule_repo import ScheduleRepository
from app.schemas.schedule import (
    BaseLessonCreateRequest,
    BaseLessonUpdateRequest,
    OverrideUpdateRequest,
    ScheduleResponse,
)
from app.services.audit_service import log_action
from app.services.user_service import AuthUser, get_display_name
from app.services.websocket_service import WebSocketService

logger = logging.getLogger(__name__)

MSK = ZoneInfo("Europe/Moscow")
LESSON_DURATION_MINUTES = 90


def _parse_date(date: str) -> datetime:
    try:
        return datetime.strptime(date, "%Y-%m-%d")
    except ValueError:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Invalid date format: {date!r}",
        )


def _parse_time(time_str: str) -> str:
    try:
        return datetime.strptime(time_str, "%H:%M").strftime("%H:%M")
    except ValueError:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Invalid time format: {time_str!r}",
        )


async def _log_schedule_action(
    admin_name: str, action_type: str, details: str, user_id: int
) -> None:
    async with async_session_maker() as session:
        await log_action(session, admin_name, action_type, details, user_id=user_id)


async def get_base_times_for_date(
    session: AsyncSession, group_id: int, date_str: str
) -> set[str]:
    return await ScheduleRepository(session).get_base_times_for_date(group_id, date_str)


async def get_base_lessons_for_date(
    session: AsyncSession, group_id: int, date_str: str
) -> list[dict]:
    lessons = await ScheduleRepository(session).get_base_lessons_for_date(
        group_id, date_str
    )
    return [
        {
            "time": l.start_time.strftime("%H:%M"),
            "name": l.name,
            "teacher": l.teacher,
            "classroom": l.classroom,
            "is_homeroom": bool(l.is_homeroom),
            "is_hidden": bool(l.is_hidden),
        }
        for l in lessons
    ]


def compute_active_times(base_times: set[str], overrides: list[Override]) -> set[str]:
    canceled = {o.time for o in overrides if o.is_canceled}
    added = {
        o.time for o in overrides if not o.is_canceled and o.time not in base_times
    }
    return (base_times - canceled) | added


def compute_lesson_number(
    time_str: str,
    is_homeroom: bool,
    homeroom_times: list[str],
) -> int | None:
    if is_homeroom:
        return None
    try:
        h, m = map(int, time_str.split(":"))
        t = h * 60 + m
    except ValueError:
        return None

    homerooms_before = sum(
        1
        for hr_t in homeroom_times
        if int(hr_t.split(":")[0]) * 60 + int(hr_t.split(":")[1]) < t
    )
    effective_t = t - 60 * homerooms_before
    if effective_t < 440:  # before ~07:20
        return None
    return max(1, round((effective_t - 480) / 95) + 1)


async def build_schedule(
    session: AsyncSession,
    group_id: int,
    date_str: str,
    overrides: list[Override],
    absent_counts: dict[str, int],
    current_time_str: str | None = None,
) -> list[dict]:
    base_lessons = await get_base_lessons_for_date(session, group_id, date_str)
    override_map: dict[str, Override] = {o.time: o for o in overrides}

    canceled_times = {o.time for o in overrides if o.is_canceled}
    homeroom_times = [
        l["time"]
        for l in base_lessons
        if l.get("is_homeroom") and l["time"] not in canceled_times
    ]

    temp: list[dict] = []
    processed_times: set[str] = set()

    for lesson in base_lessons:
        t = lesson["time"]
        processed_times.add(t)
        if lesson.get("is_hidden"):
            continue
        ovr = override_map.get(t)
        effective_name = ovr.new_name if ovr and ovr.new_name else lesson["name"]
        if ovr is not None and ovr.new_classroom is not None:
            effective_classroom = ovr.new_classroom.strip() or None
        else:
            effective_classroom = lesson.get("classroom")
        is_hr = bool(lesson.get("is_homeroom"))
        temp.append(
            {
                "time": t,
                "name": effective_name,
                "teacher": (
                    ovr.new_teacher
                    if ovr and ovr.new_teacher
                    else lesson.get("teacher") or "Не назначен"
                ),
                "classroom": effective_classroom,
                "canceled": bool(ovr and ovr.is_canceled),
                "absent_count": absent_counts.get(t, 0),
                "is_homeroom": is_hr,
                "is_custom": False,
            }
        )

    for t, ovr in override_map.items():
        if t not in processed_times:
            effective_name = ovr.new_name or "Без названия"
            effective_classroom = (
                ovr.new_classroom.strip() or None
                if ovr.new_classroom is not None
                else None
            )
            temp.append(
                {
                    "time": t,
                    "name": effective_name,
                    "teacher": ovr.new_teacher or "Не назначен",
                    "classroom": effective_classroom,
                    "canceled": bool(ovr.is_canceled),
                    "absent_count": absent_counts.get(t, 0),
                    "is_homeroom": False,
                    "is_custom": True,
                }
            )

    temp.sort(key=lambda x: x["time"].zfill(5))

    current_id: str | None = None
    if current_time_str:
        for lesson in temp:
            if lesson["canceled"]:
                continue
            t = lesson["time"]
            try:
                start_h, start_m = map(int, t.split(":"))
                end_t = (
                    datetime(1, 1, 1, start_h, start_m)
                    + timedelta(minutes=LESSON_DURATION_MINUTES)
                ).strftime("%H:%M")
                if t <= current_time_str < end_t:
                    current_id = t
                    break
            except ValueError:
                continue

    for lesson in temp:
        lesson["is_current"] = lesson["time"] == current_id
        lesson["lesson_number"] = compute_lesson_number(
            lesson["time"], lesson["is_homeroom"], homeroom_times
        )

    return temp


async def get_subject_at(
    session: AsyncSession,
    group_id: int,
    date_str: str,
    time_str: str,
    weekday: int,
    override_map: dict[tuple[str, str], dict],
) -> tuple[str | None, str | None]:
    ovr = override_map.get((date_str, time_str))
    if ovr and ovr["canceled"]:
        return None, None

    date_obj = datetime.strptime(date_str, "%Y-%m-%d").date()
    repo = ScheduleRepository(session)

    if ovr and ovr["name"]:
        teacher = await repo.get_teacher_for_lesson_name(group_id, ovr["name"])
        return ovr["name"], teacher or "Замена"

    time_obj = datetime.strptime(time_str, "%H:%M").time()
    match = await repo.get_lesson_at_time(group_id, weekday, time_obj, date_obj)
    if match:
        return match.name, match.teacher
    return None, None


class ScheduleService:
    def __init__(
        self,
        session: AsyncSession,
        schedule_repo: ScheduleRepository,
        att_repo: AttendanceRepository,
        ovr_repo: OverrideRepository,
        redis: RedisClient | None = None,
    ) -> None:
        self.session = session
        self.schedule_repo = schedule_repo
        self.att_repo = att_repo
        self.ovr_repo = ovr_repo
        self.redis = redis

    async def _invalidate_base_schedule(self, group_id: int) -> None:
        if self.redis is not None:
            try:
                await self.redis.delete(f"cache:schedule:base:{group_id}")
                await self.redis.delete(f"cache:groups_schedule:full:{group_id}")
            except Exception as e:
                logger.warning(
                    "Redis invalidate base schedule failed for %s: %s", group_id, e
                )

    async def _invalidate_stats_cache(self, group_id: int) -> None:
        from app.services.stats_service import invalidate_group_stats_cache

        await invalidate_group_stats_cache(self.redis, group_id)

    def _resolve_target_group_id(
        self, group_id: int | None, current_user: AuthUser
    ) -> int:
        if not current_user.groups_roles and not current_user.is_superadmin:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN, detail="Forbidden"
            )
        return (
            group_id
            if group_id
            else (
                int(next(iter(current_user.groups_roles.keys())))
                if current_user.groups_roles
                else 1
            )
        )

    def _check_can_view(self, group_id: int, user: AuthUser) -> None:
        if not user.is_superadmin and str(group_id) not in user.groups_roles:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN, detail="Forbidden"
            )

    def _check_can_manage(self, group_id: int, user: AuthUser) -> None:
        if not user.is_admin(group_id):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN, detail="Forbidden"
            )

    async def get_schedule(
        self,
        date: str,
        current_user: AuthUser,
        group_id: int | None = None,
    ) -> ScheduleResponse:
        _parse_date(date)
        now = datetime.now(MSK)
        current_date_str = now.strftime("%Y-%m-%d")
        current_time_str = now.strftime("%H:%M") if date == current_date_str else None

        if not current_user.groups_roles and not current_user.is_superadmin:
            return ScheduleResponse(date=date, lessons=[])

        target_group_id = (
            group_id
            if group_id
            else (
                int(next(iter(current_user.groups_roles.keys())))
                if current_user.groups_roles
                else 1
            )
        )

        self._check_can_view(target_group_id, current_user)

        overrides = await self.ovr_repo.get_for_date(target_group_id, date)
        absent_counts = await self.att_repo.get_absent_count_by_time(
            target_group_id, date
        )

        lessons = await build_schedule(
            self.session,
            target_group_id,
            date,
            overrides,
            absent_counts,
            current_time_str,
        )
        return ScheduleResponse(date=date, lessons=lessons)

    async def update_override(
        self,
        data: OverrideUpdateRequest,
        current_user: AuthUser,
        background_tasks: BackgroundTasks,
    ) -> dict:
        target_group_id = self._resolve_target_group_id(data.group_id, current_user)
        self._check_can_manage(target_group_id, current_user)

        overrides = await self.ovr_repo.get_for_date(target_group_id, data.date)
        override_map = {o.time: o for o in overrides}

        target_time = data.new_time or data.time
        is_moving = target_time != data.time

        if not is_moving:
            existing_ovr = override_map.get(data.time)
            if "new_classroom" in data.model_fields_set:
                effective_classroom = (
                    data.new_classroom.strip()
                    if data.new_classroom is not None
                    else None
                )
            else:
                effective_classroom = (
                    existing_ovr.new_classroom if existing_ovr else None
                )

            if "new_teacher" in data.model_fields_set:
                effective_teacher = data.new_teacher
            else:
                effective_teacher = existing_ovr.new_teacher if existing_ovr else None

            await self.ovr_repo.upsert(
                group_id=target_group_id,
                date=data.date,
                time=data.time,
                new_name=data.new_name,
                new_teacher=effective_teacher,
                is_canceled=data.is_canceled,
                new_classroom=effective_classroom,
            )

            if data.is_canceled == 1:
                await self.att_repo.delete_for_lesson(
                    target_group_id, data.date, data.time
                )

            action = "Отмена пары" if data.is_canceled else "Замена пары"
            details = f"{data.date} {data.time} → {data.new_name}"
        else:
            base_lessons = await get_base_lessons_for_date(
                self.session, target_group_id, data.date
            )
            base_map = {l["time"]: l for l in base_lessons}

            if target_time in base_map:
                if base_map[target_time].get("is_hidden"):
                    raise HTTPException(
                        status_code=status.HTTP_409_CONFLICT,
                        detail="На это время уже есть скрытая пара в базовом расписании",
                    )
                target_ovr = override_map.get(target_time)
                if target_ovr is None or not target_ovr.is_canceled:
                    raise HTTPException(
                        status_code=status.HTTP_409_CONFLICT,
                        detail="На это время уже запланирована другая пара",
                    )
            elif (
                target_time in override_map
                and not override_map[target_time].is_canceled
            ):
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail="На это время уже запланирована другая пара",
                )

            old_ovr = override_map.get(data.time)
            old_base = base_map.get(data.time)

            effective_name = (
                data.new_name
                if data.new_name
                else (
                    old_ovr.new_name
                    if old_ovr and old_ovr.new_name
                    else (old_base["name"] if old_base else None)
                )
            )
            effective_teacher = (
                data.new_teacher
                if "new_teacher" in data.model_fields_set
                else (
                    old_ovr.new_teacher
                    if old_ovr
                    else (old_base["teacher"] if old_base else None)
                )
            )
            if "new_classroom" in data.model_fields_set:
                effective_classroom = (
                    data.new_classroom.strip()
                    if data.new_classroom is not None
                    else None
                )
            elif old_ovr is not None and old_ovr.new_classroom is not None:
                effective_classroom = old_ovr.new_classroom
            elif old_base is not None:
                effective_classroom = old_base.get("classroom")
            else:
                effective_classroom = None

            if data.is_canceled == 1:
                await self.att_repo.delete_for_lesson(
                    target_group_id, data.date, data.time
                )
                await self.att_repo.delete_for_lesson(
                    target_group_id, data.date, target_time
                )
            else:
                await self.att_repo.move_lesson_time(
                    target_group_id, data.date, data.time, target_time
                )

            if data.time in base_map and not base_map[data.time].get("is_hidden"):
                await self.ovr_repo.upsert(
                    group_id=target_group_id,
                    date=data.date,
                    time=data.time,
                    new_name=None,
                    new_teacher=None,
                    new_classroom=None,
                    is_canceled=1,
                )
            else:
                await self.ovr_repo.delete_for_slot(
                    target_group_id, data.date, data.time
                )

            await self.ovr_repo.upsert(
                group_id=target_group_id,
                date=data.date,
                time=target_time,
                new_name=effective_name,
                new_teacher=effective_teacher,
                new_classroom=effective_classroom,
                is_canceled=data.is_canceled,
            )

            action = "Перенос пары"
            details = f"{data.date} {data.time} → {target_time} ({effective_name})"

        await self.session.commit()
        await self._invalidate_stats_cache(target_group_id)
        await WebSocketService.broadcast_override(data.date)

        admin_name = get_display_name(current_user)
        background_tasks.add_task(
            _log_schedule_action,
            admin_name,
            action,
            details,
            current_user.id,
        )
        return {"status": "ok"}

    async def delete_override(
        self,
        date: str,
        time: str,
        current_user: AuthUser,
        background_tasks: BackgroundTasks,
        group_id: int | None = None,
    ) -> dict:
        _parse_date(date)
        canonical_time = _parse_time(time)
        target_group_id = self._resolve_target_group_id(group_id, current_user)
        self._check_can_manage(target_group_id, current_user)

        base_lessons = await get_base_lessons_for_date(
            self.session, target_group_id, date
        )
        active_base_times = {l["time"] for l in base_lessons if not l.get("is_hidden")}
        if canonical_time in active_base_times:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Пару из основного расписания нельзя удалить, её можно только отменить",
            )

        existing = await self.ovr_repo.get_one(target_group_id, date, canonical_time)
        if existing is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Override not found",
            )

        await self.ovr_repo.delete_for_slot(target_group_id, date, canonical_time)
        await self.att_repo.delete_for_lesson(target_group_id, date, canonical_time)
        await self.session.commit()
        await self._invalidate_stats_cache(target_group_id)
        await WebSocketService.broadcast_override(date)

        admin_name = get_display_name(current_user)
        background_tasks.add_task(
            _log_schedule_action,
            admin_name,
            "Удаление пары",
            f"{date} {canonical_time} ({existing.new_name or 'Без названия'})",
            current_user.id,
        )
        return {"status": "ok"}

    async def get_base_schedule(
        self,
        group_id: int,
        current_user: AuthUser,
    ) -> list[dict]:
        self._check_can_view(group_id, current_user)

        cache_key = f"cache:schedule:base:{group_id}"
        if self.redis is not None:
            try:
                cached = await self.redis.get(cache_key)
                if cached is not None:
                    return json.loads(cached)
            except Exception as e:
                logger.warning("Redis get base schedule failed for %s: %s", group_id, e)

        schedules, lessons = await self.schedule_repo.get_base_lessons_with_schedules(
            group_id
        )

        sched_to_day = {s.id: s.day_of_week for s in schedules}
        lessons_by_day: dict[int, list[Lesson]] = {d: [] for d in range(0, 7)}
        for l in lessons:
            day = sched_to_day.get(l.schedule_id)
            if day in lessons_by_day:
                lessons_by_day[day].append(l)

        res = []
        for day in range(0, 7):
            day_lessons = lessons_by_day[day]
            day_hr_times = [
                l.start_time.strftime("%H:%M") for l in day_lessons if l.is_homeroom
            ]
            res.append(
                {
                    "group_id": group_id,
                    "day_of_week": day,
                    "lessons": [
                        {
                            "id": l.id,
                            "lesson_number": compute_lesson_number(
                                l.start_time.strftime("%H:%M"),
                                bool(l.is_homeroom),
                                day_hr_times,
                            )
                            or l.lesson_number,
                            "name": l.name,
                            "teacher": l.teacher,
                            "classroom": l.classroom,
                            "start_time": l.start_time.strftime("%H:%M"),
                            "end_time": l.end_time.strftime("%H:%M"),
                            "valid_from": (
                                l.valid_from.strftime("%Y-%m-%d")
                                if l.valid_from
                                else None
                            ),
                            "valid_until": (
                                l.valid_until.strftime("%Y-%m-%d")
                                if l.valid_until
                                else None
                            ),
                            "is_homeroom": l.is_homeroom,
                            "is_hidden": l.is_hidden,
                        }
                        for l in day_lessons
                    ],
                }
            )

        if self.redis is not None:
            try:
                await self.redis.set(cache_key, json.dumps(res), ex=3600)
            except Exception as e:
                logger.warning("Redis set base schedule failed for %s: %s", group_id, e)

        return res

    async def create_base_lesson(
        self,
        group_id: int,
        day_of_week: int,
        body: BaseLessonCreateRequest,
        current_user: AuthUser,
    ) -> dict:
        self._check_can_manage(group_id, current_user)

        schedule = await self.schedule_repo.get_or_create_schedule(
            group_id, day_of_week
        )

        start_time_obj = datetime.strptime(body.start_time, "%H:%M").time()
        end_time_obj = datetime.strptime(body.end_time, "%H:%M").time()
        valid_from_obj = (
            datetime.strptime(body.valid_from, "%Y-%m-%d").date()
            if body.valid_from
            else None
        )
        valid_until_obj = (
            datetime.strptime(body.valid_until, "%Y-%m-%d").date()
            if body.valid_until
            else None
        )

        lesson = await self.schedule_repo.create_lesson(
            schedule_id=schedule.id,
            lesson_number=body.lesson_number,
            name=body.name,
            teacher=body.teacher,
            classroom=body.classroom,
            start_time=start_time_obj,
            end_time=end_time_obj,
            valid_from=valid_from_obj,
            valid_until=valid_until_obj,
            is_homeroom=body.is_homeroom,
            is_hidden=body.is_hidden,
        )
        await self.session.commit()
        await self._invalidate_base_schedule(group_id)
        return {"status": "ok", "id": lesson.id}

    async def update_base_lesson(
        self,
        lesson_id: int,
        body: BaseLessonUpdateRequest,
        current_user: AuthUser,
    ) -> dict:
        lesson = await self.schedule_repo.get_lesson_by_id(lesson_id)
        if not lesson:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Lesson not found",
            )

        schedule = await self.schedule_repo.get_by_id(lesson.schedule_id)
        if not schedule:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Schedule not found",
            )
        self._check_can_manage(schedule.group_id, current_user)

        await self.schedule_repo.update_lesson(
            lesson, body.model_dump(exclude_unset=True)
        )
        await self.session.commit()
        await self._invalidate_base_schedule(schedule.group_id)
        return {"status": "ok"}

    async def delete_base_lesson(
        self,
        lesson_id: int,
        current_user: AuthUser,
    ) -> dict:
        lesson = await self.schedule_repo.get_lesson_by_id(lesson_id)
        if not lesson:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Lesson not found",
            )

        schedule = await self.schedule_repo.get_by_id(lesson.schedule_id)
        if not schedule:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Schedule not found",
            )
        self._check_can_manage(schedule.group_id, current_user)

        await self.schedule_repo.delete_lesson(lesson)
        await self.session.commit()
        await self._invalidate_base_schedule(schedule.group_id)
        return {"status": "ok"}


def get_schedule_service(db: DbSession, redis: RedisClient) -> ScheduleService:
    return ScheduleService(
        session=db,
        schedule_repo=ScheduleRepository(db),
        att_repo=AttendanceRepository(db),
        ovr_repo=OverrideRepository(db),
        redis=redis,
    )


ScheduleSrv = Annotated[ScheduleService, Depends(get_schedule_service)]

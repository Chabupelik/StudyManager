from __future__ import annotations

from typing import Annotated

from fastapi import Depends, HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings, get_settings
from app.db.database import DbSession
from app.db.redis_client import RedisClient
from app.repositories.attendance_repo import AttendanceRepository
from app.repositories.audit_repo import AuditRepository
from app.repositories.duty_repo import DutyRepository
from app.repositories.group_member_repo import GroupMemberRepository
from app.repositories.group_repo import GroupRepository
from app.repositories.message_bridge_repo import MessageBridgeRepository
from app.repositories.override_repo import OverrideRepository
from app.repositories.schedule_repo import ScheduleRepository
from app.repositories.user_repo import UserRepository
from app.schemas.internal import (
    AttendanceReportResponse,
    BotContextResponse,
    BotGroupInfo,
    BridgeLinkItem,
    BridgeLinksListResponse,
    DutyUndoResponse,
    ReportAttendanceItem,
    ReportStudentItem,
    VkNamesUsersResponse,
    VkNameUserItem,
)
from app.services.duty_service import DutyService
from app.services.permissions_service import get_user_permissions
from app.services.stats_service import compute_inactive_month_days
from app.services.user_service import AuthUser


class InternalService:
    def __init__(
        self,
        session: AsyncSession,
        redis: RedisClient,
        settings: Settings,
        group_repo: GroupRepository,
        member_repo: GroupMemberRepository,
        user_repo: UserRepository,
        att_repo: AttendanceRepository,
        ovr_repo: OverrideRepository,
        schedule_repo: ScheduleRepository,
        bridge_repo: MessageBridgeRepository,
        duty_service: DutyService,
    ) -> None:
        self.session = session
        self.redis = redis
        self.settings = settings
        self.group_repo = group_repo
        self.member_repo = member_repo
        self.user_repo = user_repo
        self.att_repo = att_repo
        self.ovr_repo = ovr_repo
        self.schedule_repo = schedule_repo
        self.bridge_repo = bridge_repo
        self.duty_service = duty_service

    async def _resolve_tg_auth_user(self, tg_user_id: int) -> AuthUser:
        permissions = await get_user_permissions(
            tg_user_id, self.session, self.redis, platform="telegram"
        )
        return AuthUser(
            id=tg_user_id,
            full_name=permissions.get("full_name", ""),
            platform="telegram",
            is_superadmin=permissions.get("is_superadmin", False),
            groups_roles=permissions.get("groups", {}),
        )

    async def get_bot_context(self) -> BotContextResponse:
        groups = await self.group_repo.get_all_ordered_by_name()
        users = await self.user_repo.get_all_ordered()
        admin_members = await self.member_repo.get_all_admin_tg_ids()

        tg_names: dict[str, str] = {}
        vk_names: dict[str, str] = {}
        superadmin_tg_ids: set[int] = set()
        if self.settings.developer_id:
            superadmin_tg_ids.add(self.settings.developer_id)

        for u in users:
            if u.tg_user_id:
                tg_names[str(u.tg_user_id)] = u.full_name
                if u.is_superadmin:
                    superadmin_tg_ids.add(u.tg_user_id)
            if u.vk_user_id:
                vk_names[str(u.vk_user_id)] = u.full_name

        group_admin_tg_ids: dict[str, list[int]] = {}
        for gid, tg_id in admin_members:
            key = str(gid)
            if key not in group_admin_tg_ids:
                group_admin_tg_ids[key] = []
            if tg_id not in group_admin_tg_ids[key]:
                group_admin_tg_ids[key].append(tg_id)

        return BotContextResponse(
            groups=[
                BotGroupInfo(
                    id=g.id,
                    name=g.name,
                    tg_chat_id=g.tg_chat_id,
                    vk_peer_id=g.vk_peer_id,
                )
                for g in groups
            ],
            tg_names=tg_names,
            vk_names=vk_names,
            superadmin_tg_ids=sorted(superadmin_tg_ids),
            group_admin_tg_ids=group_admin_tg_ids,
        )

    async def get_attendance_report(
        self,
        year: int,
        month: int,
        tg_user_id: int,
        group_id: int | None = None,
    ) -> AttendanceReportResponse:
        if not (2020 <= year <= 2100 and 1 <= month <= 12):
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Invalid year or month",
            )

        auth_user = await self._resolve_tg_auth_user(tg_user_id)

        target_group = None
        if group_id is not None:
            target_group = await self.group_repo.get_by_id(group_id)
        else:
            admin_group_ids = [
                int(gid)
                for gid in auth_user.groups_roles
                if gid.isdigit() and auth_user.is_admin(int(gid))
            ]
            if admin_group_ids:
                target_group = await self.group_repo.get_by_id(admin_group_ids[0])
            elif auth_user.is_superadmin:
                all_groups = await self.group_repo.get_all_ordered_by_name()
                target_group = all_groups[0] if all_groups else None

        if target_group is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Group not found",
            )

        if not auth_user.is_admin(target_group.id):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Forbidden",
            )

        month_prefix = f"{year}-{month:02d}-"
        students = await self.user_repo.get_group_students(
            target_group.id, exclude_attendance_exempt=True
        )
        month_records = await self.att_repo.get_stats_for_month(
            target_group.id, month_prefix
        )
        overrides = await self.ovr_repo.get_for_group(target_group.id)
        base_lessons = await self.schedule_repo.get_lessons_with_days(target_group.id)
        grey_days = compute_inactive_month_days(overrides, base_lessons, year, month)

        allowed_student_ids = {s.id for s in students}
        records: list[ReportAttendanceItem] = []
        for rec in month_records:
            if (
                rec.user_id is None
                or rec.user_id not in allowed_student_ids
                or rec.status not in (1, 2)
            ):
                continue
            try:
                day_num = int(rec.date.split("-")[2])
            except (IndexError, ValueError):
                continue
            records.append(
                ReportAttendanceItem(
                    day=day_num,
                    user_id=rec.user_id,
                    status=rec.status,
                )
            )

        return AttendanceReportResponse(
            group_id=target_group.id,
            group_name=target_group.name,
            year=year,
            month=month,
            grey_days=grey_days,
            students=[
                ReportStudentItem(id=s.id, full_name=s.full_name) for s in students
            ],
            records=records,
        )

    async def get_vk_names_users(
        self, tg_user_id: int, tg_chat_id: int | None = None
    ) -> VkNamesUsersResponse:
        auth_user = await self._resolve_tg_auth_user(tg_user_id)

        if tg_chat_id is not None and tg_chat_id < 0:
            group = await self.group_repo.get_by_tg_chat_id(tg_chat_id)
            if group is None:
                raise HTTPException(
                    status_code=status.HTTP_404_NOT_FOUND,
                    detail="Group not found for this chat",
                )
            if not auth_user.is_admin(group.id):
                raise HTTPException(
                    status_code=status.HTTP_403_FORBIDDEN,
                    detail="Forbidden",
                )
            members = await self.member_repo.get_members_with_users(group.id)
            users = [u for u, _ in members]
            scope_name = group.name
        else:
            if not auth_user.is_admin():
                raise HTTPException(
                    status_code=status.HTTP_403_FORBIDDEN,
                    detail="Forbidden",
                )
            if auth_user.is_superadmin:
                users = await self.user_repo.get_all_ordered()
                scope_name = "Все группы"
            else:
                admin_group_ids = [
                    int(gid)
                    for gid in auth_user.groups_roles
                    if gid.isdigit() and auth_user.is_admin(int(gid))
                ]
                users = await self.member_repo.get_users_for_groups(admin_group_ids)
                scope_name = "Ваши группы"

        return VkNamesUsersResponse(
            scope_name=scope_name,
            users=[
                VkNameUserItem(
                    id=u.id,
                    full_name=u.full_name,
                    vk_user_id=u.vk_user_id,
                )
                for u in users
            ],
        )

    async def undo_duties(self, undo_id: str, tg_user_id: int) -> DutyUndoResponse:
        auth_user = await self._resolve_tg_auth_user(tg_user_id)
        res = await self.duty_service.undo_duties(undo_id, auth_user)
        return DutyUndoResponse(
            status=res["status"],
            group_id=res["group_id"],
            vk_peer_id=res.get("vk_peer_id"),
        )

    async def save_bridge_links(self, tg_msg_ids: list[int], vk_msg_id: int) -> dict:
        await self.bridge_repo.upsert_links(tg_msg_ids, vk_msg_id)
        await self.session.commit()
        return {"status": "ok"}

    async def get_vk_by_tg(self, tg_msg_id: int) -> BridgeLinkItem:
        vk_msg_id = await self.bridge_repo.get_vk_by_tg(tg_msg_id)
        if vk_msg_id is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Bridge link not found",
            )
        return BridgeLinkItem(tg_msg_id=tg_msg_id, vk_msg_id=vk_msg_id)

    async def get_tg_by_vk(self, vk_msg_id: int) -> BridgeLinkItem:
        tg_msg_id = await self.bridge_repo.get_tg_by_vk(vk_msg_id)
        if tg_msg_id is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Bridge link not found",
            )
        return BridgeLinkItem(tg_msg_id=tg_msg_id, vk_msg_id=vk_msg_id)

    async def get_bridge_links_for_clear(
        self, from_tg_msg_id: int, tg_user_id: int, tg_chat_id: int
    ) -> BridgeLinksListResponse:
        group = await self.group_repo.get_by_tg_chat_id(tg_chat_id)
        if group is None or not group.vk_peer_id:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Bridged group not found for this chat",
            )

        auth_user = await self._resolve_tg_auth_user(tg_user_id)
        if not auth_user.is_admin(group.id):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Forbidden",
            )

        rows = await self.bridge_repo.get_links_from(from_tg_msg_id)
        return BridgeLinksListResponse(
            group_id=group.id,
            vk_peer_id=group.vk_peer_id,
            links=[
                BridgeLinkItem(tg_msg_id=r.tg_msg_id, vk_msg_id=r.vk_msg_id)
                for r in rows
                if r.vk_msg_id is not None
            ],
        )


def get_internal_service(db: DbSession, redis: RedisClient) -> InternalService:
    settings = get_settings()
    group_repo = GroupRepository(db)
    user_repo = UserRepository(db)
    att_repo = AttendanceRepository(db)
    ovr_repo = OverrideRepository(db)
    duty_service = DutyService(
        session=db,
        duty_repo=DutyRepository(db),
        att_repo=att_repo,
        ovr_repo=ovr_repo,
        user_repo=user_repo,
        group_repo=group_repo,
        audit_repo=AuditRepository(db),
        settings=settings,
    )
    return InternalService(
        session=db,
        redis=redis,
        settings=settings,
        group_repo=group_repo,
        member_repo=GroupMemberRepository(db),
        user_repo=user_repo,
        att_repo=att_repo,
        ovr_repo=ovr_repo,
        schedule_repo=ScheduleRepository(db),
        bridge_repo=MessageBridgeRepository(db),
        duty_service=duty_service,
    )


InternalSrv = Annotated[InternalService, Depends(get_internal_service)]

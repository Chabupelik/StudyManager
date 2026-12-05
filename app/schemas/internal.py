from __future__ import annotations

from pydantic import BaseModel, Field


class BotGroupInfo(BaseModel):
    id: int
    name: str
    tg_chat_id: int | None = None
    vk_peer_id: int | None = None


class BotContextResponse(BaseModel):
    groups: list[BotGroupInfo]
    tg_names: dict[str, str]
    vk_names: dict[str, str]
    superadmin_tg_ids: list[int]
    group_admin_tg_ids: dict[str, list[int]]


class ReportStudentItem(BaseModel):
    id: int
    full_name: str


class ReportAttendanceItem(BaseModel):
    day: int
    user_id: int
    status: int


class AttendanceReportResponse(BaseModel):
    group_id: int
    group_name: str
    year: int
    month: int
    grey_days: list[int]
    students: list[ReportStudentItem]
    records: list[ReportAttendanceItem]


class VkNameUserItem(BaseModel):
    id: int
    full_name: str
    vk_user_id: int | None = None


class VkNamesUsersResponse(BaseModel):
    scope_name: str
    users: list[VkNameUserItem]


class DutyUndoRequest(BaseModel):
    undo_id: str = Field(..., min_length=1, max_length=32)
    tg_user_id: int


class DutyUndoResponse(BaseModel):
    status: str = "ok"
    group_id: int
    vk_peer_id: int | None = None


class BridgeLinksSaveRequest(BaseModel):
    tg_msg_ids: list[int] = Field(..., min_length=1)
    vk_msg_id: int


class BridgeLinkItem(BaseModel):
    tg_msg_id: int
    vk_msg_id: int | None = None


class BridgeLinksListResponse(BaseModel):
    group_id: int
    vk_peer_id: int
    links: list[BridgeLinkItem]

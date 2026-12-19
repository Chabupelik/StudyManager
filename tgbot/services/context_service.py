from __future__ import annotations

import asyncio
import contextlib
import logging
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field

from tgbot.repositories.backend_api import BackendApiRepository

logger = logging.getLogger(__name__)


@dataclass(slots=True)
class BotContextSnapshot:
    vk_to_tg_chat: dict[int, int] = field(default_factory=dict)
    tg_to_vk_chat: dict[int, int] = field(default_factory=dict)
    tg_chat_to_group_id: dict[int, int] = field(default_factory=dict)
    tg_names: dict[int, str] = field(default_factory=dict)
    vk_names: dict[int, str] = field(default_factory=dict)
    superadmin_tg_ids: set[int] = field(default_factory=set)
    group_admin_tg_ids: dict[int, set[int]] = field(default_factory=dict)


class BotContextService:
    """Keeps synchronized group chat maps, user display names, and role hints from the backend API."""

    def __init__(self, backend_api: BackendApiRepository) -> None:
        self.backend_api = backend_api
        self._snapshot = BotContextSnapshot()
        self._refresh_task: asyncio.Task[None] | None = None

    @property
    def bridged_groups_count(self) -> int:
        return len(self._snapshot.vk_to_tg_chat)

    async def refresh(self) -> bool:
        try:
            status, data = await self.backend_api.get_bot_context()
            if status != 200 or not isinstance(data, dict):
                logger.warning("Failed to refresh bot context: HTTP %s", status)
                return False

            vk_to_tg: dict[int, int] = {}
            tg_to_vk: dict[int, int] = {}
            tg_to_group: dict[int, int] = {}

            for g in data.get("groups", []):
                gid = g.get("id")
                tg_chat_id = g.get("tg_chat_id")
                vk_peer_id = g.get("vk_peer_id")
                if gid and tg_chat_id:
                    tg_to_group[int(tg_chat_id)] = int(gid)
                if tg_chat_id and vk_peer_id:
                    tg_id_int = int(tg_chat_id)
                    vk_id_int = int(vk_peer_id)
                    vk_to_tg[vk_id_int] = tg_id_int
                    tg_to_vk[tg_id_int] = vk_id_int

            tg_names = {int(k): str(v) for k, v in data.get("tg_names", {}).items()}
            vk_names = {int(k): str(v) for k, v in data.get("vk_names", {}).items()}
            superadmins = {int(uid) for uid in data.get("superadmin_tg_ids", [])}
            group_admins = {
                int(gid): {int(uid) for uid in uids}
                for gid, uids in data.get("group_admin_tg_ids", {}).items()
            }

            self._snapshot = BotContextSnapshot(
                vk_to_tg_chat=vk_to_tg,
                tg_to_vk_chat=tg_to_vk,
                tg_chat_to_group_id=tg_to_group,
                tg_names=tg_names,
                vk_names=vk_names,
                superadmin_tg_ids=superadmins,
                group_admin_tg_ids=group_admins,
            )
            return True
        except Exception as exc:
            logger.warning("Error refreshing bot context: %s", exc)
            return False

    async def refresh_with_retry(self, attempts: int = 15, delay: float = 1.0) -> bool:
        for attempt in range(1, attempts + 1):
            if await self.refresh():
                logger.info(
                    "Bot context loaded: %s bridged group(s).",
                    self.bridged_groups_count,
                )
                return True
            if attempt < attempts:
                await asyncio.sleep(delay)
        logger.warning("Proceeding without initial bot context from backend.")
        return False

    def start_refresh_loop(
        self,
        interval_seconds: int = 15,
        on_refresh: Callable[[], Awaitable[None]] | None = None,
    ) -> None:
        if self._refresh_task is not None and not self._refresh_task.done():
            return

        async def _loop() -> None:
            while True:
                await asyncio.sleep(interval_seconds)
                if await self.refresh() and on_refresh is not None:
                    try:
                        await on_refresh()
                    except Exception as exc:
                        logger.warning("Error in context on_refresh callback: %s", exc)

        self._refresh_task = asyncio.create_task(_loop())

    async def stop(self) -> None:
        if self._refresh_task is not None and not self._refresh_task.done():
            self._refresh_task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await self._refresh_task
        self._refresh_task = None

    def get_vk_peer_id(self, tg_chat_id: int) -> int | None:
        return self._snapshot.tg_to_vk_chat.get(tg_chat_id)

    def get_tg_chat_id(self, vk_peer_id: int) -> int | None:
        return self._snapshot.vk_to_tg_chat.get(vk_peer_id)

    def get_group_id_by_tg_chat(self, tg_chat_id: int) -> int | None:
        return self._snapshot.tg_chat_to_group_id.get(tg_chat_id)

    def get_tg_display_name(self, tg_user_id: int, fallback: str) -> str:
        return self._snapshot.tg_names.get(tg_user_id, fallback)

    def get_vk_display_name(self, vk_user_id: int) -> str | None:
        return self._snapshot.vk_names.get(vk_user_id)

    def is_any_admin(self, tg_user_id: int) -> bool:
        if tg_user_id in self._snapshot.superadmin_tg_ids:
            return True
        return any(tg_user_id in uids for uids in self._snapshot.group_admin_tg_ids.values())

    def get_all_admin_tg_ids(self) -> set[int]:
        admins = set(self._snapshot.superadmin_tg_ids)
        for uids in self._snapshot.group_admin_tg_ids.values():
            admins.update(uids)
        return admins

    def get_tg_group_chats(self) -> dict[int, int]:
        return dict(self._snapshot.tg_chat_to_group_id)

    def get_chat_admin_tg_ids(self, tg_chat_id: int) -> set[int]:
        group_id = self._snapshot.tg_chat_to_group_id.get(tg_chat_id)
        if group_id is None:
            return set()
        return set(self._snapshot.superadmin_tg_ids) | self._snapshot.group_admin_tg_ids.get(
            group_id, set()
        )

    def is_chat_admin(self, tg_user_id: int, tg_chat_id: int | None) -> bool:
        if tg_chat_id is not None and tg_chat_id in self._snapshot.tg_chat_to_group_id:
            return tg_user_id in self.get_chat_admin_tg_ids(tg_chat_id)
        return self.is_any_admin(tg_user_id)

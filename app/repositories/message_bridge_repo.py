from __future__ import annotations

import time

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert as pg_insert

from app.models.message_bridge import MessageBridge
from app.repositories.base import BaseRepository


class MessageBridgeRepository(BaseRepository[MessageBridge]):
    model = MessageBridge

    async def upsert_links(self, tg_msg_ids: list[int], vk_msg_id: int) -> None:
        if not tg_msg_ids:
            return
        now = time.time()
        rows = [
            {
                "tg_msg_id": tg_msg_id,
                "vk_msg_id": vk_msg_id,
                "created_at": now,
            }
            for tg_msg_id in tg_msg_ids
        ]
        stmt = pg_insert(MessageBridge).values(rows)
        stmt = stmt.on_conflict_do_update(
            index_elements=["tg_msg_id"],
            set_={
                "vk_msg_id": stmt.excluded.vk_msg_id,
                "created_at": stmt.excluded.created_at,
            },
        )
        await self.session.execute(stmt)

    async def get_vk_by_tg(self, tg_msg_id: int) -> int | None:
        result = await self.session.execute(
            select(MessageBridge.vk_msg_id).where(MessageBridge.tg_msg_id == tg_msg_id)
        )
        return result.scalar_one_or_none()

    async def get_tg_by_vk(self, vk_msg_id: int) -> int | None:
        result = await self.session.execute(
            select(MessageBridge.tg_msg_id)
            .where(MessageBridge.vk_msg_id == vk_msg_id)
            .order_by(MessageBridge.tg_msg_id.desc())
            .limit(1)
        )
        return result.scalar_one_or_none()

    async def get_links_from(
        self, start_tg_msg_id: int, limit: int = 500
    ) -> list[MessageBridge]:
        result = await self.session.execute(
            select(MessageBridge)
            .where(MessageBridge.tg_msg_id >= start_tg_msg_id)
            .order_by(MessageBridge.tg_msg_id.asc())
            .limit(limit)
        )
        return list(result.scalars().all())

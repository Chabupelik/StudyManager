from __future__ import annotations

from sqlalchemy import delete, select
from sqlalchemy.dialects.postgresql import insert as pg_insert

from app.models.override import Override
from app.repositories.base import BaseRepository


class OverrideRepository(BaseRepository[Override]):
    model = Override

    async def get_for_date(self, group_id: int, date: str) -> list[Override]:
        result = await self.session.execute(
            select(Override).where(Override.group_id == group_id, Override.date == date)
        )
        return list(result.scalars().all())

    async def get_one(self, group_id: int, date: str, time: str) -> Override | None:
        result = await self.session.execute(
            select(Override).where(
                Override.group_id == group_id,
                Override.date == date,
                Override.time == time,
            )
        )
        return result.scalar_one_or_none()

    async def get_all(self) -> list[Override]:
        result = await self.session.execute(select(Override))
        return list(result.scalars().all())

    async def get_for_group(self, group_id: int) -> list[Override]:
        result = await self.session.execute(
            select(Override).where(Override.group_id == group_id)
        )
        return list(result.scalars().all())

    async def delete_for_slot(self, group_id: int, date: str, time: str) -> bool:
        result = await self.session.execute(
            delete(Override).where(
                Override.group_id == group_id,
                Override.date == date,
                Override.time == time,
            )
        )
        return bool(getattr(result, "rowcount", 0))

    async def upsert(
        self,
        group_id: int,
        date: str,
        time: str,
        new_name: str | None,
        new_teacher: str | None,
        is_canceled: int,
        new_classroom: str | None = None,
    ) -> None:
        stmt = pg_insert(Override).values(
            group_id=group_id,
            date=date,
            time=time,
            new_name=new_name,
            new_teacher=new_teacher,
            new_classroom=new_classroom,
            is_canceled=is_canceled,
        )
        stmt = stmt.on_conflict_do_update(
            constraint="uq_override",
            set_={
                "new_name": stmt.excluded.new_name,
                "new_teacher": stmt.excluded.new_teacher,
                "new_classroom": stmt.excluded.new_classroom,
                "is_canceled": stmt.excluded.is_canceled,
            },
        )
        await self.session.execute(stmt)

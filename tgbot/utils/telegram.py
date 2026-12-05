from __future__ import annotations

import asyncio
import logging
from contextlib import suppress

from aiogram import Bot, types

logger = logging.getLogger(__name__)

_background_tasks: set[asyncio.Task[None]] = set()


async def delete_messages_later(
    msg1: types.Message | None,
    msg2: types.Message | None = None,
    delay: int = 120,
) -> None:
    await asyncio.sleep(delay)
    for msg in (msg1, msg2):
        if msg is not None:
            with suppress(Exception):
                await msg.delete()


def schedule_delete(
    msg1: types.Message | None,
    msg2: types.Message | None = None,
    delay: int = 120,
) -> asyncio.Task[None]:
    task = asyncio.create_task(delete_messages_later(msg1, msg2, delay))
    _background_tasks.add(task)
    task.add_done_callback(_background_tasks.discard)
    return task


async def safe_download_tg_file(bot: Bot, file_id: str) -> bytes | str | None:
    try:
        file_info = await bot.get_file(file_id)
        if not file_info.file_path:
            return None
        stream = await bot.download_file(file_info.file_path)
        if stream is None:
            return None
        return stream.read()
    except Exception as exc:
        if "file is too big" in str(exc).lower():
            return "TOO_BIG"
        logger.warning("Failed to download TG file %s: %s", file_id, exc)
        return None

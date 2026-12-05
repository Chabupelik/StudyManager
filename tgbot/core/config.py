from __future__ import annotations

import os
from dataclasses import dataclass
from functools import lru_cache

from dotenv import load_dotenv


def _parse_int(value: str | None, default: int = 0) -> int:
    if not value:
        return default
    try:
        return int(value.strip())
    except ValueError:
        return default


@dataclass(frozen=True)
class BotSettings:
    bot_token: str
    backend_url: str
    internal_secret: str
    vk_token: str
    vk_group_id: int
    vk_api_version: str = "5.199"
    context_refresh_interval: int = 15


@lru_cache
def get_settings() -> BotSettings:
    load_dotenv()
    load_dotenv("tgbot/.env", override=False)

    return BotSettings(
        bot_token=os.getenv("BOT_TOKEN", "").strip(),
        backend_url=os.getenv("BACKEND_URL", "http://backend:8000").strip().rstrip("/"),
        internal_secret=os.getenv("INTERNAL_SECRET", "").strip(),
        vk_token=os.getenv("VK_TOKEN", "").strip(),
        vk_group_id=_parse_int(os.getenv("VK_GROUP_ID"), 0),
        vk_api_version=os.getenv("VK_API_VERSION", "5.199").strip() or "5.199",
        context_refresh_interval=max(
            5, _parse_int(os.getenv("BOT_CONTEXT_REFRESH_SECONDS"), 15)
        ),
    )

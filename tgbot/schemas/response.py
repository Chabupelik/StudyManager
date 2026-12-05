from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from aiogram.fsm.state import State
from aiogram.types import BufferedInputFile, InlineKeyboardMarkup


@dataclass(slots=True)
class BotReply:
    """Declarative response returned by bot services and executed by ResponseMiddleware."""

    answer: str | None = None
    edit: str | None = None
    clear_reply_markup: bool = False
    reply_markup: InlineKeyboardMarkup | None = None
    parse_mode: str | None = None
    disable_notification: bool = False

    document: BufferedInputFile | None = None
    caption: str | None = None
    chat_action: str | None = None

    alert: str | None = None
    show_alert: bool = False
    answer_callback: bool = True
    delete_source: bool = False

    next_state: State | None = None
    exit_state: bool = False
    clear_state: bool = False
    state_data: dict[str, Any] = field(default_factory=dict)

    auto_delete_trigger: bool = False
    auto_delete_sent: bool = False
    auto_delete_delay: int = 120

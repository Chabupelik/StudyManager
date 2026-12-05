from __future__ import annotations

import html
from collections.abc import Awaitable, Callable
from typing import Any

RU_MONTHS = (
    "",
    "января",
    "февраля",
    "марта",
    "апреля",
    "мая",
    "июня",
    "июля",
    "августа",
    "сентября",
    "октября",
    "ноября",
    "декабря",
)


def build_vk_profile_url(from_id: int) -> str:
    if from_id > 0:
        return f"https://vk.com/id{from_id}"
    return f"https://vk.com/club{abs(from_id)}"


def format_vk_author_header(
    from_id: int,
    name: str,
    *,
    edited: bool = False,
) -> str:
    escaped = html.escape(name)
    if edited:
        return f"🔵 <b>[VK] {escaped}</b> <i>(изменено)</i>"
    url = build_vk_profile_url(from_id)
    return f"🔵 <b>[VK]</b> <a href='{url}'>{escaped}</a>"


def format_vk_reply_quote(reply_author: str, orig_text: str) -> str:
    text = orig_text or "[Вложение]"
    return (
        f"<blockquote expandable><b>👤 В ответ {html.escape(reply_author)}:</b>\n"
        f"<i>{html.escape(text)}</i></blockquote>"
    )


async def format_vk_forwards(
    fwd_list: list[dict[str, Any]],
    resolve_name: Callable[[int], Awaitable[str]],
    level: int = 1,
) -> list[str]:
    lines: list[str] = []
    prefix = "┃ " * level
    att_icon_map = {
        "photo": "🖼 Фото",
        "doc": "📄 Файл",
        "audio_message": "🎤 Голос",
        "video": "🎥 Видео",
    }

    for fwd in fwd_list:
        author = await resolve_name(int(fwd.get("from_id", 0)))
        text = str(fwd.get("text", ""))
        att_labels = [
            att_icon_map[a["type"]]
            for a in fwd.get("attachments", [])
            if a.get("type") in att_icon_map
        ]
        att_str = f"<i>({', '.join(att_labels)})</i>" if att_labels else ""
        content = f"{html.escape(text)} {att_str}".strip()
        if not content:
            content = "<i>[Пустое сообщение]</i>"
        lines.append(f"{prefix}<b>{html.escape(author)}</b>: {content}")

        if fwd.get("fwd_messages"):
            lines.extend(
                await format_vk_forwards(fwd["fwd_messages"], resolve_name, level + 1)
            )
    return lines


def format_vk_video_link(video: dict[str, Any]) -> str:
    url = f"https://vk.com/video{video['owner_id']}_{video['id']}"
    if "access_key" in video:
        url += f"_{video['access_key']}"
    return f"🎥 <a href='{url}'><b>Видеозапись ВКонтакте</b></a>"


def format_tg_quote_block(reply_author: str, orig_text: str) -> str:
    display_text = f"{orig_text[:97]}..." if len(orig_text) > 100 else orig_text
    return f"┃ 👤 {reply_author}\n┃ 💬 {display_text}"


def collect_vk_attachments(msg: dict[str, Any]) -> list[dict[str, Any]]:
    all_atts: list[dict[str, Any]] = []
    atts = msg.get("attachments")
    if isinstance(atts, list):
        all_atts.extend(atts)
    fwds = msg.get("fwd_messages")
    if isinstance(fwds, list):
        for fwd in fwds:
            all_atts.extend(collect_vk_attachments(fwd))
    return all_atts

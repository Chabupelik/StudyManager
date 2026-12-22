from __future__ import annotations

import asyncio
import json
import logging
import secrets
from typing import Any

import aiohttp

logger = logging.getLogger(__name__)


class VkApiRepository:
    """Async HTTP repository communicating with the VK API and media upload servers."""

    def __init__(
        self,
        token: str,
        group_id: int = 0,
        api_version: str = "5.199",
    ) -> None:
        self.token = token
        self.group_id = group_id
        self.api_version = api_version
        self._session: aiohttp.ClientSession | None = None
        self._user_cache: dict[int, str] = {}

    @property
    def is_configured(self) -> bool:
        return bool(self.token and self.group_id)

    async def open(self) -> None:
        if self._session is None or self._session.closed:
            self._session = aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=30))

    async def close(self) -> None:
        if self._session is not None and not self._session.closed:
            await self._session.close()
            self._session = None

    async def _get_session(self) -> aiohttp.ClientSession:
        if self._session is None or self._session.closed:
            await self.open()
        assert self._session is not None
        return self._session

    @staticmethod
    async def _parse_json_response(resp: aiohttp.ClientResponse, context: str) -> dict[str, Any]:
        raw_text = await resp.text()
        preview = raw_text[:200].replace("\n", " ")
        if resp.status != 200:
            raise RuntimeError(f"{context}: HTTP {resp.status}, body={preview!r}")
        try:
            data = json.loads(raw_text)
        except json.JSONDecodeError as exc:
            raise RuntimeError(
                f"{context}: invalid JSON (HTTP {resp.status}), body={preview!r}"
            ) from exc
        if not isinstance(data, dict):
            raise RuntimeError(
                f"{context}: unexpected JSON type {type(data).__name__} (HTTP {resp.status})"
            )
        return data

    async def api_call(
        self,
        method: str,
        params: dict[str, Any] | None = None,
        retry_count: int = 2,
    ) -> dict[str, Any]:
        if not self.token:
            return {}
        payload = dict(params or {})
        payload["access_token"] = self.token
        payload["v"] = self.api_version
        session = await self._get_session()

        for attempt in range(retry_count + 1):
            try:
                async with session.post(
                    f"https://api.vk.com/method/{method}", data=payload
                ) as resp:
                    return await self._parse_json_response(resp, f"VK API {method}")
            except (aiohttp.ClientError, TimeoutError, RuntimeError) as exc:
                if attempt < retry_count:
                    logger.warning(
                        "VK API %s failed (attempt %s/%s): %s; retrying...",
                        method,
                        attempt + 1,
                        retry_count + 1,
                        exc,
                    )
                    await asyncio.sleep(1.0)
                    continue
                raise
        return {}

    async def get_users_info(self, user_ids: list[int]) -> list[dict[str, Any]]:
        if not user_ids:
            return []
        results: list[dict[str, Any]] = []
        for idx in range(0, len(user_ids), 500):
            chunk = user_ids[idx : idx + 500]
            res = await self.api_call("users.get", {"user_ids": ",".join(map(str, chunk))})
            if "error" in res:
                raise RuntimeError(res["error"].get("error_msg", "VK API users.get error"))
            items = res.get("response", [])
            if isinstance(items, list):
                results.extend(items)
        return results

    async def fetch_user_name(self, user_id: int) -> str:
        if user_id in self._user_cache:
            return self._user_cache[user_id]
        if user_id < 0:
            return "Группа"
        try:
            users = await self.get_users_info([user_id])
            if users:
                user = users[0]
                name = f"{user['first_name']} {user['last_name']}".strip()
                self._user_cache[user_id] = name
                return name
        except Exception as exc:
            logger.warning("VK users.get failed for %s: %s", user_id, exc)
        return str(user_id)

    async def send_message(self, text: str, peer_id: int, attachment: str = "") -> int | None:
        if not self.token:
            return None
        params: dict[str, Any] = {
            "peer_id": peer_id,
            "message": text,
            "random_id": secrets.randbelow(2_147_483_647) + 1,
            "attachment": attachment,
        }
        res = await self.api_call("messages.send", params)
        resp = res.get("response")
        return int(resp) if isinstance(resp, int) else None

    async def edit_message(
        self, vk_msg_id: int, peer_id: int, new_text: str, attachment: str = ""
    ) -> bool:
        if not self.token:
            return False
        res = await self.api_call(
            "messages.edit",
            {
                "peer_id": peer_id,
                "message": new_text,
                "message_id": vk_msg_id,
                "attachment": attachment,
            },
        )
        return "error" not in res

    async def get_message_by_id(self, vk_msg_id: int) -> dict[str, Any] | None:
        res = await self.api_call("messages.getById", {"message_ids": vk_msg_id})
        items = (res.get("response") or {}).get("items", [])
        return items[0] if items else None

    async def get_message_by_conversation_id(
        self, peer_id: int, conv_msg_id: int
    ) -> dict[str, Any] | None:
        res = await self.api_call(
            "messages.getByConversationMessageId",
            {"peer_id": peer_id, "conversation_message_ids": conv_msg_id},
        )
        items = (res.get("response") or {}).get("items", [])
        return items[0] if items else None

    async def get_attachments_str(self, vk_msg_id: int, peer_id: int | None = None) -> str:
        msg = await self.get_message_by_id(vk_msg_id)
        if msg is None and peer_id is not None:
            msg = await self.get_message_by_conversation_id(peer_id, vk_msg_id)
        if msg is None:
            return ""
        att_strs: list[str] = []
        for att in msg.get("attachments", []):
            att_type = att.get("type")
            if att_type and att_type in att:
                obj = att[att_type]
                att_str = f"{att_type}{obj.get('owner_id', '')}_{obj.get('id', '')}"
                if "access_key" in obj:
                    att_str += f"_{obj['access_key']}"
                att_strs.append(att_str)
        return ",".join(att_strs)

    async def get_longpoll_server(self) -> tuple[str, str, str] | None:
        res = await self.api_call("groups.getLongPollServer", {"group_id": self.group_id})
        resp = res.get("response")
        if not isinstance(resp, dict):
            return None
        return str(resp["server"]), str(resp["key"]), str(resp["ts"])

    async def poll_longpoll(self, server: str, key: str, ts: str, wait: int = 25) -> dict[str, Any]:
        session = await self._get_session()
        url = f"{server}?act=a_check&key={key}&ts={ts}&wait={wait}"
        async with session.get(url, timeout=aiohttp.ClientTimeout(total=30)) as resp:
            data = await resp.json(content_type=None)
            return data if isinstance(data, dict) else {}

    async def upload_photo(self, photo_bytes: bytes, peer_id: int, retry_count: int = 3) -> str:
        for attempt in range(retry_count + 1):
            try:
                server_res = await self.api_call(
                    "photos.getMessagesUploadServer", {"peer_id": peer_id}
                )
                if "error" in server_res:
                    err = server_res["error"]
                    code = err.get("error_code")
                    if code == 6 and attempt < retry_count:
                        logger.warning(
                            "VK getMessagesUploadServer rate limit (attempt %s/%s), retrying...",
                            attempt + 1,
                            retry_count + 1,
                        )
                        await asyncio.sleep(1.5)
                        continue
                    logger.error(
                        "VK Photo Upload Error (getMessagesUploadServer): %s (code %s)",
                        err.get("error_msg"),
                        code,
                    )
                    return ""

                upload_url = server_res["response"]["upload_url"]
                session = await self._get_session()
                form = aiohttp.FormData()
                form.add_field(
                    "photo",
                    photo_bytes,
                    filename="photo.jpg",
                    content_type="image/jpeg",
                )
                async with session.post(upload_url, data=form) as resp:
                    upload_data = await self._parse_json_response(resp, "VK photo upload")

                if not upload_data.get("photo"):
                    if attempt < retry_count:
                        logger.warning(
                            "VK photo upload returned empty photo field (attempt %s/%s), retrying...",
                            attempt + 1,
                            retry_count + 1,
                        )
                        await asyncio.sleep(2.0)
                        continue
                    logger.error("VK upload returned empty photo field (no retry left)")
                    return ""

                save_res = await self.api_call(
                    "photos.saveMessagesPhoto",
                    {
                        "photo": upload_data["photo"],
                        "server": upload_data["server"],
                        "hash": upload_data["hash"],
                    },
                )
                if "error" in save_res:
                    err = save_res["error"]
                    if err.get("error_code") == 6 and attempt < retry_count:
                        logger.warning(
                            "VK saveMessagesPhoto rate limit (attempt %s/%s), retrying...",
                            attempt + 1,
                            retry_count + 1,
                        )
                        await asyncio.sleep(1.5)
                        continue
                    logger.error("VK saveMessagesPhoto Error: %s", err)
                    return ""
                photo = save_res["response"][0]
                return f"photo{photo['owner_id']}_{photo['id']}"
            except Exception as exc:
                if attempt < retry_count:
                    logger.warning(
                        "VK Photo Upload Error (attempt %s/%s): %s; retrying...",
                        attempt + 1,
                        retry_count + 1,
                        exc,
                    )
                    await asyncio.sleep(1.5)
                    continue
                logger.error("VK Photo Upload Error: %s", exc)
        return ""

    async def upload_document(
        self, file_bytes: bytes, filename: str, peer_id: int, retry_count: int = 2
    ) -> str:
        for attempt in range(retry_count + 1):
            try:
                server_res = await self.api_call(
                    "docs.getMessagesUploadServer", {"type": "doc", "peer_id": peer_id}
                )
                upload_url = server_res["response"]["upload_url"]

                session = await self._get_session()
                form = aiohttp.FormData()
                form.add_field(
                    "file",
                    file_bytes,
                    filename=filename,
                    content_type="application/octet-stream",
                )
                async with session.post(upload_url, data=form) as resp:
                    raw_text = await resp.text()
                    preview = raw_text[:200].replace("\n", " ")
                    if resp.status >= 500:
                        raise RuntimeError(f"VK doc upload: HTTP {resp.status}, body={preview!r}")
                    try:
                        upload_data = json.loads(raw_text)
                    except json.JSONDecodeError:
                        logger.error(
                            "VK rejected file %s (HTTP %s, body=%r)",
                            filename,
                            resp.status,
                            preview,
                        )
                        return "VK_REJECTED"

                save_res = await self.api_call(
                    "docs.save", {"file": upload_data["file"], "title": filename}
                )
                if "response" in save_res:
                    doc = save_res["response"]["doc"]
                    return f"doc{doc['owner_id']}_{doc['id']}"
                return ""
            except (aiohttp.ClientError, TimeoutError, RuntimeError) as exc:
                if attempt < retry_count:
                    logger.warning(
                        "VK Doc Upload Error for %s (attempt %s/%s): %s; retrying...",
                        filename,
                        attempt + 1,
                        retry_count + 1,
                        exc,
                    )
                    await asyncio.sleep(1.5)
                    continue
                logger.error("VK Doc Upload Error: %s", exc)
                return ""
            except Exception as exc:
                logger.error("VK Doc Upload Error: %s", exc)
                return ""
        return ""

    async def upload_voice(self, voice_bytes: bytes, peer_id: int, retry_count: int = 2) -> str:
        for attempt in range(retry_count + 1):
            try:
                server_res = await self.api_call(
                    "docs.getMessagesUploadServer",
                    {"type": "audio_message", "peer_id": peer_id},
                )
                upload_url = server_res["response"]["upload_url"]

                session = await self._get_session()
                form = aiohttp.FormData()
                form.add_field(
                    "file",
                    voice_bytes,
                    filename="voice.ogg",
                    content_type="audio/ogg",
                )
                async with session.post(upload_url, data=form) as resp:
                    upload_data = await self._parse_json_response(resp, "VK voice upload")

                save_res = await self.api_call("docs.save", {"file": upload_data["file"]})
                audio_msg = save_res["response"]["audio_message"]
                return f"audio_message{audio_msg['owner_id']}_{audio_msg['id']}"
            except Exception as exc:
                if attempt < retry_count:
                    logger.warning(
                        "VK Voice Upload Error (attempt %s/%s): %s; retrying...",
                        attempt + 1,
                        retry_count + 1,
                        exc,
                    )
                    await asyncio.sleep(1.5)
                    continue
                logger.error("VK Voice Upload Error: %s", exc)
        return ""

    async def download_file_to_bytes(self, url: str) -> bytes | None:
        try:
            session = await self._get_session()
            async with session.get(url) as resp:
                if resp.status == 200:
                    return await resp.read()
        except Exception as exc:
            logger.error("Error downloading VK attachment %s: %s", url, exc)
        return None

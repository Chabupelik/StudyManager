from __future__ import annotations

import logging
from typing import Any

import aiohttp

logger = logging.getLogger(__name__)


class BackendApiRepository:
    """Async HTTP repository communicating with the StudyManager FastAPI internal API."""

    def __init__(self, api_base: str, internal_secret: str = "") -> None:
        self.api_base = api_base.rstrip("/")
        self.internal_secret = internal_secret
        self._session: aiohttp.ClientSession | None = None

    async def open(self) -> None:
        if self._session is None or self._session.closed:
            self._session = aiohttp.ClientSession(
                timeout=aiohttp.ClientTimeout(total=10)
            )

    async def close(self) -> None:
        if self._session is not None and not self._session.closed:
            await self._session.close()
            self._session = None

    def _headers(self, *, json_body: bool = False) -> dict[str, str]:
        headers: dict[str, str] = {}
        if self.internal_secret:
            headers["X-Internal-Secret"] = self.internal_secret
        if json_body:
            headers["Content-Type"] = "application/json"
        return headers

    async def _request(
        self,
        method: str,
        path: str,
        *,
        json: dict[str, Any] | None = None,
        params: dict[str, Any] | None = None,
        timeout: int = 10,
    ) -> tuple[int, Any]:
        url = f"{self.api_base}{path}"
        headers = self._headers(json_body=json is not None)
        req_timeout = aiohttp.ClientTimeout(total=timeout)

        if self._session is not None and not self._session.closed:
            async with self._session.request(
                method,
                url,
                json=json,
                params=params,
                headers=headers,
                timeout=req_timeout,
            ) as resp:
                return await self._parse_response(resp)

        async with aiohttp.ClientSession(timeout=req_timeout) as temp_session:
            async with temp_session.request(
                method, url, json=json, params=params, headers=headers
            ) as resp:
                return await self._parse_response(resp)

    @staticmethod
    async def _parse_response(resp: aiohttp.ClientResponse) -> tuple[int, Any]:
        try:
            data = await resp.json(content_type=None)
        except Exception:
            data = await resp.text()
        return resp.status, data

    async def get_bot_context(self) -> tuple[int, Any]:
        return await self._request("GET", "/internal/bot/context")

    async def get_attendance_report(
        self,
        year: int,
        month: int,
        tg_user_id: int,
        group_id: int | None = None,
    ) -> tuple[int, Any]:
        params: dict[str, Any] = {
            "year": year,
            "month": month,
            "tg_user_id": tg_user_id,
        }
        if group_id is not None:
            params["group_id"] = group_id
        return await self._request("GET", "/internal/reports/attendance", params=params)

    async def get_vk_names_users(
        self, tg_user_id: int, tg_chat_id: int | None = None
    ) -> tuple[int, Any]:
        params: dict[str, Any] = {"tg_user_id": tg_user_id}
        if tg_chat_id is not None:
            params["tg_chat_id"] = tg_chat_id
        return await self._request("GET", "/internal/bot/vk-names", params=params)

    async def undo_duties(self, undo_id: str, tg_user_id: int) -> tuple[int, Any]:
        return await self._request(
            "POST",
            "/internal/duties/undo",
            json={"undo_id": undo_id, "tg_user_id": tg_user_id},
        )

    async def save_bridge_links(self, tg_msg_ids: list[int], vk_msg_id: int) -> bool:
        try:
            status, _ = await self._request(
                "POST",
                "/internal/bridge/links",
                json={"tg_msg_ids": tg_msg_ids, "vk_msg_id": vk_msg_id},
            )
            return status == 200
        except Exception as exc:
            logger.warning("Failed to save bridge links: %s", exc)
            return False

    async def get_bridge_links_for_clear(
        self, from_tg_msg_id: int, tg_user_id: int, tg_chat_id: int
    ) -> tuple[int, Any]:
        return await self._request(
            "GET",
            "/internal/bridge/links",
            params={
                "from_tg_msg_id": from_tg_msg_id,
                "tg_user_id": tg_user_id,
                "tg_chat_id": tg_chat_id,
            },
        )

    async def get_vk_by_tg(self, tg_msg_id: int) -> int | None:
        try:
            status, data = await self._request(
                "GET", f"/internal/bridge/by-tg/{tg_msg_id}"
            )
            if status == 200 and isinstance(data, dict) and data.get("vk_msg_id"):
                return int(data["vk_msg_id"])
        except Exception as exc:
            logger.warning("Failed to fetch vk_msg_id for tg=%s: %s", tg_msg_id, exc)
        return None

    async def get_tg_by_vk(self, vk_msg_id: int) -> int | None:
        try:
            status, data = await self._request(
                "GET", f"/internal/bridge/by-vk/{vk_msg_id}"
            )
            if status == 200 and isinstance(data, dict) and data.get("tg_msg_id"):
                return int(data["tg_msg_id"])
        except Exception as exc:
            logger.warning("Failed to fetch tg_msg_id for vk=%s: %s", vk_msg_id, exc)
        return None

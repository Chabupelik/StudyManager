from __future__ import annotations

from aiogram import Dispatcher

from tgbot.routers import admin, bridge, callbacks, common


def setup_routers(dp: Dispatcher) -> None:
    dp.include_router(common.router)
    dp.include_router(admin.router)
    dp.include_router(callbacks.router)
    # Catch-all TG <-> VK bridge router must be mounted last.
    dp.include_router(bridge.router)

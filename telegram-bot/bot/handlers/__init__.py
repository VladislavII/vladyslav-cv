from aiogram import Router

from bot.handlers import admin, callbacks, common, errors, moderation, posts

_ROUTERS = (
    errors.router,
    moderation.router,  # первым: проверяет всё и пропускает сообщения дальше через SkipHandler
    posts.router,
    common.router,
    admin.router,
    callbacks.router,
)


def build_router() -> Router:
    """Собрать корневой роутер. Можно вызывать повторно (например, в тестах)."""
    root = Router(name="root")
    for router in _ROUTERS:
        parent = router.parent_router
        if parent is not None:
            # Отсоединить от предыдущего корня, иначе aiogram не даст подключить роутер снова.
            parent.sub_routers.remove(router)
            router._parent_router = None
        root.include_router(router)
    return root

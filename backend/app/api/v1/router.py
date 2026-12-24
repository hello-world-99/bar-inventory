from fastapi import APIRouter

from app.api.v1 import auth, bar, catalog, client_errors, daily, dashboard, documents, hours, inventories, sales, settings, shopping, users

api_router = APIRouter(prefix="/api/v1")
api_router.include_router(auth.router)
api_router.include_router(users.router)
api_router.include_router(settings.router)
api_router.include_router(catalog.router)
api_router.include_router(documents.router)
api_router.include_router(inventories.router)
api_router.include_router(daily.router)
api_router.include_router(dashboard.router)
api_router.include_router(sales.router)
api_router.include_router(bar.router)
api_router.include_router(shopping.router)
api_router.include_router(hours.router)
api_router.include_router(client_errors.router)

import asyncio
from contextlib import asynccontextmanager, suppress

from fastapi import FastAPI  # type: ignore
from fastapi.staticfiles import StaticFiles  # type: ignore

import config
from admin.router import router as admin_router
from auth.router import router as auth_router
from chat.router import router as chat_router
from listing.images import LISTING_IMAGES_DIR, LISTING_IMAGES_URL
from listing.router import router as listing_router
from maintenance import cleanup_loop
from report.router import router as report_router
from user.avatar import AVATARS_DIR, AVATARS_URL
from user.router import router as user_router
from verification.cron import accept_waiting, verification_loop


@asynccontextmanager
async def lifespan(app: FastAPI):
    tasks = [asyncio.create_task(cleanup_loop())]
    if config.AI_VERIFICATION_MODE:
        tasks.append(asyncio.create_task(verification_loop()))
    else:
        await asyncio.to_thread(accept_waiting)
    yield
    for task in tasks:
        task.cancel()
    for task in tasks:
        with suppress(asyncio.CancelledError):
            await task


app = FastAPI(lifespan=lifespan)
app.include_router(auth_router)
app.include_router(user_router)
app.include_router(listing_router)
app.include_router(admin_router)
app.include_router(chat_router)
app.include_router(report_router)

# Zdjęcia ogłoszeń (WebP). Na produkcji lepiej serwować ten katalog bezpośrednio z nginx.
LISTING_IMAGES_DIR.mkdir(parents=True, exist_ok=True)
app.mount(LISTING_IMAGES_URL, StaticFiles(directory=LISTING_IMAGES_DIR), name="listing_images")
AVATARS_DIR.mkdir(parents=True, exist_ok=True)
app.mount(AVATARS_URL, StaticFiles(directory=AVATARS_DIR), name="avatars")

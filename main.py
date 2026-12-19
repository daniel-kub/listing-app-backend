import asyncio
from contextlib import asynccontextmanager, suppress

from fastapi import FastAPI  # type: ignore

from auth.router import router as auth_router
from maintenance import cleanup_loop
from user.router import router as user_router


@asynccontextmanager
async def lifespan(app: FastAPI):
    task = asyncio.create_task(cleanup_loop())
    yield
    task.cancel()
    with suppress(asyncio.CancelledError):
        await task


app = FastAPI(lifespan=lifespan)
app.include_router(auth_router)
app.include_router(user_router)

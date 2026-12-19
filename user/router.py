from fastapi import APIRouter, Depends  # type: ignore

from auth.session import get_current_user
from user.me import me, my_devices

# Wszystkie endpointy tutaj wymagają zalogowania.
router = APIRouter(prefix="/api", tags=["user"], dependencies=[Depends(get_current_user)])


@router.get("/me")
def about_me(user=Depends(get_current_user)):
    return me(user)


@router.get("/user/devices")
def devices(user=Depends(get_current_user)):
    return my_devices(user)

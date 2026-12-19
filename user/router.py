from fastapi import APIRouter, Depends, HTTPException, status  # type: ignore

from auth.session import get_current_user
from user.me import me, my_devices, public_profile

# Wszystkie endpointy tutaj wymagają zalogowania (dependencies na routerze).
# `user=Depends(get_current_user)` dodajemy tylko tam, gdzie potrzebne są dane
# zalogowanego; FastAPI i tak wywoła zależność raz na żądanie.
router = APIRouter(prefix="/api/user", tags=["user"], dependencies=[Depends(get_current_user)])


# Stałe ścieżki muszą być przed /{user_id}, inaczej "me" zostałoby wzięte za id.
@router.get("/me")
def about_me(user=Depends(get_current_user)):
    return me(user)


@router.get("/devices")
def devices(user=Depends(get_current_user)):
    return my_devices(user)


@router.get("/{user_id}")
def user_profile(user_id: str):
    profile = public_profile(user_id)
    if profile is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Nie znaleziono użytkownika")
    return profile

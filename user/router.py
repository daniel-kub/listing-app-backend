from fastapi import APIRouter, Depends, HTTPException, UploadFile, status  # type: ignore

from auth.session import get_current_session, get_current_user
from push.tokens import PushTokenData, remove_push_token, save_push_token
from user.avatar import remove_avatar, set_avatar
from user.blocks import block_user, blocked_users, unblock_user
from user.me import me, my_devices, public_profile
from user.profile import CreateProfileData, create_profile, list_classes

# Wszystkie endpointy tutaj wymagają zalogowania (dependencies na routerze),
# ale w dowolnym stanie konta — bo zakładanie profilu i lista klas muszą działać
# dla `uncreated_account`. Endpointy dla zweryfikowanych kont mają
# `Depends(get_current_user)`; FastAPI i tak wywoła każdą zależność raz na żądanie.
router = APIRouter(prefix="/api/user", tags=["user"], dependencies=[Depends(get_current_session)])


# Stałe ścieżki muszą być przed /{user_id}, inaczej "me" zostałoby wzięte za id.
@router.get("/me")
def about_me(user=Depends(get_current_user)):
    return me(user)


@router.get("/devices")
def devices(user=Depends(get_current_user)):
    return my_devices(user)


@router.get("/class")
def classes():
    return list_classes()


@router.post("/profile", status_code=status.HTTP_201_CREATED)
def new_profile(data: CreateProfileData, user=Depends(get_current_session)):
    return create_profile(user["user_id"], data)


# Zwykłe `def`: kompresja zdjęcia jest CPU-bound, FastAPI uruchomi to w puli wątków.
@router.put("/profile/avatar")
def upload_avatar(image: UploadFile, user=Depends(get_current_session)):
    return set_avatar(user["user_id"], image)


@router.delete("/profile/avatar", status_code=status.HTTP_204_NO_CONTENT)
def delete_avatar(user=Depends(get_current_session)):
    remove_avatar(user["user_id"])


@router.put("/push-token", status_code=status.HTTP_204_NO_CONTENT)
def push_token_endpoint(data: PushTokenData, user=Depends(get_current_user)):
    save_push_token(user["session_id"], data.token)


@router.delete("/push-token", status_code=status.HTTP_204_NO_CONTENT)
def remove_push_token_endpoint(user=Depends(get_current_user)):
    remove_push_token(user["session_id"])


@router.get("/blocked")
def blocked_endpoint(user=Depends(get_current_user)):
    return blocked_users(user["user_id"])


@router.put("/{user_id}/block", status_code=status.HTTP_204_NO_CONTENT)
def block_endpoint(user_id: str, user=Depends(get_current_user)):
    block_user(user["user_id"], user_id)


@router.delete("/{user_id}/block", status_code=status.HTTP_204_NO_CONTENT)
def unblock_endpoint(user_id: str, user=Depends(get_current_user)):
    unblock_user(user["user_id"], user_id)


@router.get("/{user_id}")
def user_profile(user_id: str, user=Depends(get_current_user)):
    profile = public_profile(user_id, user["user_id"])
    if profile is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Nie znaleziono użytkownika")
    return profile

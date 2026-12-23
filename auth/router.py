from typing import Annotated

from fastapi import APIRouter, BackgroundTasks, Depends, Header, HTTPException, Request, status  # type: ignore

from auth.change_password import ChangePasswordData, change_password
from auth.delete_account import DeleteAccountData, confirm_deletion, request_deletion
from auth.google import GoogleLinkRequest, GoogleLoginRequest, google_login, link_google, unlink_google
from auth.gorkaapi import (
    GorkaTokenRequest,
    GorkaVerifyComplete,
    GorkaVerifyStart,
    complete_verify,
    exchange_login_code,
    handle_callback,
    start_login,
    start_verify,
)
from auth.linked_accounts import linked_accounts
from auth.login import LoginData, login
from auth.otp import (
    PURPOSE_REGISTER,
    PURPOSE_RESET_PASSWORD,
    PasswordChange,
    send_otp,
    verify_change_password_otp,
    verify_email_otp,
)
from auth.register import EmailData, RegisterData, VerifyEmailData, register
from auth.session import get_current_session, refresh, revoke_session

router = APIRouter(prefix="/api/auth", tags=["auth"])


@router.post("/login")
def login_endpoint(data: LoginData, request: Request):
    return login(data, request.headers.get("user-agent"), request.client.host)


@router.post("/google")
def google_login_endpoint(data: GoogleLoginRequest, request: Request):
    return google_login(data, request.headers.get("user-agent"), request.client.host)


# Ustawienia: konta zewnętrzne podpięte do zalogowanego konta (w dowolnym stanie).
# GorkaAPI podpina się przez /gorkaapi/verify i /gorkaapi/verify/complete niżej.
@router.get("/linked-accounts")
def linked_accounts_endpoint(user=Depends(get_current_session)):
    return linked_accounts(user["user_id"])


@router.post("/google/link")
def google_link_endpoint(
    data: GoogleLinkRequest, background_task: BackgroundTasks, user=Depends(get_current_session)
):
    return link_google(user["user_id"], data, background_task)


@router.delete("/google/link")
def google_unlink_endpoint(user=Depends(get_current_session)):
    return unlink_google(user["user_id"], user["session_id"])


# GorkaAPI: /login i /callback otwiera przeglądarka systemowa (nie fetch z aplikacji),
# /token woła już sama aplikacja. Szczegóły przepływu w auth/gorkaapi.py.
@router.get("/gorkaapi/login")
def gorkaapi_login_endpoint(app_redirect: str, code_challenge: str):
    return start_login(app_redirect, code_challenge)


@router.get("/gorkaapi/callback")
def gorkaapi_callback_endpoint(
    code: str | None = None,
    state: str | None = None,
    error: str | None = None,
    iss: str | None = None,
):
    return handle_callback(code, state, error, iss)


@router.post("/gorkaapi/token")
def gorkaapi_token_endpoint(data: GorkaTokenRequest, request: Request):
    return exchange_login_code(data, request.headers.get("user-agent"), request.client.host)


# Weryfikacja zalogowanego konta (w dowolnym stanie) przez GorkaAPI. Przypina konto
# szkolne tylko do konta z Bearera, bez szukania po mailu.
@router.post("/gorkaapi/verify")
def gorkaapi_verify_endpoint(data: GorkaVerifyStart, user=Depends(get_current_session)):
    return start_verify(user["user_id"], data)


@router.post("/gorkaapi/verify/complete")
def gorkaapi_verify_complete_endpoint(
    data: GorkaVerifyComplete, background_task: BackgroundTasks, user=Depends(get_current_session)
):
    return complete_verify(user["user_id"], data, background_task)


@router.post("/register")
def register_endpoint(data: RegisterData, background_task: BackgroundTasks):
    return register(data.email, data.password, background_task)


@router.post("/verify-email")
def verify_email_endpoint(data: VerifyEmailData):
    return verify_email_otp(data.email, data.code)


@router.post("/register/new-otp")
def new_register_otp_endpoint(data: EmailData, background_task: BackgroundTasks):
    return send_otp(data.email, PURPOSE_REGISTER, background_task)


@router.post("/reset-password")
def reset_password_endpoint(data: EmailData, background_task: BackgroundTasks):
    return send_otp(data.email, PURPOSE_RESET_PASSWORD, background_task)


@router.post("/reset-password/verify")
def verify_reset_password_endpoint(data: PasswordChange):
    return verify_change_password_otp(data.email, data.code, data.new_password)


# get_current_session: hasło można zmienić w dowolnym stanie konta.
@router.post("/change-password")
def change_password_endpoint(data: ChangePasswordData, user=Depends(get_current_session)):
    return change_password(user["user_id"], user["session_id"], data)


# get_current_session: konto można usunąć w dowolnym stanie. Najpierw kod na maila, potem potwierdzenie.
@router.post("/delete-account")
def delete_account_endpoint(background_task: BackgroundTasks, user=Depends(get_current_session)):
    return request_deletion(user["user_id"], background_task)


@router.post("/delete-account/confirm", status_code=status.HTTP_204_NO_CONTENT)
def confirm_delete_account_endpoint(
    data: DeleteAccountData, background_task: BackgroundTasks, user=Depends(get_current_session)
):
    confirm_deletion(user["user_id"], data, background_task)


@router.post("/session_token")
def new_session_token_endpoint(refresh_token: Annotated[str, Header()]):
    return refresh(refresh_token)


# get_current_session: wylogować musi się dać niezależnie od stanu konta.
@router.delete("/logout")
def logout_endpoint(user=Depends(get_current_session)):
    revoke_session(user["user_id"], user["session_id"])
    return {"message": "Wylogowano"}


@router.delete("/logout/device")
def logout_device_endpoint(session_id: Annotated[str, Header()], user=Depends(get_current_session)):
    # revoke_session sprawdza user_id, więc nie da się wylogować cudzej sesji.
    if not revoke_session(user["user_id"], session_id):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Nie znaleziono aktywnej sesji")
    return {"message": "Urządzenie wylogowane"}

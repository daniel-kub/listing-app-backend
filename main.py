from fastapi import FastAPI, BackgroundTasks, Request, Header, Depends # type: ignore
from auth.login import LoginData, login as authenticate
from auth.session import logout, logout_device, refresh, get_current_user
from auth.register import * 
from typing import Annotated
from message import email
from user.me import me, my_devices
from auth.google import GoogleLoginRequest, google_login
from auth.otp import *
app = FastAPI()


@app.post("/api/auth/login")
def login_endpoint(data: LoginData, request: Request):
    return authenticate(data, request.headers.get("user-agent"), request.client.host)
@app.post('/api/auth/register')
def register_endpoint(data:RegisterData,  background_task: BackgroundTasks):
    return register(data.login,data.password,  background_task)
@app.post("/api/auth/verify-email")
def verify_email(data: VerifyEmailData):
    return verify_email_otp(data.email, data.code)
@app.get("/api/auth/register/new-otp")
def new_register_otp_code(email:str, background_task:BackgroundTasks):
    return send_otp(email, "register", background_task)
@app.post("/api/auth/session_token")
def new_session_token(refresh_token: Annotated[str, Header()],):
    return refresh(refresh_token)
@app.get("/api/me")
def about_me(user=Depends(get_current_user)):
    return me(user)
@app.get("/api/user/devices")   
def users_device(user=Depends(get_current_user)):
    return my_devices(user)
@app.post("/api/auth/google")
def google_login_endpoint(data: GoogleLoginRequest, request: Request):
    return google_login(data, request.headers.get("user-agent"), request.client.host)
@app.post("/api/auth/reset-password")
def reset_password_endpoint(email:str, background_task:BackgroundTasks):
    return send_otp(email, "reset_password", background_task)
@app.post("/api/auth/reset-password/verify")
def verify_reset_password_endpoint(password_change: PasswordChange):
    return verify_change_password_otp(password_change.email, password_change.code, password_change.new_password)
@app.delete("/api/auth/logout")
def logout_endpoint(user=Depends(get_current_user)):
    return logout(user["session_id"])
@app.delete("/api/auth/logout/device")
def logout_device_endpoint(session_id: Annotated[str, Header()], user=Depends(get_current_user)):
    return logout_device(session_id)
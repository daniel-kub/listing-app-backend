from fastapi import FastAPI, BackgroundTasks # type: ignore
from auth.login import LoginData, login as authenticate
from auth.register import * 

app = FastAPI()


@app.post("/api/auth/login")
def login_endpoint(data: LoginData):
    return authenticate(data.login, data.password)
@app.post('/api/auth/register')
def register_endpoint(data:RegisterData,  background_task: BackgroundTasks):
    return register(data.login,data.password,  background_task)
@app.post("/api/auth/verify-email")
def verify_email(data: VerifyEmailData):
    return verify_email_otp(data.email, data.code)
@app.get("/api/auth/register/new-otp")
def new_code(email:str, background_task:BackgroundTasks):
    return resend_email_otp(email,background_task)

from fastapi import FastAPI
from auth.login import LoginData, login as authenticate

app = FastAPI()


@app.get("/")
def ping():
    return {"Hello": "World"}


@app.post("/api/auth/login")
def login_endpoint(data: LoginData):
    return authenticate(data.login, data.password)
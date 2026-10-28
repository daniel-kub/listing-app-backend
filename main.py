from fastapi import FastAPI, BackgroundTasks
from auth.login import LoginData, login as authenticate
from auth.register import RegisterData, register 

app = FastAPI()


@app.get("/")
def ping():
    return {"Hello": "World"}
@app.post("/api/auth/login")
def login_endpoint(data: LoginData):
    return authenticate(data.login, data.password)
@app.post('/api/auth/register')
def register_endpoint(data:RegisterData,  background_task: BackgroundTasks):
    return register(data.login,data.password,  background_task)
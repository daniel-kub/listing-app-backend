from pydantic import BaseModel
import db
import mysql.connector
import bcrypt
from fastapi import HTTPException, status
from message.email import register_email as mail
from fastapi import BackgroundTasks, FastAPI

class RegisterData(BaseModel):
    login: str
    password: str


def register(login: str, password: str, background_task:BackgroundTasks):
    mycursor = db.connection.cursor()
    password_hash = bcrypt.hashpw(
    password.encode("utf-8"),
    bcrypt.gensalt(),
    ).decode("utf-8")
    query = "INSERT INTO listing_app.users (email, password_hash) VALUES(%s,%s);"
    try:    
        mycursor.execute(query, (login,password_hash))
        background_task.add_task(
            mail, login, 213769
        )
        db.connection.commit()
        return {"register":"Zarejestrowano poprawnie czekaj na email"}
    except:
        db.connection.rollback()
        raise HTTPException(status_code=status.HTTP_409_CONFLICT,detail="Konto już zarejestrowane")
    
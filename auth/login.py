from pydantic import BaseModel # pyright: ignore[reportMissingImports]
import db

import bcrypt # pyright: ignore[reportMissingImports]
from fastapi import HTTPException, status # type: ignore

class LoginData(BaseModel):
    login: str
    password: str


def login(login: str, password: str):
    mycursor = db.connection.cursor()
    query = "SELECT email, password_hash, email_verified_at, is_active FROM users WHERE email = %s"
    mycursor.execute(query, (login,))
    
    myresult = mycursor.fetchone()
    if(myresult == None):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Niepoprawny login lub hasło",
            headers={"WWW-Authenticate": "Bearer"})
    mycursor.close()
    if(myresult[2] == None):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Wymagana weryfikacja emaila")
    if(myresult[3]==0):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Twoje konto zostało zbanowane")
    if(myresult[1]==''):
        raise HTTPException(status_code=status.HTTP_405_METHOD_NOT_ALLOWED,
            detail="Konto wymaga logowania poprzez platforme",
            headers={"WWW-Authenticate": "Bearer"})
    else:
        db_password= myresult[1].encode('utf-8')
        user_password = password.encode('utf-8')
        result = bcrypt.checkpw(user_password,db_password)
        if(result):
            return myresult[0]
        else:
            raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED,detail="Niepoprawny login lub hasło")

            
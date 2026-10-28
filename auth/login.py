from pydantic import BaseModel
import db
import mysql.connector
import bcrypt
from fastapi import HTTPException, status

class LoginData(BaseModel):
    login: str
    password: str


def login(login: str, password: str):
    mycursor = db.connection.cursor()
    query = "SELECT email, password_hash FROM users WHERE email = %s"
    mycursor.execute(query, (login,))
    
    myresult = mycursor.fetchone()
    if(myresult == None):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Niepoprawny login lub hasło",
            headers={"WWW-Authenticate": "Bearer"})
    mycursor.close()
    print(myresult[1])
    if(myresult[1]==None):
        raise HTTPException(status_code=status.HTTP_405_METHOD_NOT_ALLOWED,
            detail="Konto wymaga logowania poprzez platforme",
            headers={"WWW-Authenticate": "Bearer"})
    
    db_password= myresult[1].encode('utf-8')
    user_password = password.encode('utf-8')
    result = bcrypt.checkpw(user_password,db_password)
    if(result):
        return myresult[0]
    else:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED,detail="Niepoprawny login lub hasło")
    
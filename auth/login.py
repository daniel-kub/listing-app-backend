from pydantic import BaseModel
import db
import mysql.connector
import bcrypt
class LoginData(BaseModel):
    login: str
    password: str


def login(login: str, password: str):
    mycursor = db.connection.cursor()
    
    # 1. Added password to the query
    # 2. Fixed the parameter format by using a tuple: (login, password)
    query = "SELECT email, password_hash FROM users WHERE email = %s"
    mycursor.execute(query, (login,))
    
    myresult = mycursor.fetchone()
    
    # Optional: Close cursor/connection depending on your db setup
    mycursor.close()
    db_password= myresult[1].encode('utf-8')
    user_password = password.encode('utf-8')
    result = bcrypt.checkpw(user_password,db_password)
    return result
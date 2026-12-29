import jwt
from ..config import SECRET_KEY, ALGORITHM
from ..auth.models import UserModel
from ..database import DbSession
from starlette.requests import HTTPConnection
from fastapi import Depends, HTTPException, status
from sqlalchemy import select

# так то тут request должен быть типа Request, но при работе с вебсокетами возникает проблема
def get_access_from_cookie(request: HTTPConnection):
    token = request.cookies.get('access_token')
    if not token:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail='Token not found'
        )
    return token

# эта функция нужна для того чтобы при любом действии на сайте узнавать кто его делает
async def get_current_user(db: DbSession, token: str = Depends(get_access_from_cookie)): 
    try:
        payload = jwt.decode(token, SECRET_KEY, algorithms=[ALGORITHM])
    except jwt.ExpiredSignatureError:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Token expired"
        )
    except jwt.InvalidTokenError:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Token is invalid"
        )

    user_id = payload.get('sub')
    if not user_id:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Token is invalid(no sub in payload)"
        )

    query = select(UserModel).where(UserModel.id == int(user_id))
    user = (await db.execute(query)).scalars().first()

    if not user:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Token is invalid(no user with such id)"
        )
    
    return user 
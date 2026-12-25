from database import DbSession
from chat.models import ChatModel, ParticipantsModel, GroupRole
from sqlalchemy import select
from fastapi import Depends, HTTPException, status
from auth.dependencies import get_current_user

def required_roles(*allowed_roles: GroupRole):
    async def check_roles(chat_id: int, db: DbSession, current_user = Depends(get_current_user)):
        query = (
            select(ChatModel, ParticipantsModel.role)
            .join(ParticipantsModel, ParticipantsModel.chat_id == ChatModel.id)
            .where(
                ChatModel.id == chat_id,
                ParticipantsModel.user_id == current_user.id
            )
        )

        row = (await db.execute(query)).one_or_none()
        
        # если такого чата нет
        if row is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="There is no such chat or such user"
            )

        chat, role = row

        # если это личный чат
        if not chat.is_group:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="You cannot modify direct chat"
            )

        # есть ли права на действие
        if role not in allowed_roles:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="You dont have enough rights"
            )

        return chat
        
    return check_roles

# agents.md и скилы, разобраться с этим
# закоммитить
# проверить надо ли вешать уникальность на (chat_id, user_id), а то вроде гонки данных могут быть
# я могу добавить в чат пользователя, который уже в нем есть - пофиксить
# сделать ручки которые чат посоветовал
# сделать отправку сообщений через Socket 
# улучшить conn_manager, адаптировать его под множество чатов и пользователей
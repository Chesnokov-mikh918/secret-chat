from fastapi import APIRouter, Depends, HTTPException, status, Query, WebSocket, WebSocketDisconnect
from database import DbSession
from chat.schemas import CreateDirectIn, CreateGroupIn, ChangeIn, AddGroupIn, GetChatsOut
from chat.models import ChatModel, ParticipantsModel, GroupRole, MessageModel
from sqlalchemy import select, and_, join, func, delete
from auth.models import UserModel
import asyncio
from sqlalchemy.exc import IntegrityError
from chat.dependencies import required_roles
from auth.dependencies import get_current_user
from chat.conn_manager import ConnectionManager

websocket_manager = ConnectionManager()
chat_router = APIRouter()

@chat_router.post("/chats/direct", tags=["chat"])
async def create_direct_chat(
    db: DbSession, 
    data: CreateDirectIn, 
    current_user = Depends(get_current_user)):

    # Проверка на чат с самим собой
    if current_user.id == data.user_id:
        raise HTTPException(
            status_code = status.HTTP_400_BAD_REQUEST,
            detail="You cannot create a chat with yourself"
        )

    # Проверка на существование пользователя для создания чата
    query = select(UserModel).where(UserModel.id == data.user_id)
    res = (await db.execute(query)).scalars().first()

    if not res:
        raise HTTPException(
            status_code = status.HTTP_400_BAD_REQUEST,
            detail="User you are trying to chat does not exist"
        )

    # Проверка что такого диалога уже не существует
    query = (
        select(ParticipantsModel.chat_id)
        .join(ChatModel, ChatModel.id == ParticipantsModel.chat_id)
        .where(and_(ParticipantsModel.user_id.in_([data.user_id, current_user.id]), ChatModel.is_group == False))
        .group_by(ParticipantsModel.chat_id)
        .having(func.count(ParticipantsModel.user_id) == 2)
    )
           
    res = (await db.execute(query)).scalars().first()

    if res:
        return res

    largest_id = max(current_user.id, data.user_id)
    lowest_id = min(current_user.id, data.user_id)

    new_chat = ChatModel(is_group=False, name=None, direct_key=f"{lowest_id}:{largest_id}")
    # Удалять их не надо, они нужны для того чтоб через relationship автоматически данные в бд добавились
    participant_1 = ParticipantsModel(chat = new_chat, user_id = current_user.id)
    participant_2 = ParticipantsModel(chat = new_chat, user_id = data.user_id)

    # Обработка race condition при 2 запросах на создание личного чата одновременно
    db.add(new_chat)
    try:
        await db.commit()
    except IntegrityError:
        await db.rollback()
        query = select(ChatModel).where(ChatModel.direct_key == f"{lowest_id}:{largest_id}")
        res = (await db.execute(query)).scalar()

        if res:
            return res.id

        # если вдруг тут res нулевой, значит ошибка где то есть и raise чтоб она наверх всплыла в таком случае
        raise

    return new_chat.id

@chat_router.post("/chats/group", tags=["chat"])
async def create_group_chat(data: CreateGroupIn, db: DbSession, current_user = Depends(get_current_user)):
    # проверка что в списке нет нас самих
    if current_user.id in data.user_ids:
        data.user_ids.remove(current_user.id)

    # проверка не остался ли админ единственным учатсником
    if not data.user_ids:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="You cannot create a group only with yourself"
        )
    
    # проверка что все участники существуют
    query = select(UserModel.id).where(UserModel.id.in_(data.user_ids))
    res = (await db.execute(query)).scalars().all()

    if len(res) != len(data.user_ids):
        missing = set(data.user_ids) - set(res)
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Missing {len(missing)} users: {sorted(missing)}"
        )
    
    # добавление создателя с правами админа
    new_group = ChatModel(is_group=True, name=data.name)
    group_admin = ParticipantsModel(chat = new_group, user_id = current_user.id, role = GroupRole.owner)
    for i in range(len(data.user_ids)):
        ParticipantsModel(chat = new_group, user_id = data.user_ids[i])

    db.add(new_group)
    await db.commit()

    return new_group.id
# race condition если пользователь удалит свой аккаунт в промежуток с проверки на существования и db.commit()

@chat_router.patch("/chats/rename/{chat_id}", tags=["chat"])
async def change_group_name(data: ChangeIn, db: DbSession, cur_chat = Depends(required_roles(GroupRole.admin, GroupRole.owner))):
    # переименовываем если существует
    cur_chat.name = data.new_name

    await db.commit()
    return cur_chat.id

@chat_router.delete("/chats/delete/{chat_id}/{user_id}", tags=["chat"])
async def delete_user(user_id: int, chat_id: int, db: DbSession, cur_user = Depends(get_current_user)):
    # проверяем что удаляем не себя
    if cur_user.id == user_id:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="You cannot delete yourself from chat"
        )
    
    # Проверяем что есть права на изменение
    query = select(ParticipantsModel).where(
        and_(
            ParticipantsModel.chat_id == chat_id, 
            ParticipantsModel.user_id.in_([cur_user.id, user_id]) 
        )
    )
    
    users_rows = (await db.execute(query)).scalars().all()
    id_user_dict = {user.user_id: user for user in users_rows}

    request_user = id_user_dict[cur_user.id]
    del_user = id_user_dict[user_id]

    if not request_user:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="There is no such chat or such user"
        )

    if not del_user:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="User you are trying to delete not found"
        )

    if request_user.role not in (GroupRole.admin, GroupRole.owner) or del_user.role == GroupRole.admin:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="You dont have enough rights for this action"
        )

    # удаляем
    await db.delete(del_user)
    await db.commit()

    return chat_id

@chat_router.post("/chats/add/{chat_id}/", tags=["chat"])
async def add_users_to_group(chat_id: int, data: AddGroupIn, db: DbSession, cur_chat = Depends(required_roles(GroupRole.owner, GroupRole.admin))):
    # находим нужный чат
    query = select(ParticipantsModel).where(ParticipantsModel.chat_id == chat_id)
    chat_rows = (await db.execute(query)).scalars().all()

    # надо обработать есть ли этот пользователь в чате уже
    members = [u.user_id for u in chat_rows]
    new_users = [id for id in data.users_ids if id not in members]

    # если new_users пустой то всех уже добавили нет смысла в дальнейших действиях
    if not new_users:
        return chat_id

    # существует ли пользователь с добавляемым айди
    query = select(UserModel.id).where(UserModel.id.in_(new_users))
    found = (await db.execute(query)).scalars().all()

    missing = set(new_users) - set(found)
    if missing:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Users you want to add does not exist"
        )
    
    # проверка не пытаемся ли мы добавить самого себя уже включена выше

    # добавлем всех пользователей
    db.add_all([ParticipantsModel(chat_id = chat_id, user_id = uid) for uid in new_users])

    await db.commit()
    return chat_id

@chat_router.get("/chats/get_chats", tags=["chat"], response_model=list[GetChatsOut])
async def get_user_chats(db: DbSession, cur_user = Depends(get_current_user)):
    query = (
        select(ChatModel)
        .join(ParticipantsModel, ParticipantsModel.chat_id == ChatModel.id)
        .where(ParticipantsModel.user_id == cur_user.id)
    )

    res = (await db.execute(query)).scalars().all()
    return res

# тут можно оптимизировать потом, делаем лишний запрос на последнюю страницу истории
@chat_router.get("/chats/{chat_id}/get_messages", tags=["chat"])
async def get_messages(chat_id: int, db: DbSession, limit: int = Query(default=50, ge=1, le=100), last_message_loaded: int = Query(default=None, ge=0), cur_user = Depends(get_current_user)):
    # состоит ли запрашивающий в этом чате
    membership_query = (
        select(ParticipantsModel.id)
        .where(ParticipantsModel.user_id == cur_user.id, ParticipantsModel.chat_id == chat_id)
    )

    result_member = (await db.execute(membership_query)).scalars().all()

    if not result_member:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail = "Chat not found or you are not its member"
        )
    
    # сообщения надо прогружать сверху вниз, от 200 до 150, а не от 0 до 50
    query = (
        select(MessageModel.id, MessageModel.content)
        .where(MessageModel.chat_id == chat_id)
    )

    # берем чисто меньшие айдишники, большие уже обработали
    if last_message_loaded is not None:
        query = query.where(MessageModel.id < last_message_loaded)

    query = query.order_by(MessageModel.id.desc()).limit(limit=limit)
    rows = (await db.execute(query)).all()  

    # пограничный случай, когда осталось < limit сообщений в истории
    if len(rows) == limit:
        last_message_loaded = rows[-1][0]
    else:
        last_message_loaded = None  
    
    return {
        "items" : [ 
            {"id": message_id, "content": content} 
            for message_id, content in rows
        ],
        "next_cursor": last_message_loaded 
    }

@chat_router.websocket("/ws/{chat_id}")
async def websocket_endpoint(websocket: WebSocket, chat_id: int, db: DbSession, cur_user = Depends(get_current_user)):
    # надо проверить что этот пользователь действительно есть в чате
    query = (
        select(ParticipantsModel)
        .where(
            ParticipantsModel.user_id == cur_user.id,
            ParticipantsModel.chat_id == chat_id
        )
    )

    res = (await db.execute(query)).all()
    if not res:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail='There is no such chat or such user in it'
        )

    # если все норм подключаемся
    await websocket_manager.connect(chat_id, websocket)
    await websocket_manager.send_message(f"User {cur_user.id} added to chat", chat_id)

    try:
        while True:
            data = await websocket.receive_text()

            # сохраняем сообщение в бд перед отправкой
            db.add(MessageModel(content=data, chat_id=chat_id, sender_id=cur_user.id))
            await db.commit()

            await websocket_manager.send_message(f"{cur_user.id}: {data}", chat_id)
    except WebSocketDisconnect:
        websocket_manager.disconnect(chat_id, websocket)
        await websocket_manager.send_message(f"User {cur_user.id} left the chat", chat_id)

    

# Написать 3 новые ручки (добавление в чат, удалить группу, смена прав и роли участника(сделать главой кого то))

# add_user_to_group
# get_messages
# send_message
# chat_history
# вынести всю парашу с проверками в отдельную зависимость

# завтра пишу вынос в зависимость всех проверок на права
# завтра пишу ручки get messages, get history(учтонить у клода)
# завтра настраиваю ии агента
# замена владельца в чате (админ может делать)


# const chatId = 42;
# const socket = new WebSocket(`ws://${location.host}/ws/${chatId}`);

# socket.onopen = () => console.log("Подключились");
# socket.onmessage = ({ data }) => console.log("Получено:", data);
# socket.onclose = ({ code }) => console.log("Соединение закрыто:", code);
# socket.onerror = (error) => console.log("Ошибка WebSocket:", error);

# socket.send("Привет из первой вкладки");

# new_tasks important
# разобраться с алембик и сделать миграцию для поля created_at
# проверить сохраняются ли сообщения в бд
# проверить что get_messages работает
# запушить в гит
# из чата посмотреть следующие цели, но если вкратце то надо сделать интерфейс и рабочую версию хотя бы какую-то
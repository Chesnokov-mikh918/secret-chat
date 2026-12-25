from fastapi import WebSocket, HTTPException, status

class ConnectionManager:
    def __init__(self):
        # active_connections = {chat_id : {WebSocket1, Websocket2, ...}}
        self.active_connections: dict[int, set[WebSocket]] = {}

    async def connect(self, chat_id: int, websocket: WebSocket):
        await websocket.accept()
        if chat_id not in self.active_connections:
            self.active_connections[chat_id] = set()
        self.active_connections[chat_id].add(websocket)

    # если клиент вышел из чата например
    def disconnect(self, chat_id: int, websocket: WebSocket):
        if chat_id not in self.active_connections:
            return

        # discard удаляет из множества, а если элемента нет то не кидает ошибку
        self.active_connections[chat_id].discard(websocket)

    # если клиента удалили из чата например
    async def force_disconnect(self, chat_id: int, websocket: WebSocket):
        try:
            await websocket.close()
        finally:
            self.disconnect(chat_id=chat_id, websocket=websocket)

    async def send_message(self, message: str, chat_id: int):
        if chat_id not in self.active_connections:
            return

        # тут есть проблема если много людей, потом пофиксить
        for connection in self.active_connections[chat_id]:
            await connection.send_text(message)

    # отправка сообщения определенному сокету
    # async def send_personal_message(self, message: str, websocket: WebSocket):
    #     await websocket.send_text(message)

    # # отправка сообщения всем сокетам
    # async def broadcast_message(self, message: str):
    #     for connection in self.active_connections:
    #         await connection.send_text(message)


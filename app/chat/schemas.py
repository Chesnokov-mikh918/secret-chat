from ..auth.schemas import Base
from typing import List, Annotated
from pydantic import AfterValidator, PositiveInt, StringConstraints, Field
from datetime import datetime

MAX_USERS=999
MIN_USERS=1
MIN_NAME_GROUP = 1
MAX_NAME_GROUP = 50

# тут потом мб поменять надо int на PositiveInt
def validate_user_ids(arr: List[int]):
    # убираем дубликаты путем создания словаря с ключами
    unique_ids = list((dict.fromkeys(arr)).keys())
        
    if len(unique_ids) < MIN_USERS or len(unique_ids) > MAX_USERS:
        raise ValueError('incorrect users count')

    return unique_ids

class CreateDirectIn(Base):
    user_id: PositiveInt

class ChangeIn(Base):
    new_name: str = Field(min_length=1, max_length=255)

class AddGroupIn(Base):
    users_ids: Annotated[List[PositiveInt], AfterValidator(validate_user_ids)]

class GetChatsOut(Base):
    id: int
    is_group: bool
    name: str | None
    created_at: datetime

class CreateGroupIn(Base):
    name: Annotated[str, StringConstraints(strip_whitespace=True,min_length=MIN_NAME_GROUP,max_length=MAX_NAME_GROUP)] 
    user_ids: Annotated[List[PositiveInt], AfterValidator(validate_user_ids)]

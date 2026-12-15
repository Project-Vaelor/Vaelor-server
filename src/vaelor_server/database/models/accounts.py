from sqlalchemy import Integer, String
from sqlalchemy.orm import Mapped, mapped_column

from vaelor_server.database.models.base import BaseModel


class AccountsModel(BaseModel):
    __tablename__ = "Accounts"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    username: Mapped[str] = mapped_column(String(128), unique=True, index=True)
    password: Mapped[str] = mapped_column(String(256))
    access_level: Mapped[int] = mapped_column(Integer, default=1)

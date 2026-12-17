from sqlalchemy import Float, ForeignKey, Integer, String
from sqlalchemy.orm import Mapped, mapped_column

from vaelor_server.database.models.base import BaseModel


class CharactersModel(BaseModel):
    __tablename__ = "Characters"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    account_id: Mapped[int] = mapped_column(
        ForeignKey("Accounts.id", ondelete="CASCADE"), index=True
    )
    name: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    name_key: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    level: Mapped[int] = mapped_column(Integer, default=1)

    position_x: Mapped[float] = mapped_column(
        Float, nullable=False, default=0.0, server_default="0"
    )
    position_y: Mapped[float] = mapped_column(
        Float, nullable=False, default=0.0, server_default="0"
    )
    position_z: Mapped[float] = mapped_column(
        Float, nullable=False, default=0.0, server_default="0"
    )

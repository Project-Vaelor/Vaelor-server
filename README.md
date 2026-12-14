# server

```
uv sync --all-groups
uv run vaelor-server
```

Миграции (alembic):

```
uv run alembic upgrade head
uv run alembic revision --autogenerate -m "название"
```

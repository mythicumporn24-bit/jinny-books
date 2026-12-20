from sqlalchemy import create_engine
from sqlalchemy.orm import DeclarativeBase, sessionmaker

from .config import settings


class Base(DeclarativeBase):
    pass


def make_engine(url: str):
    kwargs = {}
    if url.startswith("sqlite"):
        kwargs["connect_args"] = {"check_same_thread": False}
    if url.startswith("postgres://"):
        url = "postgresql+psycopg://" + url[len("postgres://"):]
    elif url.startswith("postgresql://"):
        url = "postgresql+psycopg://" + url[len("postgresql://"):]
    return create_engine(url, pool_pre_ping=True, **kwargs)


engine = make_engine(settings.database_url)
SessionLocal = sessionmaker(bind=engine, expire_on_commit=False)


def init_db(eng=None):
    from . import models  # noqa: F401  (register tables)
    if settings.database_url.startswith("sqlite"):
        settings.files_dir.mkdir(parents=True, exist_ok=True)
        from pathlib import Path
        p = settings.database_url.replace("sqlite:///", "")
        Path(p).parent.mkdir(parents=True, exist_ok=True)
    Base.metadata.create_all(eng or engine)

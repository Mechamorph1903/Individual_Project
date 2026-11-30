# database.py
from sqlalchemy import create_engine, event
from sqlalchemy.orm import DeclarativeBase, sessionmaker

engine = create_engine(
    # Endpoints are plain `def`, so FastAPI runs requests in parallel threads.
    # timeout: wait up to 15 s for SQLite's single write lock instead of failing.
    "sqlite:///./images.db", connect_args={"check_same_thread": False, "timeout": 15}
)


@event.listens_for(engine, "connect")
def enableForeignKeys(dbapiConnection, connectionRecord):
    cursor = dbapiConnection.cursor()
    cursor.execute("PRAGMA foreign_keys=ON")
    cursor.close()


SessionLocal = sessionmaker(bind=engine)


class Base(DeclarativeBase):
    pass

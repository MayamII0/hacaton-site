from sqlalchemy import create_engine, MetaData
from sqlalchemy.ext.declarative import declarative_base
from sqlalchemy.orm import sessionmaker
import os

# Путь к базе данных SQLite
BASE_DIR = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
DATABASE_PATH = os.path.join(BASE_DIR, "geo_anomaly.db")
DATABASE_URL = f"sqlite:///{DATABASE_PATH}"

# Создаем движок SQLAlchemy для SQLite
engine = create_engine(
    DATABASE_URL,
    connect_args={"check_same_thread": False},  # Важно для SQLite
    echo=True  # Показывать SQL-запросы в консоли (можно убрать в продакшене)
)

# Создаем фабрику сессий
SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)

# Базовый класс для моделей
Base = declarative_base()
metadata = MetaData()

# Dependency для FastAPI
def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
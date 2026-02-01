from pydantic import BaseModel
import os

class Settings(BaseModel):
    # Для SQLite используем файловый путь
    DATABASE_URL: str = None
    SECRET_KEY: str = "dev-secret-key-change-me"
    DEBUG: bool = True
    
    def __init__(self, **kwargs):
        super().__init__(**kwargs)
        if not self.DATABASE_URL:
            # Автоматически определяем путь к SQLite базе
            BASE_DIR = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
            self.DATABASE_URL = f"sqlite:///{os.path.join(BASE_DIR, 'geo_anomaly.db')}"

settings = Settings()
"""
Geo Anomaly Detector - FastAPI сервер
Усовершенствованная версия с улучшенной архитектурой, логированием и обработкой ошибок
"""

import os
import sys
import logging
from pathlib import Path
from contextlib import asynccontextmanager
from typing import Dict, Any

from fastapi import FastAPI, HTTPException, status
from fastapi.staticfiles import StaticFiles
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse
from fastapi.exceptions import RequestValidationError
from fastapi.openapi.utils import get_openapi
from starlette.exceptions import HTTPException as StarletteHTTPException
import uvicorn

# Настройка логирования
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s - %(name)s - %(levelname)s - %(message)s",
    handlers=[
        logging.StreamHandler(),
        logging.FileHandler("app.log", encoding="utf-8")
    ]
)
logger = logging.getLogger(__name__)

# Создание необходимых директорий
def create_directories():
    """Создание структуры директорий приложения"""
    directories = [
        "app/static",
        "app/static/css",
        "app/static/js",
        "app/static/images",
        "app/uploads",
        "app/uploads/raw",
        "app/uploads/processed",
        "app/logs",
        "data/raw",
        "data/processed",
        "data/exports",
        "temp"
    ]
    
    for directory in directories:
        Path(directory).mkdir(parents=True, exist_ok=True)
        logger.info(f"Создана директория: {directory}")

# Создание начального HTML интерфейса
def create_initial_html():
    """Создание начального HTML файла если его нет"""
    index_path = "app/static/index.html"
    css_path = "app/static/css/styles.css"
    js_path = "app/static/js/app.js"
    
    # Создаем HTML
    if not os.path.exists(index_path):
        html_content = """<!DOCTYPE html>
<html lang="ru">
<head>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
    <title>Geo Anomaly Detector</title>
    <link rel="stylesheet" href="https://cdnjs.cloudflare.com/ajax/libs/font-awesome/6.4.0/css/all.min.css">
    <link rel="preconnect" href="https://fonts.googleapis.com">
    <link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>
    <link href="https://fonts.googleapis.com/css2?family=Inter:wght@300;400;500;600;700&display=swap" rel="stylesheet">
    <style>
        * { margin: 0; padding: 0; box-sizing: border-box; font-family: 'Inter', sans-serif; }
        body { background: linear-gradient(135deg, #667eea 0%, #764ba2 100%); min-height: 100vh; padding: 20px; }
        .container { max-width: 1200px; margin: 0 auto; background: white; border-radius: 20px; box-shadow: 0 20px 60px rgba(0,0,0,0.3); overflow: hidden; min-height: 90vh; }
        header { background: linear-gradient(135deg, #1a2980 0%, #26d0ce 100%); color: white; padding: 40px; text-align: center; }
        .content { padding: 60px 40px; text-align: center; }
        h1 { font-size: 3rem; margin-bottom: 20px; }
        p { font-size: 1.2rem; color: #666; margin-bottom: 30px; }
        .status { background: #4CAF50; color: white; padding: 10px 20px; border-radius: 50px; display: inline-flex; align-items: center; gap: 10px; margin-bottom: 30px; }
        .links { display: flex; gap: 20px; justify-content: center; flex-wrap: wrap; margin-top: 40px; }
        .link { background: #4361ee; color: white; padding: 15px 30px; border-radius: 10px; text-decoration: none; display: flex; align-items: center; gap: 10px; transition: transform 0.3s; }
        .link:hover { transform: translateY(-5px); background: #3a56d4; }
        .link i { font-size: 1.5rem; }
    </style>
</head>
<body>
    <div class="container">
        <header>
            <h1>🚀 Geo Anomaly Detector</h1>
            <p>Система мониторинга земной поверхности в реальном времени</p>
        </header>
        <div class="content">
            <div class="status">
                <div style="width: 12px; height: 12px; background: white; border-radius: 50%; animation: pulse 2s infinite;"></div>
                <span>Сервер запущен и работает</span>
            </div>
            <h2>Добро пожаловать в систему мониторинга</h2>
            <p>Используйте ссылки ниже для доступа к различным частям системы</p>
            <div class="links">
                <a href="/docs" class="link"><i class="fas fa-book"></i> Документация API</a>
                <a href="/redoc" class="link"><i class="fas fa-scroll"></i> Альтернативная документация</a>
                <a href="/health" class="link"><i class="fas fa-heartbeat"></i> Проверка здоровья</a>
                <a href="/api-docs" class="link"><i class="fas fa-code"></i> Swagger UI</a>
            </div>
            <div style="margin-top: 60px; padding: 30px; background: #f8f9fa; border-radius: 15px; text-align: left;">
                <h3><i class="fas fa-info-circle"></i> Информация о системе</h3>
                <p><strong>Версия:</strong> 2.0.0</p>
                <p><strong>Статус:</strong> 🟢 Работает</p>
                <p><strong>API Endpoints:</strong> Доступны через /docs</p>
                <p><strong>База данных:</strong> SQLite (в памяти)</p>
            </div>
        </div>
    </div>
    <script>
        // Анимация пульсации
        const style = document.createElement('style');
        style.textContent = `
            @keyframes pulse {
                0% { opacity: 1; }
                50% { opacity: 0.5; }
                100% { opacity: 1; }
            }
        `;
        document.head.appendChild(style);
    </script>
</body>
</html>"""
        
        with open(index_path, "w", encoding="utf-8") as f:
            f.write(html_content)
        logger.info("Создан начальный HTML файл")
    
    # Создаем CSS файл
    if not os.path.exists(css_path):
        with open(css_path, "w", encoding="utf-8") as f:
            f.write("/* Основные стили будут загружены динамически */")
        logger.info("Создан CSS файл")
    
    # Создаем JS файл
    if not os.path.exists(js_path):
        with open(js_path, "w", encoding="utf-8") as f:
            f.write("console.log('Geo Anomaly Detector initialized');")
        logger.info("Создан JS файл")

# Кастомная конфигурация OpenAPI
def custom_openapi():
    if app.openapi_schema:
        return app.openapi_schema
    
    openapi_schema = get_openapi(
        title="Geo Anomaly Detector API",
        version="2.0.0",
        description="""
        ## 🌍 REST API для системы обнаружения гео-аномалий
        
        **Основные возможности:**
        
        - 📡 Загрузка и анализ спутниковых снимков
        - 🔍 Обнаружение аномалий (пожары, вырубки, свалки и т.д.)
        - 📊 Мониторинг в реальном времени
        - 📈 Статистика и отчеты
        
        ### Эндпоинты:
        
        - `POST /api/images/upload` - Загрузка изображений
        - `GET /api/anomalies` - Получение списка аномалий
        - `POST /api/analysis` - Запуск анализа
        - `GET /api/statistics` - Статистика системы
        
        ### Авторизация:
        
        Система использует Bearer токены для аутентификации.
        """,
        routes=app.routes,
    )
    
    # Добавляем теги для группировки
    openapi_schema["tags"] = [
        {
            "name": "images",
            "description": "Операции с изображениями и загрузка данных"
        },
        {
            "name": "anomalies",
            "description": "Работа с обнаруженными аномалиями"
        },
        {
            "name": "analysis",
            "description": "Анализ данных и алгоритмы обнаружения"
        },
        {
            "name": "statistics",
            "description": "Статистика и метрики системы"
        },
        {
            "name": "system",
            "description": "Информация о системе и здоровье"
        }
    ]
    
    # Добавляем информацию о серверах
    openapi_schema["servers"] = [
        {
            "url": "http://localhost:8000",
            "description": "Локальный сервер разработки"
        },
        {
            "url": "https://api.geo-detector.com",
            "description": "Продакшен сервер"
        }
    ]
    
    # Добавляем схемы безопасности
    openapi_schema["components"]["securitySchemes"] = {
        "BearerAuth": {
            "type": "http",
            "scheme": "bearer",
            "bearerFormat": "JWT",
            "description": "Введите ваш JWT токен в формате: Bearer <token>"
        }
    }
    
    app.openapi_schema = openapi_schema
    return app.openapi_schema

# Lifespan менеджер
@asynccontextmanager
async def lifespan(app: FastAPI):
    """
    Управление жизненным циклом приложения
    """
    # Запуск приложения
    logger.info("🚀 Запуск Geo Anomaly Detector...")
    logger.info("📁 Создание структуры директорий...")
    create_directories()
    create_initial_html()
    
    # Инициализация БД
    try:
        from app.core.databace import Base, engine
        from app.models import image, anomaly
        Base.metadata.create_all(bind=engine)
        logger.info("✅ База данных инициализирована")
    except Exception as e:
        logger.error(f"❌ Ошибка инициализации БД: {e}")
    
    # Инициализация кэша (если нужно)
    logger.info("⚡ Инициализация кэша...")
    
    yield  # Приложение работает
    
    # Завершение работы
    logger.info("🛑 Завершение работы приложения...")
    # Очистка ресурсов

# Создание приложения FastAPI
app = FastAPI(
    title="Geo Anomaly Detector",
    description="Система мониторинга и обнаружения гео-аномалий",
    version="2.0.0",
    openapi_url="/api/openapi.json",
    docs_url="/docs",
    redoc_url="/redoc",
    lifespan=lifespan,
    contact={
        "name": "Команда разработки",
        "email": "support@geo-detector.com",
        "url": "https://geo-detector.com"
    },
    license_info={
        "name": "MIT",
        "url": "https://opensource.org/licenses/MIT"
    }
)

# Применяем кастомную схему OpenAPI
app.openapi = custom_openapi

# Middleware
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],  # В продакшене заменить на конкретные домены
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
    expose_headers=["*"]
)

# GZip сжатие для больших ответов
app.add_middleware(GZipMiddleware, minimum_size=1000)

# Request ID middleware
@app.middleware("http")
async def add_request_id(request, call_next):
    import uuid
    request_id = str(uuid.uuid4())
    request.state.request_id = request_id
    
    response = await call_next(request)
    response.headers["X-Request-ID"] = request_id
    return response

# Статические файлы
app.mount("/static", StaticFiles(directory="app/static", html=True), name="static")

# Кастомные обработчики ошибок
@app.exception_handler(HTTPException)
async def http_exception_handler(request, exc: HTTPException):
    """Обработчик HTTP исключений"""
    logger.warning(f"HTTP ошибка {exc.status_code}: {exc.detail}")
    
    return JSONResponse(
        status_code=exc.status_code,
        content={
            "error": {
                "code": exc.status_code,
                "message": exc.detail,
                "request_id": request.state.request_id,
                "timestamp": "2023-09-15T12:00:00Z"
            }
        }
    )

@app.exception_handler(RequestValidationError)
async def validation_exception_handler(request, exc: RequestValidationError):
    """Обработчик ошибок валидации"""
    logger.warning(f"Ошибка валидации: {exc}")
    
    return JSONResponse(
        status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
        content={
            "error": {
                "code": 422,
                "message": "Ошибка валидации данных",
                "details": exc.errors(),
                "request_id": request.state.request_id
            }
        }
    )

@app.exception_handler(Exception)
async def global_exception_handler(request, exc: Exception):
    """Глобальный обработчик исключений"""
    logger.error(f"Необработанная ошибка: {exc}", exc_info=True)
    
    return JSONResponse(
        status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
        content={
            "error": {
                "code": 500,
                "message": "Внутренняя ошибка сервера",
                "request_id": request.state.request_id,
                "timestamp": "2023-09-15T12:00:00Z"
            }
        }
    )

# Основные маршруты
@app.get("/", response_class=HTMLResponse)
async def root():
    """Корневой маршрут - главная страница"""
    return FileResponse("app/static/index.html")

@app.get("/health")
async def health_check():
    """Проверка здоровья системы"""
    import sqlite3
    import psutil
    
    health_status = {
        "status": "healthy",
        "timestamp": "2023-09-15T12:00:00Z",
        "version": "2.0.0",
        "components": {}
    }
    
    try:
        # Проверка БД
        conn = sqlite3.connect('geo_detector.db')
        cursor = conn.cursor()
        cursor.execute("SELECT 1")
        health_status["components"]["database"] = {
            "status": "healthy",
            "type": "SQLite"
        }
        conn.close()
    except Exception as e:
        health_status["components"]["database"] = {
            "status": "unhealthy",
            "error": str(e)
        }
        health_status["status"] = "degraded"
    
    # Системные метрики
    health_status["system"] = {
        "cpu_percent": psutil.cpu_percent(),
        "memory_percent": psutil.virtual_memory().percent,
        "disk_usage": psutil.disk_usage('/').percent
    }
    
    return health_status

@app.get("/api/status")
async def api_status():
    """Статус API"""
    return {
        "api": "Geo Anomaly Detector API",
        "version": "2.0.0",
        "status": "operational",
        "uptime": "24h",
        "endpoints": {
            "total": len(app.routes),
            "active": len([r for r in app.routes if hasattr(r, "methods")])
        }
    }

@app.get("/api/docs")
async def api_docs_redirect():
    """Перенаправление на документацию"""
    from fastapi.responses import RedirectResponse
    return RedirectResponse(url="/docs")

# Динамическая загрузка API роутеров
def load_api_routers():
    """Динамическая загрузка API роутеров"""
    api_modules = [
        ("app.api.images", "images"),
        ("app.api.analysis", "analysis"),
        ("app.api.anomalies", "anomalies"),
        ("app.api.statistics", "statistics")
    ]
    
    loaded_routers = []
    
    for module_path, router_name in api_modules:
        try:
            module = __import__(module_path, fromlist=[router_name])
            router = getattr(module, "router", None)
            
            if router:
                app.include_router(router, prefix="/api", tags=[router_name])
                loaded_routers.append(router_name)
                logger.info(f"✅ Загружен роутер: {router_name}")
            else:
                logger.warning(f"⚠️ Роутер не найден в модуле: {module_path}")
                
        except ImportError as e:
            logger.warning(f"⚠️ Не удалось импортировать модуль {module_path}: {e}")
        except Exception as e:
            logger.error(f"❌ Ошибка загрузки роутера {router_name}: {e}")
    
    return loaded_routers

# Загружаем API роутеры
loaded_routers = load_api_routers()

# Запуск сервера
if __name__ == "__main__":
    # Конфигурация сервера
    config = {
        "host": "0.0.0.0",
        "port": 8000,
        "reload": True,
        "reload_dirs": ["app"],
        "log_level": "info",
        "access_log": True,
        "workers": 1  # Для разработки, в продакшене можно увеличить
    }
    
    # Информация для разработчика
    print("\n" + "="*60)
    print("🌍 Geo Anomaly Detector Server")
    print("="*60)
    print(f"Версия: 2.0.0")
    print(f"Загружено роутеров: {len(loaded_routers)}")
    print(f"API Endpoints: {len(app.routes)}")
    print("\n🔗 Ссылки для доступа:")
    print(f"  👉 Локальный адрес: http://localhost:{config['port']}")
    print(f"  👉 Сеть: http://{config['host']}:{config['port']}")
    print(f"  📚 Документация: http://localhost:{config['port']}/docs")
    print(f"  📖 Redoc: http://localhost:{config['port']}/redoc")
    print(f"  🩺 Проверка здоровья: http://localhost:{config['port']}/health")
    print(f"  🚀 API статус: http://localhost:{config['port']}/api/status")
    print("\n📁 Структура:")
    print(f"  Статические файлы: app/static/")
    print(f"  Загрузки: app/uploads/")
    print(f"  Логи: app.log")
    print("\n" + "="*60)
    print("Нажмите Ctrl+C для остановки сервера")
    print("="*60 + "\n")
    
    try:
        uvicorn.run(
            "app.main:app",
            host=config["host"],
            port=config["port"],
            reload=config["reload"],
            reload_dirs=config["reload_dirs"],
            log_level=config["log_level"],
            access_log=config["access_log"],
            workers=config["workers"]
        )
    except KeyboardInterrupt:
        print("\n\n🛑 Сервер остановлен пользователем")
    except Exception as e:
        logger.error(f"❌ Критическая ошибка запуска сервера: {e}")
        sys.exit(1)
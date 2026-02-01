from fastapi import APIRouter, UploadFile, File, HTTPException, Depends, Form
from sqlalchemy.orm import Session
import shutil
import os
from datetime import datetime
from typing import List, Optional
import uuid

from app.core.databace import get_db
from app.models.image import SatelliteImage
from app.schemas.image import ImageResponse
from app.services.image_loader import ImageLoader

router = APIRouter(prefix="/images", tags=["images"])

@router.post("/upload", response_model=ImageResponse)
async def upload_image(
    file: UploadFile = File(...),
    date_captured: Optional[datetime] = Form(None),
    db: Session = Depends(get_db)
):
    """Загрузка спутникового снимка"""
    # Генерируем уникальное имя файла
    file_extension = os.path.splitext(file.filename)[1]
    unique_filename = f"{uuid.uuid4()}{file_extension}"
    filepath = f"data/raw/{unique_filename}"
    
    # Создаем директорию, если не существует
    os.makedirs(os.path.dirname(filepath), exist_ok=True)
    
    # Сохраняем файл
    try:
        with open(filepath, "wb") as buffer:
            shutil.copyfileobj(file.file, buffer)
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"File save error: {str(e)}")
    
    # Получаем метаданные
    try:
        metadata = ImageLoader.get_image_metadata(filepath)
    except Exception as e:
        metadata = {}
    
    # Создаем запись в БД
    db_image = SatelliteImage(
        filename=unique_filename,
        filepath=filepath,
        date_captured=date_captured or datetime.now(),
        resolution=metadata.get('resolution', 1.0),
        width=metadata.get('width', 0),
        height=metadata.get('height', 0),
        coordinates=metadata.get('coordinates')
    )
    
    try:
        db.add(db_image)
        db.commit()
        db.refresh(db_image)
        return db_image
    except Exception as e:
        db.rollback()
        # Удаляем файл если запись в БД не удалась
        if os.path.exists(filepath):
            os.remove(filepath)
        raise HTTPException(status_code=500, detail=f"Database error: {str(e)}")

@router.get("/", response_model=List[ImageResponse])
def get_images(db: Session = Depends(get_db)):
    """Получение списка всех изображений"""
    return db.query(SatelliteImage).order_by(SatelliteImage.created_at.desc()).all()

@router.get("/{image_id}", response_model=ImageResponse)
def get_image(image_id: int, db: Session = Depends(get_db)):
    """Получение конкретного изображения"""
    image = db.query(SatelliteImage).filter(SatelliteImage.id == image_id).first()
    if not image:
        raise HTTPException(status_code=404, detail="Image not found")
    return image
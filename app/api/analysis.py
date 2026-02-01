from fastapi import APIRouter, HTTPException, Depends, BackgroundTasks, Query
from sqlalchemy.orm import Session
import os
import json
from typing import List, Optional
from datetime import datetime

from app.core.databace import get_db
from app.models.image import SatelliteImage
from app.models.anomaly import Anomaly
from app.services.analizer import ImageAnalyzer
from app.services.image_loader import ImageLoader
from app.schemas.anomaly import AnomalyResponse, AnomalyCreate

router = APIRouter(prefix="/analysis", tags=["analysis"])
analyzer = ImageAnalyzer()
image_loader = ImageLoader()

@router.post("/analyze/{image_id}")
async def analyze_image(
    image_id: int,
    reference_id: Optional[int] = None,
    background_tasks: BackgroundTasks = None,
    db: Session = Depends(get_db)
):
    """Анализ изображения на аномалии"""
    # Получаем изображение из БД
    image = db.query(SatelliteImage).filter(SatelliteImage.id == image_id).first()
    if not image:
        raise HTTPException(status_code=404, detail="Image not found")
    
    reference_image = None
    if reference_id:
        reference_image = db.query(SatelliteImage).filter(SatelliteImage.id == reference_id).first()
        if not reference_image:
            raise HTTPException(status_code=404, detail="Reference image not found")
    
    if background_tasks:
        # Запускаем в фоне
        background_tasks.add_task(
            perform_analysis,
            image.id,
            reference_id,
            db
        )
        return {
            "message": "Analysis started in background",
            "image_id": image_id,
            "reference_id": reference_id,
            "status": "processing"
        }
    else:
        # Синхронный анализ
        return perform_analysis_sync(image_id, reference_id, db)

def perform_analysis(image_id: int, reference_id: Optional[int], db: Session):
    """Фоновая задача анализа"""
    image = db.query(SatelliteImage).filter(SatelliteImage.id == image_id).first()
    if not image:
        return
    
    reference_path = None
    if reference_id:
        ref_image = db.query(SatelliteImage).filter(SatelliteImage.id == reference_id).first()
        if ref_image:
            reference_path = ref_image.filepath
    
    try:
        # Выполняем анализ
        results = analyzer.analyze_single_image(image.filepath, reference_path)
        
        # Сохраняем аномалии в БД
        for anomaly_data in results.get("anomalies", []):
            anomaly = Anomaly(
                image_id=image_id,
                anomaly_type=anomaly_data["type"],
                confidence=anomaly_data["confidence"],
                latitude=anomaly_data["location"]["latitude"],
                longitude=anomaly_data["location"]["longitude"],
                bbox=json.dumps(anomaly_data["location"]["bbox"]),
                area=anomaly_data.get("area", 0),
                description=anomaly_data.get("description", "")
            )
            db.add(anomaly)
        
        db.commit()
        
        # Обновляем изображение с результатами
        image.analysis_results = json.dumps({
            "analysis_date": datetime.now().isoformat(),
            "total_anomalies": len(results.get("anomalies", [])),
            "change_statistics": results.get("change_statistics", {})
        })
        db.commit()
        
        print(f"✅ Analysis completed for image {image_id}")
        
    except Exception as e:
        print(f"❌ Analysis error for image {image_id}: {e}")
        db.rollback()

def perform_analysis_sync(image_id: int, reference_id: Optional[int], db: Session):
    """Синхронный анализ с возвратом результатов"""
    image = db.query(SatelliteImage).filter(SatelliteImage.id == image_id).first()
    if not image:
        raise HTTPException(status_code=404, detail="Image not found")
    
    reference_path = None
    if reference_id:
        ref_image = db.query(SatelliteImage).filter(SatelliteImage.id == reference_id).first()
        if ref_image:
            reference_path = ref_image.filepath
    
    try:
        results = analyzer.analyze_single_image(image.filepath, reference_path)
        
        # Возвращаем результаты без сохранения в БД
        return {
            "image_id": image_id,
            "filename": image.filename,
            "analysis_date": datetime.now().isoformat(),
            "results": results,
            "status": "completed"
        }
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Analysis error: {str(e)}")

@router.post("/batch-analyze")
async def batch_analyze(
    image_ids: List[int] = Query(...),
    db: Session = Depends(get_db)
):
    """Пакетный анализ нескольких изображений"""
    results = []
    
    for image_id in image_ids:
        image = db.query(SatelliteImage).filter(SatelliteImage.id == image_id).first()
        if image:
            try:
                analysis_result = analyzer.analyze_single_image(image.filepath)
                results.append({
                    "image_id": image_id,
                    "filename": image.filename,
                    "anomalies_found": len(analysis_result.get("anomalies", [])),
                    "status": "success"
                })
            except Exception as e:
                results.append({
                    "image_id": image_id,
                    "filename": image.filename if image else "unknown",
                    "error": str(e),
                    "status": "failed"
                })
    
    return {
        "total_images": len(image_ids),
        "successful": len([r for r in results if r["status"] == "success"]),
        "failed": len([r for r in results if r["status"] == "failed"]),
        "results": results
    }

@router.get("/stats")
async def get_analysis_stats(
    days: int = Query(30, ge=1, le=365),
    db: Session = Depends(get_db)
):
    """Получение статистики анализа"""
    from sqlalchemy import func, Date
    
    # Подсчет аномалий по типам
    anomalies_by_type = db.query(
        Anomaly.anomaly_type,
        func.count(Anomaly.id).label('count')
    ).group_by(Anomaly.anomaly_type).all()
    
    # Аномалии по дням
    anomalies_by_day = db.query(
        func.cast(Anomaly.detected_at, Date).label('date'),
        func.count(Anomaly.id).label('count')
    ).group_by(func.cast(Anomaly.detected_at, Date)).order_by(func.cast(Anomaly.detected_at, Date).desc()).limit(days).all()
    
    # Общая статистика
    total_images = db.query(func.count(SatelliteImage.id)).scalar()
    total_anomalies = db.query(func.count(Anomaly.id)).scalar()
    
    # Средняя уверенность
    avg_confidence = db.query(func.avg(Anomaly.confidence)).scalar() or 0
    
    return {
        "summary": {
            "total_images": total_images,
            "total_anomalies": total_anomalies,
            "avg_confidence": round(float(avg_confidence), 2),
            "anomalies_per_image": round(total_anomalies / total_images, 2) if total_images > 0 else 0
        },
        "by_type": {atype: count for atype, count in anomalies_by_type},
        "by_day": [{"date": date.isoformat() if date else "unknown", "count": count} for date, count in anomalies_by_day]
    }

@router.get("/real-time-test")
async def real_time_test():
    """Тестовый endpoint для демонстрации в реальном времени"""
    import random
    
    # Генерация тестовых данных для демо
    anomaly_types = ['fire', 'deforestation', 'dump', 'construction', 'flood']
    
    test_anomalies = []
    for i in range(random.randint(1, 5)):
        lat = 55.0 + random.random() * 1.0  # 55-56 широта
        lon = 37.0 + random.random() * 1.0  # 37-38 долгота
        
        anomaly_type = random.choice(anomaly_types)
        confidence = round(0.5 + random.random() * 0.5, 2)
        
        test_anomalies.append({
            "type": anomaly_type,
            "confidence": confidence,
            "latitude": round(lat, 6),
            "longitude": round(lon, 6),
            "description": f"Тестовая {anomaly_type} аномалия",
            "timestamp": datetime.now().isoformat()
        })
    
    return {
        "status": "demo",
        "message": "Тестовые данные для демонстрации",
        "anomalies": test_anomalies,
        "total": len(test_anomalies)
    }
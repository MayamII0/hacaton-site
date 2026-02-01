from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session
from typing import List, Optional

from app.core.databace import get_db
from app.models.anomaly import Anomaly
from app.schemas.anomaly import AnomalyResponse

router = APIRouter(prefix="/anomalies", tags=["anomalies"])

@router.get("/", response_model=List[AnomalyResponse])
def get_anomalies(
    anomaly_type: Optional[str] = Query(None),
    min_confidence: float = Query(0.5, ge=0.0, le=1.0),
    db: Session = Depends(get_db)
):
    """Получение списка обнаруженных аномалий"""
    query = db.query(Anomaly).filter(Anomaly.confidence >= min_confidence)
    
    if anomaly_type:
        query = query.filter(Anomaly.anomaly_type == anomaly_type)
    
    return query.order_by(Anomaly.detected_at.desc()).all()
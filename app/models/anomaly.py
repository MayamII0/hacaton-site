from sqlalchemy import Column, Integer, String, Float, DateTime, ForeignKey, Text
from sqlalchemy.sql import func
from sqlalchemy.orm import relationship
from app.core.databace import Base

class Anomaly(Base):
    __tablename__ = "anomalies"
    
    id = Column(Integer, primary_key=True, index=True)
    image_id = Column(Integer, ForeignKey("satellite_images.id"), nullable=False)
    anomaly_type = Column(String(50), nullable=False)  # 'fire', 'deforestation', 'dump'
    confidence = Column(Float, nullable=False)
    latitude = Column(Float, nullable=False)
    longitude = Column(Float, nullable=False)
    bbox = Column(Text, nullable=True)  # JSON: [x1, y1, x2, y2]
    area = Column(Float, nullable=True)  # Площадь в пикселях/м²
    description = Column(Text, nullable=True)
    detected_at = Column(DateTime(timezone=True), server_default=func.now())
    
    # Связь с изображением
    image = relationship("SatelliteImage", back_populates="anomalies")

# Добавляем обратную связь в SatelliteImage
from app.models.image import SatelliteImage
SatelliteImage.anomalies = relationship("Anomaly", order_by=Anomaly.id, back_populates="image")
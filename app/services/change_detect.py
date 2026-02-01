import cv2
import numpy as np
from typing import Tuple, List, Dict, Optional

class ChangeDetector:
    """Детектор изменений на спутниковых снимках (упрощенный)"""
    
    def __init__(self, threshold: int = 30, min_area: int = 100):
        self.threshold = threshold
        self.min_area = min_area
    
    def detect_changes(self, image1: np.ndarray, image2: np.ndarray) -> np.ndarray:
        """Обнаружение изменений между двумя изображениями"""
        if image1.shape != image2.shape:
            height = min(image1.shape[0], image2.shape[0])
            width = min(image1.shape[1], image2.shape[1])
            image1 = cv2.resize(image1, (width, height))
            image2 = cv2.resize(image2, (width, height))
        
        # Конвертация в grayscale
        gray1 = cv2.cvtColor(image1, cv2.COLOR_RGB2GRAY)
        gray2 = cv2.cvtColor(image2, cv2.COLOR_RGB2GRAY)
        
        # Вычисление разницы
        diff = cv2.absdiff(gray1, gray2)
        
        # Пороговая обработка
        _, thresh = cv2.threshold(diff, self.threshold, 255, cv2.THRESH_BINARY)
        
        # Простые морфологические операции
        kernel = np.ones((3, 3), np.uint8)
        thresh = cv2.morphologyEx(thresh, cv2.MORPH_CLOSE, kernel)
        thresh = cv2.morphologyEx(thresh, cv2.MORPH_OPEN, kernel)
        
        return thresh
    
    def find_anomaly_regions(self, change_mask: np.ndarray) -> List[Dict]:
        """Нахождение регионов с аномалиями (без sklearn)"""
        contours, _ = cv2.findContours(
            change_mask, 
            cv2.RETR_EXTERNAL, 
            cv2.CHAIN_APPROX_SIMPLE
        )
        
        regions = []
        for contour in contours:
            area = cv2.contourArea(contour)
            if area > self.min_area:
                x, y, w, h = cv2.boundingRect(contour)
                region_mask = np.zeros_like(change_mask)
                cv2.drawContours(region_mask, [contour], -1, 255, thickness=cv2.FILLED)
                
                regions.append({
                    'bbox': (x, y, x + w, y + h),
                    'area': area,
                    'center': (x + w // 2, y + h // 2),
                    'contour': contour,
                    'mask': region_mask
                })
        
        return regions
    
    def visualize_changes(self, image: np.ndarray, change_mask: np.ndarray) -> np.ndarray:
        """Визуализация изменений"""
        result = image.copy()
        
        # Накладываем красную маску
        red_mask = np.zeros_like(image)
        red_mask[change_mask > 0] = [255, 0, 0]
        
        # Смешиваем
        result = cv2.addWeighted(result, 1, red_mask, 0.3, 0)
        return result
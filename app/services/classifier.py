import numpy as np
import cv2
from typing import Dict, Tuple, List
import joblib
import os
from sklearn.ensemble import RandomForestClassifier
from sklearn.preprocessing import StandardScaler
import warnings
warnings.filterwarnings('ignore')

class AnomalyClassifier:
    """Классификатор аномалий на спутниковых снимках"""
    
    def __init__(self, model_path: str = None):
        self.classes = ['fire', 'deforestation', 'dump', 'construction', 'flood', 'normal']
        self.model = None
        self.scaler = StandardScaler()
        self.is_trained = False
        
        if model_path and os.path.exists(model_path):
            self.load_model(model_path)
        else:
            self.init_default_model()
    
    def init_default_model(self):
        """Инициализация модели со случайными весами (для демо)"""
        self.model = RandomForestClassifier(
            n_estimators=50,
            max_depth=10,
            random_state=42,
            class_weight='balanced'
        )
        
        # Создаем синтетические данные для обучения (в реальном проекте нужно реальные данные)
        self._train_with_synthetic_data()
    
    def _train_with_synthetic_data(self):
        """Обучение на синтетических данных (для демо)"""
        n_samples = 100
        n_features = 20
        
        # Генерируем синтетические данные
        X = np.random.randn(n_samples, n_features)
        y = np.random.choice(self.classes, n_samples, p=[0.15, 0.15, 0.15, 0.15, 0.15, 0.25])
        
        # Нормализуем данные
        X_scaled = self.scaler.fit_transform(X)
        
        # Обучаем модель
        self.model.fit(X_scaled, y)
        self.is_trained = True
        
        print(f"✅ Classifier trained on synthetic data with {n_samples} samples")
    
    def extract_features(self, image: np.ndarray, region: Dict) -> np.ndarray:
        """Извлечение признаков из региона изображения"""
        x1, y1, x2, y2 = map(int, region['bbox'])
        
        # Проверяем границы
        height, width = image.shape[:2]
        x1, y1 = max(0, x1), max(0, y1)
        x2, y2 = min(width, x2), min(height, y2)
        
        if x2 <= x1 or y2 <= y1:
            return np.zeros(20)
        
        region_img = image[y1:y2, x1:x2]
        
        if region_img.size == 0:
            return np.zeros(20)
        
        features = []
        
        # 1. Цветовые признаки (средние и std по каналам)
        if len(region_img.shape) == 3:
            for channel in range(3):
                channel_data = region_img[:, :, channel].flatten()
                features.append(np.mean(channel_data))
                features.append(np.std(channel_data))
                features.append(np.median(channel_data))
        else:
            # Grayscale
            gray_data = region_img.flatten()
            features.extend([np.mean(gray_data), np.std(gray_data), np.median(gray_data)])
            features.extend([0, 0, 0])  # Заполняем для цветных каналов
        
        # 2. Текстура (градиенты)
        if len(region_img.shape) == 3:
            gray = cv2.cvtColor(region_img, cv2.COLOR_RGB2GRAY)
        else:
            gray = region_img
        
        sobelx = cv2.Sobel(gray, cv2.CV_64F, 1, 0, ksize=3)
        sobely = cv2.Sobel(gray, cv2.CV_64F, 0, 1, ksize=3)
        
        features.append(np.mean(np.abs(sobelx)))
        features.append(np.mean(np.abs(sobely)))
        features.append(np.std(sobelx))
        features.append(np.std(sobely))
        
        # 3. Геометрические признаки
        features.append(region.get('area', 0))
        features.append((x2 - x1) / (y2 - y1) if (y2 - y1) > 0 else 1)  # Aspect ratio
        
        # 4. Гистограмма (упрощенная)
        hist = cv2.calcHist([gray], [0], None, [8], [0, 256])
        hist = hist.flatten() / (hist.sum() + 1e-7)
        features.extend(hist[:3])  # Первые 3 бина гистограммы
        
        # Добиваем до 20 признаков если нужно
        while len(features) < 20:
            features.append(0.0)
        
        return np.array(features[:20])
    
    def classify(self, image: np.ndarray, region: Dict) -> Tuple[str, float]:
        """Классификация региона изображения"""
        if not self.is_trained:
            return "unknown", 0.5
        
        try:
            features = self.extract_features(image, region).reshape(1, -1)
            features_scaled = self.scaler.transform(features)
            
            # Получаем вероятности для всех классов
            if hasattr(self.model, 'predict_proba'):
                probabilities = self.model.predict_proba(features_scaled)[0]
                class_idx = np.argmax(probabilities)
                confidence = float(probabilities[class_idx])
                
                # Применяем порог уверенности
                if confidence < 0.3:
                    return "normal", confidence
                
                return self.classes[class_idx], confidence
            else:
                prediction = self.model.predict(features_scaled)[0]
                return prediction, 0.7
                
        except Exception as e:
            print(f"Classification error: {e}")
            return "unknown", 0.5
    
    def save_model(self, path: str):
        """Сохранение модели"""
        model_data = {
            'model': self.model,
            'scaler': self.scaler,
            'classes': self.classes,
            'is_trained': self.is_trained
        }
        joblib.dump(model_data, path)
    
    def load_model(self, path: str):
        """Загрузка модели"""
        model_data = joblib.load(path)
        self.model = model_data['model']
        self.scaler = model_data['scaler']
        self.classes = model_data['classes']
        self.is_trained = model_data['is_trained']
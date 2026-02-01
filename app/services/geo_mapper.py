import numpy as np
from typing import Tuple, List, Optional, Dict, Union, Any
import json
import math
from dataclasses import dataclass
from enum import Enum
import warnings
from scipy.interpolate import interp1d, griddata
import rasterio
from rasterio.transform import from_bounds
from pyproj import CRS, Transformer
from shapely.geometry import Polygon, Point
import logging

logger = logging.getLogger(__name__)


class ProjectionType(Enum):
    """Типы проекций"""
    PLATE_CARREE = "plate_carree"  # Равнопромежуточная
    MERCATOR = "mercator"
    UTM = "utm"
    SINUSOIDAL = "sinusoidal"
    CUSTOM = "custom"


class CoordinateSystem(Enum):
    """Системы координат"""
    WGS84 = "EPSG:4326"      # Геодезические (широта/долгота)
    WEB_MERCATOR = "EPSG:3857"  # Веб-меркатор
    UTM = "EPSG:32637"      # UTM зона 37N (пример)
    CUSTOM = "custom"


@dataclass
class TransformParams:
    """Параметры трансформации"""
    scale_x: float = 1.0
    scale_y: float = 1.0
    rotation: float = 0.0  # Радианы
    offset_x: float = 0.0
    offset_y: float = 0.0
    skew_x: float = 0.0
    skew_y: float = 0.0
    
    def to_affine_matrix(self) -> np.ndarray:
        """Преобразование в аффинную матрицу"""
        return np.array([
            [self.scale_x * math.cos(self.rotation) - self.skew_x * math.sin(self.rotation),
             -self.scale_y * math.sin(self.rotation) + self.skew_y * math.cos(self.rotation),
             self.offset_x],
            [self.scale_x * math.sin(self.rotation) + self.skew_x * math.cos(self.rotation),
             self.scale_y * math.cos(self.rotation) + self.skew_y * math.sin(self.rotation),
             self.offset_y],
            [0, 0, 1]
        ])


@dataclass
class GeoReference:
    """Геопривязка изображения"""
    bounds: Tuple[float, float, float, float]  # left, bottom, right, top
    crs: str = "EPSG:4326"  # Coordinate Reference System
    transform_params: Optional[TransformParams] = None
    ground_sample_distance: Optional[float] = None  # м/пиксель
    tie_points: Optional[List[Tuple[float, float, float, float]]] = None  # (px, py, lon, lat)
    
    @property
    def width(self) -> float:
        return abs(self.bounds[2] - self.bounds[0])
    
    @property
    def height(self) -> float:
        return abs(self.bounds[3] - self.bounds[1])
    
    def get_resolution(self) -> Tuple[float, float]:
        """Получение разрешения в градусах на пиксель"""
        if self.ground_sample_distance:
            # Преобразование метров в градусы (приблизительно)
            lat_mid = (self.bounds[1] + self.bounds[3]) / 2
            deg_per_meter_lat = 1 / 111320  # 1 градус широты ≈ 111.32 км
            deg_per_meter_lon = 1 / (111320 * math.cos(math.radians(lat_mid)))
            return (self.ground_sample_distance * deg_per_meter_lon,
                    self.ground_sample_distance * deg_per_meter_lat)
        return (self.width, self.height)


class GeoMapper:
    """Продвинутый класс для преобразования координат между пикселями и географическими координатами"""
    
    def __init__(self, 
                 image_size: Tuple[int, int] = (1024, 1024),
                 geo_reference: Optional[GeoReference] = None,
                 projection_type: ProjectionType = ProjectionType.PLATE_CARREE,
                 interpolation_method: str = 'bilinear'):
        """
        Args:
            image_size: (ширина, высота) в пикселях
            geo_reference: Геопривязка изображения
            projection_type: Тип проекции для преобразования
            interpolation_method: Метод интерполяции ('nearest', 'bilinear', 'bicubic')
        """
        self.image_width, self.image_height = image_size
        self.projection_type = projection_type
        self.interpolation_method = interpolation_method
        
        if geo_reference is None:
            # Дефолтная геопривязка (Москва регион)
            geo_reference = GeoReference(
                bounds=(37.0, 55.0, 38.0, 56.0),  # left, bottom, right, top
                crs="EPSG:4326"
            )
        
        self.geo_reference = geo_reference
        self.transform = None
        
        # Инициализация трансформера для преобразования между системами координат
        self.transformer = None
        self._init_transformer()
        
        # Инициализация интерполяторов
        self.interpolator = None
        if geo_reference.tie_points:
            self._build_interpolator()
    
    def _init_transformer(self):
        """Инициализация трансформера для преобразования CRS"""
        try:
            if self.geo_reference.crs != "EPSG:4326":
                src_crs = CRS.from_string(self.geo_reference.crs)
                dst_crs = CRS.from_string("EPSG:4326")
                self.transformer = Transformer.from_crs(src_crs, dst_crs, always_xy=True)
        except Exception as e:
            logger.warning(f"Could not initialize transformer: {e}")
            self.transformer = None
    
    def _build_interpolator(self):
        """Построение интерполятора на основе tie points"""
        if not self.geo_reference.tie_points:
            return
        
        px_coords = []
        geo_coords = []
        
        for px_x, px_y, lon, lat in self.geo_reference.tie_points:
            px_coords.append([px_x, px_y])
            geo_coords.append([lon, lat])
        
        px_coords = np.array(px_coords)
        geo_coords = np.array(geo_coords)
        
        # Создание интерполятора
        if self.interpolation_method == 'nearest':
            self.interpolator = {
                'lon': interp1d(px_coords[:, 0], geo_coords[:, 0], kind='nearest', fill_value='extrapolate'),
                'lat': interp1d(px_coords[:, 1], geo_coords[:, 1], kind='nearest', fill_value='extrapolate')
            }
        else:
            # Используем 2D интерполяцию
            self.interpolator = lambda x, y: griddata(
                px_coords, geo_coords, (x, y), 
                method=self.interpolation_method
            )
    
    def pixel_to_geo(self, 
                    x: Union[float, np.ndarray], 
                    y: Union[float, np.ndarray],
                    use_interpolation: bool = True) -> Union[Tuple[float, float], Tuple[np.ndarray, np.ndarray]]:
        """
        Преобразование пиксельных координат в географические
        
        Args:
            x: X координата (или массив) в пикселях
            y: Y координата (или массив) в пикселях
            use_interpolation: Использовать интерполяцию на основе tie points
            
        Returns:
            Широта и долгота в градусах
        """
        # Преобразование в numpy массивы для векторной обработки
        is_scalar = np.isscalar(x)
        x_arr = np.atleast_1d(x).astype(float)
        y_arr = np.atleast_1d(y).astype(float)
        
        if use_interpolation and self.interpolator is not None:
            # Используем интерполяцию на основе tie points
            if callable(self.interpolator):
                result = self.interpolator(x_arr, y_arr)
                lon_arr, lat_arr = result[:, 0], result[:, 1]
            else:
                lon_arr = self.interpolator['lon'](x_arr)
                lat_arr = self.interpolator['lat'](y_arr)
        else:
            # Линейное преобразование с учетом проекции
            lon_arr, lat_arr = self._linear_pixel_to_geo(x_arr, y_arr)
        
        # Преобразование в нужную систему координат
        if self.transformer is not None and self.geo_reference.crs != "EPSG:4326":
            lon_arr, lat_arr = self.transformer.transform(lon_arr, lat_arr)
        
        # Применение проекционных искажений
        if self.projection_type != ProjectionType.PLATE_CARREE:
            lon_arr, lat_arr = self._apply_projection_correction(lon_arr, lat_arr)
        
        if is_scalar:
            return float(lat_arr[0]), float(lon_arr[0])
        
        return lat_arr, lon_arr
    
    def _linear_pixel_to_geo(self, x: np.ndarray, y: np.ndarray) -> Tuple[np.ndarray, np.ndarray]:
        """Линейное преобразование пикселей в географические координаты"""
        # Нормализация координат (0-1)
        x_norm = x / self.image_width
        y_norm = 1.0 - y / self.image_height  # Ось Y инвертирована
        
        left, bottom, right, top = self.geo_reference.bounds
        
        lon = left + x_norm * (right - left)
        lat = bottom + y_norm * (top - bottom)
        
        return lon, lat
    
    def _apply_projection_correction(self, lon: np.ndarray, lat: np.ndarray) -> Tuple[np.ndarray, np.ndarray]:
        """Применение коррекции проекции"""
        if self.projection_type == ProjectionType.MERCATOR:
            # Обратное преобразование Меркатора
            lat_corr = np.degrees(2 * np.arctan(np.exp(np.radians(lat))) - np.pi/2)
            return lon, lat_corr
        
        elif self.projection_type == ProjectionType.SINUSOIDAL:
            # Синусоидальная проекция
            lat_corr = lat * np.cos(np.radians(lon))
            return lon, lat_corr
        
        # Для других проекций можно добавить коррекцию
        return lon, lat
    
    def geo_to_pixel(self, 
                    lat: Union[float, np.ndarray], 
                    lon: Union[float, np.ndarray],
                    use_interpolation: bool = True) -> Union[Tuple[float, float], Tuple[np.ndarray, np.ndarray]]:
        """
        Преобразование географических координат в пиксельные
        
        Args:
            lat: Широта в градусах
            lon: Долгота в градусах
            use_interpolation: Использовать интерполяцию
            
        Returns:
            X и Y координаты в пикселях
        """
        # Преобразование в numpy массивы
        is_scalar = np.isscalar(lat)
        lat_arr = np.atleast_1d(lat).astype(float)
        lon_arr = np.atleast_1d(lon).astype(float)
        
        # Обратное проекционное преобразование
        if self.projection_type != ProjectionType.PLATE_CARREE:
            lon_arr, lat_arr = self._apply_inverse_projection_correction(lon_arr, lat_arr)
        
        # Преобразование из WGS84 в исходную CRS
        if self.transformer is not None and self.geo_reference.crs != "EPSG:4326":
            src_transformer = Transformer.from_crs(
                CRS.from_string("EPSG:4326"),
                CRS.from_string(self.geo_reference.crs),
                always_xy=True
            )
            lon_arr, lat_arr = src_transformer.transform(lon_arr, lat_arr)
        
        if use_interpolation and self.interpolator is not None:
            # Для обратного преобразования используем обратную интерполяцию
            # Это сложнее, требует итеративного подхода или нейросети
            x_arr, y_arr = self._inverse_interpolation(lon_arr, lat_arr)
        else:
            # Линейное преобразование
            x_arr, y_arr = self._linear_geo_to_pixel(lon_arr, lat_arr)
        
        if is_scalar:
            return float(x_arr[0]), float(y_arr[0])
        
        return x_arr, y_arr
    
    def _linear_geo_to_pixel(self, lon: np.ndarray, lat: np.ndarray) -> Tuple[np.ndarray, np.ndarray]:
        """Линейное преобразование географических координат в пиксели"""
        left, bottom, right, top = self.geo_reference.bounds
        
        x_norm = (lon - left) / (right - left)
        y_norm = 1.0 - (lat - bottom) / (top - bottom)  # Ось Y инвертирована
        
        x = x_norm * self.image_width
        y = y_norm * self.image_height
        
        return x, y
    
    def _apply_inverse_projection_correction(self, lon: np.ndarray, lat: np.ndarray) -> Tuple[np.ndarray, np.ndarray]:
        """Обратное преобразование проекционной коррекции"""
        if self.projection_type == ProjectionType.MERCATOR:
            # Прямое преобразование Меркатора
            lat_corr = np.degrees(np.log(np.tan(np.pi/4 + np.radians(lat)/2)))
            return lon, lat_corr
        
        elif self.projection_type == ProjectionType.SINUSOIDAL:
            # Обратная синусоидальная проекция
            lat_corr = lat / np.cos(np.radians(lon))
            return lon, lat_corr
        
        return lon, lat
    
    def _inverse_interpolation(self, lon: np.ndarray, lat: np.ndarray) -> Tuple[np.ndarray, np.ndarray]:
        """Обратная интерполяция (упрощённый метод)"""
        # Для простоты используем линейное преобразование
        # В реальном приложении здесь можно использовать нейросеть или итеративный метод
        return self._linear_geo_to_pixel(lon, lat)
    
    def bbox_to_geo(self, 
                   bbox: Tuple[float, float, float, float],
                   return_polygon: bool = True) -> Union[List[Tuple[float, float]], Polygon]:
        """
        Преобразование bounding box в географические координаты
        
        Args:
            bbox: (x1, y1, x2, y2) в пикселях
            return_polygon: Вернуть как Polygon объект или список точек
            
        Returns:
            Географический полигон
        """
        x1, y1, x2, y2 = bbox
        
        # Получаем углы
        corners = [
            (x1, y1),  # top-left
            (x2, y1),  # top-right
            (x2, y2),  # bottom-right
            (x1, y2),  # bottom-left
            (x1, y1)   # закрываем полигон
        ]
        
        # Преобразуем в географические координаты
        geo_corners = []
        for px, py in corners:
            lat, lon = self.pixel_to_geo(px, py)
            geo_corners.append((lon, lat))  # Shapely ожидает (x, y) = (lon, lat)
        
        if return_polygon:
            return Polygon(geo_corners)
        
        return geo_corners
    
    def geo_to_bbox(self, 
                   geo_bounds: Tuple[float, float, float, float],
                   padding: float = 0.0) -> Tuple[float, float, float, float]:
        """
        Преобразование географических границ в пиксельный bounding box
        
        Args:
            geo_bounds: (lat_min, lon_min, lat_max, lon_max)
            padding: Отступ в пикселях
            
        Returns:
            (x1, y1, x2, y2) в пикселях
        """
        lat_min, lon_min, lat_max, lon_max = geo_bounds
        
        # Получаем пиксельные координаты углов
        x1, y1 = self.geo_to_pixel(lat_max, lon_min)  # top-left
        x2, y2 = self.geo_to_pixel(lat_min, lon_max)  # bottom-right
        
        # Добавляем отступ
        x1 -= padding
        y1 -= padding
        x2 += padding
        y2 += padding
        
        # Ограничиваем размерами изображения
        x1 = max(0, min(x1, self.image_width))
        y1 = max(0, min(y1, self.image_height))
        x2 = max(0, min(x2, self.image_width))
        y2 = max(0, min(y2, self.image_height))
        
        return (x1, y1, x2, y2)
    
    def get_ground_distance(self, 
                           pixel_distance: float,
                           at_latitude: Optional[float] = None) -> float:
        """
        Преобразование расстояния в пикселях в расстояние на местности
        
        Args:
            pixel_distance: Расстояние в пикселях
            at_latitude: Широта для учета кривизны Земли
            
        Returns:
            Расстояние в метрах
        """
        if self.geo_reference.ground_sample_distance:
            # Если известно разрешение
            return pixel_distance * self.geo_reference.ground_sample_distance
        
        # Вычисляем по размерам изображения
        left, bottom, right, top = self.geo_reference.bounds
        
        if at_latitude is None:
            at_latitude = (bottom + top) / 2
        
        # Размеры в градусах
        deg_width = (right - left) * math.cos(math.radians(at_latitude))
        deg_height = top - bottom
        
        # Масштаб (пиксели на градус)
        pixels_per_degree_lon = self.image_width / deg_width
        pixels_per_degree_lat = self.image_height / deg_height
        
        # Среднее значение
        avg_pixels_per_degree = (pixels_per_degree_lon + pixels_per_degree_lat) / 2
        
        # Преобразование в метры (приблизительно)
        degrees = pixel_distance / avg_pixels_per_degree
        meters = degrees * 111320  # 1 градус ≈ 111.32 км
        
        return meters
    
    def get_pixel_distance(self, 
                          ground_distance: float,
                          at_latitude: Optional[float] = None) -> float:
        """
        Преобразование расстояния на местности в пиксели
        
        Args:
            ground_distance: Расстояние в метрах
            at_latitude: Широта для учета кривизны Земли
            
        Returns:
            Расстояние в пикселях
        """
        if self.geo_reference.ground_sample_distance:
            return ground_distance / self.geo_reference.ground_sample_distance
        
        # Вычисляем через обратное преобразование
        return ground_distance / self.get_ground_distance(1.0, at_latitude)
    
    def get_geo_transform(self) -> rasterio.Affine:
        """Получение аффинного преобразования в формате rasterio"""
        left, bottom, right, top = self.geo_reference.bounds
        
        # Вычисляем разрешение в градусах на пиксель
        pixel_width = self.width / self.image_width
        pixel_height = self.height / self.image_height
        
        return from_bounds(left, bottom, right, top, self.image_width, self.image_height)
    
    def create_mask_from_geo_polygon(self, 
                                    polygon: Polygon,
                                    invert: bool = False) -> np.ndarray:
        """
        Создание маски из географического полигона
        
        Args:
            polygon: Географический полигон (Shapely)
            invert: Инвертировать маску
            
        Returns:
            Бинарная маска размером с изображение
        """
        # Создаём сетку координат
        y_coords, x_coords = np.meshgrid(
            np.arange(self.image_height),
            np.arange(self.image_width),
            indexing='ij'
        )
        
        # Преобразуем в географические координаты
        lats, lons = self.pixel_to_geo(x_coords.flatten(), y_coords.flatten())
        
        # Создаём точки и проверяем принадлежность полигону
        points = [Point(lon, lat) for lon, lat in zip(lons, lats)]
        mask = np.array([polygon.contains(point) for point in points], dtype=bool)
        
        # Решейпим в исходные размеры
        mask = mask.reshape((self.image_height, self.image_width))
        
        if invert:
            mask = ~mask
        
        return mask
    
    @property
    def width(self) -> float:
        """Ширина географической области в градусах"""
        return self.geo_reference.width
    
    @property
    def height(self) -> float:
        """Высота географической области в градусах"""
        return self.geo_reference.height
    
    @staticmethod
    def create_from_rasterio(raster: rasterio.DatasetReader) -> 'GeoMapper':
        """Создание маппера из rasterio DatasetReader"""
        bounds = raster.bounds
        image_size = (raster.width, raster.height)
        
        geo_reference = GeoReference(
            bounds=(bounds.left, bounds.bottom, bounds.right, bounds.top),
            crs=raster.crs.to_string() if raster.crs else "EPSG:4326"
        )
        
        return GeoMapper(image_size=image_size, geo_reference=geo_reference)
    
    @staticmethod
    def create_from_metadata(metadata: Dict[str, Any]) -> 'GeoMapper':
        """Создание маппера из метаданных изображения"""
        width = metadata.get('width', 1024)
        height = metadata.get('height', 1024)
        
        # Пытаемся извлечь геопривязку из разных форматов метаданных
        geo_bounds = None
        
        # Вариант 1: Прямые границы в метаданных
        if 'bounds' in metadata:
            geo_bounds = tuple(metadata['bounds'])
        
        # Вариант 2: Из coordinates
        elif 'coordinates' in metadata and metadata['coordinates']:
            try:
                coords = metadata['coordinates']
                if isinstance(coords, dict):
                    if 'bounds' in coords:
                        geo_bounds = tuple(coords['bounds'])
                    elif 'center' in coords and 'extent' in coords:
                        lat, lon = coords['center']
                        extent = coords['extent']
                        geo_bounds = (
                            lon - extent/2, lat - extent/2,
                            lon + extent/2, lat + extent/2
                        )
                elif isinstance(coords, (list, tuple)) and len(coords) >= 4:
                    geo_bounds = tuple(coords[:4])
            except:
                pass
        
        # Вариант 3: Из EXIF GPS
        elif 'exif_data' in metadata and 'GPSInfo' in metadata['exif_data']:
            try:
                # Пытаемся получить координаты центра
                gps_info = metadata['exif_data']['GPSInfo']
                # Здесь нужен парсинг GPS координат
                # Для простоты используем дефолтные значения
                pass
            except:
                pass
        
        if geo_bounds:
            geo_reference = GeoReference(bounds=geo_bounds)
        else:
            # Дефолтные значения
            geo_reference = GeoReference(bounds=(37.0, 55.0, 38.0, 56.0))
        
        return GeoMapper(image_size=(width, height), geo_reference=geo_reference)
    
    def to_dict(self) -> Dict:
        """Сериализация в словарь"""
        return {
            'image_size': (self.image_width, self.image_height),
            'geo_reference': {
                'bounds': self.geo_reference.bounds,
                'crs': self.geo_reference.crs,
                'ground_sample_distance': self.geo_reference.ground_sample_distance,
                'tie_points': self.geo_reference.tie_points
            },
            'projection_type': self.projection_type.value,
            'interpolation_method': self.interpolation_method
        }
    
    @classmethod
    def from_dict(cls, data: Dict) -> 'GeoMapper':
        """Десериализация из словаря"""
        geo_ref_data = data.get('geo_reference', {})
        geo_reference = GeoReference(
            bounds=tuple(geo_ref_data.get('bounds', (37.0, 55.0, 38.0, 56.0))),
            crs=geo_ref_data.get('crs', 'EPSG:4326'),
            ground_sample_distance=geo_ref_data.get('ground_sample_distance'),
            tie_points=geo_ref_data.get('tie_points')
        )
        
        return cls(
            image_size=tuple(data.get('image_size', (1024, 1024))),
            geo_reference=geo_reference,
            projection_type=ProjectionType(data.get('projection_type', 'plate_carree')),
            interpolation_method=data.get('interpolation_method', 'bilinear')
        )


# Пример использования
if __name__ == "__main__":
    # Создание маппера с дефолтными параметрами
    mapper = GeoMapper(
        image_size=(2048, 2048),
        geo_reference=GeoReference(
            bounds=(37.0, 55.0, 38.0, 56.0),
            crs="EPSG:4326",
            ground_sample_distance=10.0  # 10 м/пиксель
        ),
        projection_type=ProjectionType.MERCATOR
    )
    
    # Преобразование пикселей в географические координаты
    lat, lon = mapper.pixel_to_geo(1024, 1024)
    print(f"Center coordinates: {lat:.6f}, {lon:.6f}")
    
    # Обратное преобразование
    x, y = mapper.geo_to_pixel(lat, lon)
    print(f"Pixel coordinates: {x:.2f}, {y:.2f}")
    
    # Получение расстояния
    distance_meters = mapper.get_ground_distance(100)  # 100 пикселей
    print(f"100 pixels = {distance_meters:.2f} meters")
    
    # Создание маски из полигона
    polygon = Polygon([
        (37.5, 55.5),  # lon, lat
        (37.6, 55.5),
        (37.6, 55.6),
        (37.5, 55.6)
    ])
    
    # mask = mapper.create_mask_from_geo_polygon(polygon)
    # print(f"Mask shape: {mask.shape}, True pixels: {mask.sum()}")
    
    # Сериализация/десериализация
    mapper_dict = mapper.to_dict()
    mapper2 = GeoMapper.from_dict(mapper_dict)
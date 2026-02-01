import cv2
import numpy as np
from PIL import Image, ExifTags
import os
import rasterio
from rasterio.profiles import DefaultGTiffProfile
from typing import Tuple, Optional, Dict, List, Union, Any
import json
import warnings
import logging
from datetime import datetime
from dataclasses import dataclass, asdict
from enum import Enum
from pathlib import Path
import hashlib

# Настройка логирования
logging.basicConfig(level=logging.INFO, format='%(asctime)s - %(levelname)s - %(message)s')
logger = logging.getLogger(__name__)

# Игнорируем некоторые предупреждения
warnings.filterwarnings('ignore', category=UserWarning)


class ImageFormat(Enum):
    """Поддерживаемые форматы изображений"""
    TIFF = 'tiff'
    JPEG = 'jpeg'
    PNG = 'png'
    GEOTIFF = 'geotiff'
    SENTINEL = 'sentinel'
    LANDSAT = 'landsat'
    UNKNOWN = 'unknown'


@dataclass
class GeoCoordinates:
    """Географические координаты"""
    latitude: float
    longitude: float
    altitude: Optional[float] = None
    
    def to_dict(self) -> Dict:
        return asdict(self)
    
    def __str__(self) -> str:
        if self.altitude:
            return f"({self.latitude:.6f}, {self.longitude:.6f}, {self.altitude:.1f}m)"
        return f"({self.latitude:.6f}, {self.longitude:.6f})"


@dataclass
class ImageMetadata:
    """Полные метаданные изображения"""
    # Основные данные
    filename: str
    format: ImageFormat
    width: int
    height: int
    channels: int
    dtype: str
    
    # Геопространственные данные
    coordinates: Optional[GeoCoordinates] = None
    resolution: Optional[Tuple[float, float]] = None  # x_res, y_res (м/пиксель)
    crs: Optional[str] = None  # Coordinate Reference System
    bounds: Optional[Tuple[float, float, float, float]] = None  # minx, miny, maxx, maxy
    
    # Временные данные
    acquisition_date: Optional[datetime] = None
    processing_date: datetime = None
    
    # Технические данные
    sensor_type: Optional[str] = None
    satellite: Optional[str] = None
    cloud_cover: Optional[float] = None
    sun_elevation: Optional[float] = None
    sun_azimuth: Optional[float] = None
    
    # Дополнительные метаданные
    exif_data: Optional[Dict] = None
    custom_metadata: Optional[Dict] = None
    
    def to_dict(self) -> Dict:
        """Конвертация в словарь для JSON сериализации"""
        result = asdict(self)
        
        # Обработка специальных типов
        if self.coordinates:
            result['coordinates'] = self.coordinates.to_dict()
        if self.acquisition_date:
            result['acquisition_date'] = self.acquisition_date.isoformat()
        if self.processing_date:
            result['processing_date'] = self.processing_date.isoformat()
        if self.format:
            result['format'] = self.format.value
            
        return result


class ImageLoader:
    """Класс для загрузки и обработки спутниковых снимков"""
    
    # Поддерживаемые форматы
    SUPPORTED_FORMATS = {
        '.tif': ImageFormat.TIFF,
        '.tiff': ImageFormat.TIFF,
        '.geotiff': ImageFormat.GEOTIFF,
        '.jpg': ImageFormat.JPEG,
        '.jpeg': ImageFormat.JPEG,
        '.png': ImageFormat.PNG,
        '.jp2': ImageFormat.SENTINEL,  # Sentinel-2 формат
        '.nc': ImageFormat.LANDSAT,    # NetCDF для Landsat
    }
    
    def __init__(self, cache_dir: str = "data/cache"):
        """
        Инициализация загрузчика изображений
        
        Args:
            cache_dir: Директория для кэширования обработанных изображений
        """
        self.cache_dir = Path(cache_dir)
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        
        # Кэш для метаданных
        self.metadata_cache = {}
        
        # Создание директорий
        self.processed_dir = Path("data/processed")
        self.processed_dir.mkdir(parents=True, exist_ok=True)
        
        # Инициализация профилей для разных форматов
        self.tiff_profile = DefaultGTiffProfile()
        self.tiff_profile.update({
            'compress': 'lzw',
            'predictor': 2,
            'tiled': True,
            'blockxsize': 256,
            'blockysize': 256,
        })
    
    def load_image(self, filepath: Union[str, Path], 
                   use_cache: bool = True,
                   max_size: Optional[Tuple[int, int]] = None,
                   bands: Optional[List[int]] = None) -> Optional[np.ndarray]:
        """
        Загрузка спутникового снимка с поддержкой разных форматов
        
        Args:
            filepath: Путь к файлу изображения
            use_cache: Использовать кэшированные версии
            max_size: Максимальный размер для ресайза (ширина, высота)
            bands: Список каналов для загрузки (например, [4, 3, 2] для RGB)
            
        Returns:
            numpy.ndarray или None в случае ошибки
        """
        filepath = Path(filepath)
        
        if not filepath.exists():
            logger.error(f"File not found: {filepath}")
            return None
        
        # Проверка кэша
        cache_key = self._generate_cache_key(filepath, max_size, bands)
        if use_cache and cache_key in self.metadata_cache:
            cached_img = self._load_from_cache(cache_key)
            if cached_img is not None:
                logger.info(f"Loaded from cache: {filepath}")
                return cached_img
        
        try:
            # Определяем формат файла
            file_format = self._detect_format(filepath)
            
            # Загрузка в зависимости от формата
            if file_format in [ImageFormat.GEOTIFF, ImageFormat.TIFF]:
                image = self._load_geotiff(filepath, bands)
            elif file_format == ImageFormat.SENTINEL:
                image = self._load_sentinel(filepath, bands)
            elif file_format == ImageFormat.LANDSAT:
                image = self._load_landsat(filepath, bands)
            else:
                image = self._load_standard_image(filepath)
            
            if image is None:
                return None
            
            # Ресайз если нужно
            if max_size:
                image = self.resize_image(image, max_size)
            
            # Кэширование
            if use_cache:
                self._save_to_cache(image, cache_key)
            
            return image
            
        except Exception as e:
            logger.error(f"Error loading image {filepath}: {e}")
            return None
    
    def _load_geotiff(self, filepath: Path, bands: Optional[List[int]] = None) -> Optional[np.ndarray]:
        """Загрузка GeoTIFF файлов с поддержкой многоканальности"""
        try:
            with rasterio.open(filepath) as src:
                # Определяем какие каналы загружать
                if bands is None:
                    bands = list(range(1, src.count + 1))
                
                # Чтение выбранных каналов
                image_data = []
                for band in bands:
                    if 1 <= band <= src.count:
                        band_data = src.read(band)
                        image_data.append(band_data)
                
                if not image_data:
                    logger.error(f"No valid bands selected for {filepath}")
                    return None
                
                # Объединяем каналы
                image = np.stack(image_data, axis=-1)
                
                # Нормализация данных
                if image.dtype != np.uint8:
                    image = self._normalize_image(image)
                
                return image
                
        except Exception as e:
            logger.error(f"Error loading GeoTIFF {filepath}: {e}")
            return None
    
    def _load_sentinel(self, filepath: Path, bands: Optional[List[int]] = None) -> Optional[np.ndarray]:
        """Загрузка Sentinel-2 изображений"""
        try:
            # Для Sentinel-2 часто используются JP2 файлы
            if filepath.suffix == '.jp2':
                return self._load_standard_image(filepath)
            elif filepath.suffix == '.tiff':
                return self._load_geotiff(filepath, bands)
            else:
                # Пробуем как стандартное изображение
                return self._load_standard_image(filepath)
        except Exception as e:
            logger.error(f"Error loading Sentinel image {filepath}: {e}")
            return None
    
    def _load_landsat(self, filepath: Path, bands: Optional[List[int]] = None) -> Optional[np.ndarray]:
        """Загрузка Landsat изображений"""
        try:
            # Для Landsat может быть NetCDF или TIFF
            if filepath.suffix in ['.tif', '.tiff']:
                return self._load_geotiff(filepath, bands)
            elif filepath.suffix == '.nc':
                # Для NetCDF требуется специальная обработка
                import xarray as xr
                ds = xr.open_dataset(filepath)
                
                # По умолчанию берём первый слой
                if bands is None:
                    bands = [list(ds.data_vars)[0]]
                
                image_layers = []
                for band in bands:
                    if band in ds.data_vars:
                        data = ds[band].values
                        if len(data.shape) == 2:
                            image_layers.append(data)
                
                if image_layers:
                    image = np.stack(image_layers, axis=-1)
                    image = self._normalize_image(image)
                    return image
                    
            return None
        except ImportError:
            logger.warning("xarray not installed, cannot load NetCDF files")
            return self._load_standard_image(filepath)
        except Exception as e:
            logger.error(f"Error loading Landsat image {filepath}: {e}")
            return None
    
    def _load_standard_image(self, filepath: Path) -> Optional[np.ndarray]:
        """Загрузка стандартных форматов изображений"""
        try:
            # Используем PIL для лучшей поддержки форматов
            pil_image = Image.open(filepath)
            
            # Конвертация в RGB если нужно
            if pil_image.mode in ('L', '1', 'P'):
                pil_image = pil_image.convert('RGB')
            elif pil_image.mode == 'RGBA':
                pil_image = pil_image.convert('RGB')
            
            # Конвертация в numpy array
            image = np.array(pil_image)
            
            # Если одноканальное, добавляем измерение
            if len(image.shape) == 2:
                image = np.expand_dims(image, axis=-1)
            
            return image
            
        except Exception as e:
            logger.error(f"Error loading standard image {filepath}: {e}")
            return None
    
    def get_metadata(self, filepath: Union[str, Path], 
                     extract_exif: bool = True) -> Optional[ImageMetadata]:
        """
        Получение полных метаданных изображения
        
        Args:
            filepath: Путь к файлу изображения
            extract_exif: Извлекать ли EXIF данные
            
        Returns:
            ImageMetadata или None в случае ошибки
        """
        filepath = Path(filepath)
        
        if not filepath.exists():
            logger.error(f"File not found: {filepath}")
            return None
        
        try:
            # Определяем формат
            file_format = self._detect_format(filepath)
            
            # Получаем базовую информацию
            if file_format in [ImageFormat.GEOTIFF, ImageFormat.TIFF]:
                metadata = self._get_geotiff_metadata(filepath)
            elif file_format == ImageFormat.SENTINEL:
                metadata = self._get_sentinel_metadata(filepath)
            elif file_format == ImageFormat.LANDSAT:
                metadata = self._get_landsat_metadata(filepath)
            else:
                metadata = self._get_standard_metadata(filepath)
            
            # Добавляем EXIF данные если нужно
            if extract_exif:
                exif_data = self._extract_exif(filepath)
                if exif_data:
                    metadata.exif_data = exif_data
            
            # Добавляем геолокацию из EXIF
            if metadata.exif_data and 'GPSInfo' in metadata.exif_data:
                gps_coords = self._parse_gps_coordinates(metadata.exif_data['GPSInfo'])
                if gps_coords:
                    metadata.coordinates = gps_coords
            
            # Добавляем время обработки
            metadata.processing_date = datetime.now()
            
            # Кэширование метаданных
            self.metadata_cache[filepath] = metadata
            
            return metadata
            
        except Exception as e:
            logger.error(f"Error reading metadata from {filepath}: {e}")
            return None
    
    def _get_geotiff_metadata(self, filepath: Path) -> ImageMetadata:
        """Получение метаданных из GeoTIFF"""
        with rasterio.open(filepath) as src:
            # Базовые параметры
            width, height = src.width, src.height
            channels = src.count
            dtype = str(src.dtypes[0])
            crs = str(src.crs) if src.crs else None
            
            # Геопространственные данные
            transform = src.transform
            resolution = (transform.a, abs(transform.e)) if transform else None
            bounds = src.bounds
            
            # Попытка получить координаты центра
            coordinates = None
            if bounds:
                center_lon = (bounds.left + bounds.right) / 2
                center_lat = (bounds.bottom + bounds.top) / 2
                coordinates = GeoCoordinates(latitude=center_lat, longitude=center_lon)
            
            # Чтение тегов
            tags = src.tags()
            acquisition_date = self._parse_date_from_tags(tags)
            
            return ImageMetadata(
                filename=filepath.name,
                format=ImageFormat.GEOTIFF,
                width=width,
                height=height,
                channels=channels,
                dtype=dtype,
                coordinates=coordinates,
                resolution=resolution,
                crs=crs,
                bounds=(bounds.left, bounds.bottom, bounds.right, bounds.top) if bounds else None,
                acquisition_date=acquisition_date,
                satellite=tags.get('satellite'),
                sensor_type=tags.get('sensor_type'),
                cloud_cover=float(tags.get('cloud_cover', 0)) if tags.get('cloud_cover') else None,
                sun_elevation=float(tags.get('sun_elevation')) if tags.get('sun_elevation') else None,
                sun_azimuth=float(tags.get('sun_azimuth')) if tags.get('sun_azimuth') else None,
            )
    
    def _get_standard_metadata(self, filepath: Path) -> ImageMetadata:
        """Получение метаданных из стандартных форматов"""
        try:
            # Чтение через PIL
            with Image.open(filepath) as img:
                width, height = img.size
                
                # Определение количества каналов
                if img.mode == 'L':
                    channels = 1
                elif img.mode == 'RGB':
                    channels = 3
                elif img.mode == 'RGBA':
                    channels = 4
                else:
                    channels = len(img.getbands())
                
                return ImageMetadata(
                    filename=filepath.name,
                    format=self._detect_format(filepath),
                    width=width,
                    height=height,
                    channels=channels,
                    dtype=str(np.dtype(img.mode)),
                )
        except Exception as e:
            logger.warning(f"Could not get metadata for {filepath}: {e}")
            # Возвращаем минимальные метаданные
            return ImageMetadata(
                filename=filepath.name,
                format=ImageFormat.UNKNOWN,
                width=0,
                height=0,
                channels=0,
                dtype='unknown',
            )
    
    def save_image(self, image: np.ndarray, 
                   filename: str,
                   metadata: Optional[ImageMetadata] = None,
                   format: str = 'tiff',
                   quality: int = 95) -> Optional[Path]:
        """
        Сохранение изображения с метаданными
        
        Args:
            image: Изображение для сохранения
            filename: Имя файла
            metadata: Метаданные для сохранения
            format: Формат сохранения ('tiff', 'jpg', 'png')
            quality: Качество для сжатых форматов (1-100)
            
        Returns:
            Path к сохранённому файлу или None
        """
        try:
            # Создание директории если нужно
            output_path = self.processed_dir / filename
            
            # Определение расширения
            if not output_path.suffix:
                output_path = output_path.with_suffix(f'.{format.lower()}')
            
            if format.lower() in ['tiff', 'tif', 'geotiff']:
                return self._save_as_geotiff(image, output_path, metadata)
            else:
                return self._save_as_standard(image, output_path, format, quality, metadata)
                
        except Exception as e:
            logger.error(f"Error saving image {filename}: {e}")
            return None
    
    def _save_as_geotiff(self, image: np.ndarray, 
                         output_path: Path,
                         metadata: Optional[ImageMetadata] = None) -> Optional[Path]:
        """Сохранение как GeoTIFF с геопривязкой"""
        try:
            # Подготовка профиля
            profile = self.tiff_profile.copy()
            profile.update({
                'height': image.shape[0],
                'width': image.shape[1],
                'count': image.shape[2] if len(image.shape) == 3 else 1,
                'dtype': image.dtype,
            })
            
            # Добавление геопривязки если есть
            if metadata and metadata.crs and metadata.bounds:
                profile.update({
                    'crs': metadata.crs,
                    'transform': rasterio.transform.from_bounds(*metadata.bounds, 
                                                               metadata.width, 
                                                               metadata.height),
                })
            
            with rasterio.open(output_path, 'w', **profile) as dst:
                # Запись данных
                if len(image.shape) == 3:
                    for i in range(image.shape[2]):
                        dst.write(image[:, :, i], i + 1)
                else:
                    dst.write(image, 1)
                
                # Запись метаданных
                if metadata:
                    tags = {}
                    if metadata.acquisition_date:
                        tags['acquisition_date'] = metadata.acquisition_date.isoformat()
                    if metadata.satellite:
                        tags['satellite'] = metadata.satellite
                    if metadata.cloud_cover is not None:
                        tags['cloud_cover'] = str(metadata.cloud_cover)
                    
                    dst.update_tags(**tags)
            
            logger.info(f"Saved GeoTIFF: {output_path}")
            return output_path
            
        except Exception as e:
            logger.error(f"Error saving GeoTIFF {output_path}: {e}")
            return None
    
    def _save_as_standard(self, image: np.ndarray,
                          output_path: Path,
                          format: str,
                          quality: int,
                          metadata: Optional[ImageMetadata] = None) -> Optional[Path]:
        """Сохранение в стандартных форматах"""
        try:
            # Конвертация для OpenCV
            if len(image.shape) == 3 and image.shape[2] == 3:
                save_image = cv2.cvtColor(image, cv2.COLOR_RGB2BGR)
            else:
                save_image = image
            
            # Сохранение
            if format.lower() in ['jpg', 'jpeg']:
                cv2.imwrite(str(output_path), save_image, 
                           [cv2.IMWRITE_JPEG_QUALITY, quality])
            elif format.lower() == 'png':
                cv2.imwrite(str(output_path), save_image, 
                           [cv2.IMWRITE_PNG_COMPRESSION, 9 - (quality // 11)])
            else:
                cv2.imwrite(str(output_path), save_image)
            
            # Добавление EXIF если есть
            if metadata and metadata.exif_data:
                self._write_exif(output_path, metadata.exif_data)
            
            logger.info(f"Saved image: {output_path}")
            return output_path
            
        except Exception as e:
            logger.error(f"Error saving image {output_path}: {e}")
            return None
    
    def resize_image(self, image: np.ndarray, 
                     target_size: Tuple[int, int],
                     preserve_aspect: bool = True,
                     interpolation: int = cv2.INTER_AREA) -> np.ndarray:
        """
        Изменение размера изображения
        
        Args:
            image: Входное изображение
            target_size: Целевой размер (ширина, высота)
            preserve_aspect: Сохранять ли пропорции
            interpolation: Метод интерполяции OpenCV
            
        Returns:
            Изменённое изображение
        """
        if image is None:
            return image
        
        height, width = image.shape[:2]
        target_width, target_height = target_size
        
        if preserve_aspect:
            # Вычисляем соотношение сторон
            ratio = min(target_width / width, target_height / height)
            new_width = int(width * ratio)
            new_height = int(height * ratio)
        else:
            new_width, new_height = target_width, target_height
        
        # Ресайз
        return cv2.resize(image, (new_width, new_height), interpolation=interpolation)
    
    def normalize_image(self, image: np.ndarray,
                        method: str = 'minmax',
                        target_range: Tuple[float, float] = (0, 255),
                        dtype: np.dtype = np.uint8) -> np.ndarray:
        """
        Нормализация изображения
        
        Args:
            image: Входное изображение
            method: Метод нормализации ('minmax', 'std', 'hist_equal')
            target_range: Целевой диапазон значений
            dtype: Тип данных результата
            
        Returns:
            Нормализованное изображение
        """
        if image is None:
            return image
        
        result = image.copy()
        
        if method == 'minmax':
            # Минимаксная нормализация
            min_val = np.min(result)
            max_val = np.max(result)
            
            if max_val > min_val:
                result = (result - min_val) / (max_val - min_val)
                result = result * (target_range[1] - target_range[0]) + target_range[0]
        
        elif method == 'std':
            # Стандартизация (z-score)
            mean = np.mean(result)
            std = np.std(result)
            
            if std > 0:
                result = (result - mean) / std
                # Масштабирование к целевому диапазону
                result = result * (target_range[1] - target_range[0]) / 6 + (target_range[0] + target_range[1]) / 2
        
        elif method == 'hist_equal':
            # Выравнивание гистограммы
            if len(result.shape) == 3:
                # Для цветных изображений
                result = cv2.cvtColor(result.astype(np.uint8), cv2.COLOR_RGB2YCrCb)
                result[:, :, 0] = cv2.equalizeHist(result[:, :, 0])
                result = cv2.cvtColor(result, cv2.COLOR_YCrCb2RGB)
            else:
                # Для одноканальных
                result = cv2.equalizeHist(result.astype(np.uint8))
        
        # Конвертация типа
        if dtype is not None:
            result = result.astype(dtype)
        
        return result
    
    def _detect_format(self, filepath: Path) -> ImageFormat:
        """Определение формата файла"""
        suffix = filepath.suffix.lower()
        return self.SUPPORTED_FORMATS.get(suffix, ImageFormat.UNKNOWN)
    
    def _generate_cache_key(self, filepath: Path, 
                           max_size: Optional[Tuple[int, int]], 
                           bands: Optional[List[int]]) -> str:
        """Генерация ключа для кэша"""
        key_parts = [
            str(filepath.absolute()),
            str(filepath.stat().st_mtime),  # Время изменения файла
            str(max_size),
            str(bands) if bands else 'all'
        ]
        key_string = '_'.join(key_parts)
        return hashlib.md5(key_string.encode()).hexdigest()
    
    def _save_to_cache(self, image: np.ndarray, cache_key: str):
        """Сохранение изображения в кэш"""
        cache_path = self.cache_dir / f"{cache_key}.npy"
        try:
            np.save(str(cache_path), image)
        except Exception as e:
            logger.warning(f"Could not save to cache: {e}")
    
    def _load_from_cache(self, cache_key: str) -> Optional[np.ndarray]:
        """Загрузка изображения из кэша"""
        cache_path = self.cache_dir / f"{cache_key}.npy"
        if cache_path.exists():
            try:
                return np.load(str(cache_path))
            except Exception as e:
                logger.warning(f"Could not load from cache: {e}")
        return None
    
    def _extract_exif(self, filepath: Path) -> Optional[Dict]:
        """Извлечение EXIF данных"""
        try:
            with Image.open(filepath) as img:
                exif_data = img._getexif()
                if exif_data:
                    # Конвертация тегов в читаемые имена
                    result = {}
                    for tag_id, value in exif_data.items():
                        tag = ExifTags.TAGS.get(tag_id, tag_id)
                        result[tag] = value
                    return result
        except Exception as e:
            logger.debug(f"Could not extract EXIF from {filepath}: {e}")
        return None
    
    def _parse_gps_coordinates(self, gps_info: Dict) -> Optional[GeoCoordinates]:
        """Парсинг GPS координат из EXIF"""
        try:
            def convert_to_degrees(value):
                """Конвертация GPS координат в градусы"""
                if isinstance(value, tuple):
                    d, m, s = value
                    return d + (m / 60.0) + (s / 3600.0)
                return float(value)
            
            latitude = convert_to_degrees(gps_info.get(2, (0, 0, 0)))
            latitude_ref = gps_info.get(1, 'N')
            if latitude_ref == 'S':
                latitude = -latitude
            
            longitude = convert_to_degrees(gps_info.get(4, (0, 0, 0)))
            longitude_ref = gps_info.get(3, 'E')
            if longitude_ref == 'W':
                longitude = -longitude
            
            altitude = gps_info.get(6, 0)
            altitude_ref = gps_info.get(5, 0)
            if altitude_ref == 1:  # Ниже уровня моря
                altitude = -altitude
            
            return GeoCoordinates(latitude=latitude, longitude=longitude, altitude=altitude)
            
        except Exception as e:
            logger.debug(f"Could not parse GPS coordinates: {e}")
            return None
    
    def _parse_date_from_tags(self, tags: Dict) -> Optional[datetime]:
        """Парсинг даты из тегов"""
        date_string = tags.get('acquisition_date') or tags.get('DATE_ACQUIRED')
        if date_string:
            try:
                return datetime.fromisoformat(date_string.replace('Z', ''))
            except ValueError:
                # Пробуем другие форматы
                for fmt in ['%Y-%m-%d', '%Y/%m/%d', '%Y%m%d']:
                    try:
                        return datetime.strptime(date_string, fmt)
                    except ValueError:
                        continue
        return None
    
    def _normalize_image(self, image: np.ndarray) -> np.ndarray:
        """Нормализация изображения к 8-битному формату"""
        if image.dtype != np.uint8:
            # Масштабирование к 0-255
            if image.max() > image.min():
                normalized = ((image - image.min()) / 
                            (image.max() - image.min()) * 255)
                return normalized.astype(np.uint8)
        return image.astype(np.uint8)
    
    def _write_exif(self, filepath: Path, exif_data: Dict):
        """Запись EXIF данных в изображение"""
        try:
            # Для сохранения EXIF требуется PIL
            pil_image = Image.open(filepath)
            
            # Конвертация тегов обратно в числовые ID
            exif_dict = {}
            for tag_name, value in exif_data.items():
                if isinstance(tag_name, str):
                    tag_id = None
                    for key, val in ExifTags.TAGS.items():
                        if val == tag_name:
                            tag_id = key
                            break
                    if tag_id:
                        exif_dict[tag_id] = value
            
            # Сохранение с EXIF
            output_path = filepath.with_suffix('.temp' + filepath.suffix)
            pil_image.save(output_path, exif=exif_dict)
            
            # Замена файла
            output_path.replace(filepath)
            
        except Exception as e:
            logger.warning(f"Could not write EXIF data: {e}")
    
    def clear_cache(self):
        """Очистка кэша"""
        try:
            for file in self.cache_dir.glob('*'):
                file.unlink()
            logger.info("Cache cleared")
        except Exception as e:
            logger.error(f"Error clearing cache: {e}")
    
    def get_cache_size(self) -> int:
        """Получение размера кэша в байтах"""
        total_size = 0
        for file in self.cache_dir.glob('*'):
            total_size += file.stat().st_size
        return total_size
    
    def batch_process(self, input_dir: Union[str, Path],
                      output_dir: Union[str, Path],
                      processing_func: callable,
                      file_pattern: str = "*.tif") -> List[Path]:
        """
        Пакетная обработка изображений
        
        Args:
            input_dir: Входная директория
            output_dir: Выходная директория
            processing_func: Функция обработки (принимает и возвращает np.ndarray)
            file_pattern: Паттерн для поиска файлов
            
        Returns:
            Список путей к обработанным файлам
        """
        input_path = Path(input_dir)
        output_path = Path(output_dir)
        output_path.mkdir(parents=True, exist_ok=True)
        
        processed_files = []
        
        # Поиск файлов по паттерну
        for file_path in input_path.glob(file_pattern):
            try:
                logger.info(f"Processing: {file_path.name}")
                
                # Загрузка
                image = self.load_image(file_path)
                if image is None:
                    continue
                
                # Обработка
                processed_image = processing_func(image)
                
                # Сохранение
                output_file = output_path / f"processed_{file_path.name}"
                saved_path = self.save_image(processed_image, output_file.name)
                
                if saved_path:
                    processed_files.append(saved_path)
                    
            except Exception as e:
                logger.error(f"Error processing {file_path}: {e}")
        
        logger.info(f"Processed {len(processed_files)} files")
        return processed_files


# Пример использования
if __name__ == "__main__":
    # Инициализация загрузчика
    loader = ImageLoader()
    
    # Пример загрузки изображения
    image = loader.load_image("data/satellite/sample.tif", max_size=(1024, 1024))
    
    if image is not None:
        print(f"Image loaded: {image.shape}")
        
        # Получение метаданных
        metadata = loader.get_metadata("data/satellite/sample.tif")
        if metadata:
            print(f"Metadata: {metadata.to_dict()}")
        
        # Сохранение обработанного изображения
        saved_path = loader.save_image(image, "processed_sample.jpg", metadata)
        if saved_path:
            print(f"Saved to: {saved_path}")
    
    # Пример пакетной обработки
    def enhance_contrast(img: np.ndarray) -> np.ndarray:
        """Пример функции для улучшения контраста"""
        if len(img.shape) == 3:
            img_yuv = cv2.cvtColor(img, cv2.COLOR_RGB2YUV)
            img_yuv[:,:,0] = cv2.equalizeHist(img_yuv[:,:,0])
            return cv2.cvtColor(img_yuv, cv2.COLOR_YUV2RGB)
        else:
            return cv2.equalizeHist(img)
    
    # processed = loader.batch_process("data/input", "data/output", enhance_contrast)
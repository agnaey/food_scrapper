"""Plate: finds dish photos on Talabat (and Noon, when it can be reached) for menu items without one."""
import os
import secrets
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent

try:
    from dotenv import load_dotenv
    load_dotenv(BASE_DIR / '.env')
except ImportError:
    pass


def _env_bool(name, default=False):
    return os.environ.get(name, str(default)).strip().lower() in ('1', 'true', 'yes', 'on')


def _secret_key():
    if os.environ.get('DJANGO_SECRET_KEY'):
        return os.environ['DJANGO_SECRET_KEY']
    key_file = BASE_DIR / '.secret_key'
    if not key_file.exists():
        key_file.write_text(secrets.token_urlsafe(50), encoding='utf-8')
    return key_file.read_text(encoding='utf-8').strip()


SECRET_KEY = _secret_key()
DEBUG = _env_bool('DJANGO_DEBUG', False)
ALLOWED_HOSTS = [h.strip() for h in os.environ.get('DJANGO_ALLOWED_HOSTS', 'localhost,127.0.0.1').split(',') if h.strip()]

INSTALLED_APPS = [
    'django.contrib.contenttypes',
    'django.contrib.staticfiles',
    'django.contrib.humanize',
    'finder',
]

MIDDLEWARE = [
    'django.middleware.security.SecurityMiddleware',
    'django.middleware.common.CommonMiddleware',
    'finder.middleware.AppWriteGuardMiddleware',
    'django.middleware.clickjacking.XFrameOptionsMiddleware',
]

ROOT_URLCONF = 'menu_shots.urls'
TEMPLATES = [{
    'BACKEND': 'django.template.backends.django.DjangoTemplates',
    'DIRS': [],
    'APP_DIRS': True,
    'OPTIONS': {'context_processors': ['django.template.context_processors.request']},
}]
WSGI_APPLICATION = 'menu_shots.wsgi.application'

DATABASES = {
    'default': {
        'ENGINE': 'django.db.backends.sqlite3',
        'NAME': Path(os.environ.get('PLATE_DB', BASE_DIR / 'plate.sqlite3')),
        'OPTIONS': {'timeout': 30},
    }
}
DEFAULT_AUTO_FIELD = 'django.db.models.BigAutoField'

LANGUAGE_CODE = 'en-us'
TIME_ZONE = 'Asia/Dubai'
USE_I18N = False
USE_TZ = True

STATIC_URL = 'static/'
# Saved dish photos: food_images/<Restaurant>/<No> - <Item>.jpg
MEDIA_ROOT = BASE_DIR / 'food_images'
MEDIA_URL = '/media/'
DATA_UPLOAD_MAX_MEMORY_SIZE = 20 * 1024 * 1024
FILE_UPLOAD_MAX_MEMORY_SIZE = 20 * 1024 * 1024

# The workbook offered for one-click import (also uploadable from the page)
DEFAULT_WORKBOOK = Path(os.environ.get(
    'PLATE_WORKBOOK', BASE_DIR.parent / 'missing photos.xlsx'))

# Talabat: which restaurants' menus are read. The area decides who delivers (Abu Hail covers
# Deira/Qusais/Nahda, where most Kerala restaurants are); 15 restaurants per page.
TALABAT_AREA = (1169, 'abu-hail')
TALABAT_CUISINES = [
    ('kerala', 8),          # parotta, beef fry, appam, Kerala sets, biryani, juices, falooda
    ('south-indian', 3),
    ('indo-chinese', 4),    # schezwan, manchurian, fried rice, noodles, chilli chicken
    ('cafeteria', 4),       # club sandwiches, zinger, fresh juices, milkshakes
    ('juices', 3),
    ('milkshakes', 2),
    ('burgers', 2),
    ('fried-chicken', 2),   # broasted meals, buckets
    ('mandi', 2),
    ('grills', 3),          # charcoal chicken, mixed grill, kabab
    ('biryani', 2),
]

LOGGING = {
    'version': 1,
    'disable_existing_loggers': False,
    'formatters': {'plain': {'format': '%(asctime)s %(levelname)s %(name)s: %(message)s'}},
    'handlers': {
        'console': {'class': 'logging.StreamHandler', 'formatter': 'plain'},
        'file': {'class': 'logging.handlers.RotatingFileHandler', 'filename': BASE_DIR / 'plate.log',
                 'maxBytes': 2 * 1024 * 1024, 'backupCount': 3, 'formatter': 'plain', 'encoding': 'utf-8'},
    },
    'loggers': {'finder': {'handlers': ['console', 'file'], 'level': 'INFO'}},
}

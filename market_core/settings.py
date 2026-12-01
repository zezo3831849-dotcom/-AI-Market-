"""
Django settings for AI-Powered Market Manager.
"""

from pathlib import Path
import os

# Build paths inside the project like this: BASE_DIR / 'subdir'.
BASE_DIR = Path(__file__).resolve().parent.parent

# Load local environment variables from .env if present
env_file = BASE_DIR / '.env'
if env_file.exists():
    try:
        with open(env_file, 'r', encoding='utf-8') as f:
            for line in f:
                line = line.strip()
                if line and not line.startswith('#') and '=' in line:
                    k, v = line.split('=', 1)
                    os.environ.setdefault(k.strip(), v.strip())
    except Exception:
        pass

def _env_bool(name, default=False):
    v = os.environ.get(name)
    if v is None:
        return default
    return v.strip().lower() in ('1', 'true', 'yes', 'on')


# DEBUG is OFF unless explicitly turned on (local use: set DEBUG=1).
DEBUG = _env_bool('DEBUG', False)


def _load_secret_key():
    """Secret key comes from the environment. If missing, a random key is generated once and
    stored in .secret_key (git-ignored, owner-only) so sessions survive restarts. Never hardcoded."""
    key = os.environ.get('SECRET_KEY') or os.environ.get('DJANGO_SECRET_KEY')
    if key:
        return key
    key_file = BASE_DIR / '.secret_key'
    try:
        if key_file.exists():
            saved = key_file.read_text(encoding='utf-8').strip()
            if len(saved) >= 50:
                return saved
        from django.core.management.utils import get_random_secret_key
        new_key = get_random_secret_key()
        key_file.write_text(new_key, encoding='utf-8')
        try:
            os.chmod(key_file, 0o600)
        except OSError:
            pass
        return new_key
    except OSError:
        from django.core.management.utils import get_random_secret_key
        return get_random_secret_key()


SECRET_KEY = _load_secret_key()

# Hosts: explicit list (env ALLOWED_HOSTS, comma separated). Defaults: local + the tunnel/cloud domains this
# project documents. Never '*'.
ALLOWED_HOSTS = [h.strip() for h in os.environ.get(
    'ALLOWED_HOSTS',
    'localhost,127.0.0.1,[::1],.run.app,.appspot.com,.trycloudflare.com,.loca.lt,.ngrok-free.app,.ngrok.io,'
    '.serveo.net,.pinggy.link,.onrender.com,.up.railway.app'
).split(',') if h.strip()]

# HTTPS: enforced whenever DEBUG is off (set MM_FORCE_HTTPS=0 for plain-HTTP local/LAN use or when TLS is
# terminated by a tunnel that does not send X-Forwarded-Proto).
import sys
FORCE_HTTPS = _env_bool('MM_FORCE_HTTPS', not DEBUG) and 'test' not in sys.argv  # the test client speaks plain HTTP
SECURE_PROXY_SSL_HEADER = ('HTTP_X_FORWARDED_PROTO', 'https')
SECURE_SSL_REDIRECT = FORCE_HTTPS
SECURE_HSTS_SECONDS = 31536000 if FORCE_HTTPS else 0
SECURE_HSTS_INCLUDE_SUBDOMAINS = FORCE_HTTPS
SECURE_HSTS_PRELOAD = False
SESSION_COOKIE_SECURE = FORCE_HTTPS
CSRF_COOKIE_SECURE = FORCE_HTTPS
SESSION_COOKIE_HTTPONLY = True
CSRF_COOKIE_HTTPONLY = False  # the POS JavaScript reads the CSRF token from the cookie
SESSION_COOKIE_SAMESITE = 'Lax'
CSRF_COOKIE_SAMESITE = 'Lax'
SESSION_COOKIE_AGE = 60 * 60 * 12  # 12 hours
SESSION_SAVE_EVERY_REQUEST = False
SECURE_CONTENT_TYPE_NOSNIFF = True
SECURE_REFERRER_POLICY = 'same-origin'
SECURE_CROSS_ORIGIN_OPENER_POLICY = 'same-origin'
X_FRAME_OPTIONS = 'DENY'
PASSWORD_RESET_TIMEOUT = 60 * 60  # reset links (if ever enabled) expire after 1 hour
DATA_UPLOAD_MAX_MEMORY_SIZE = 10 * 1024 * 1024
FILE_UPLOAD_MAX_MEMORY_SIZE = 5 * 1024 * 1024
DATA_UPLOAD_MAX_NUMBER_FIELDS = 2000

# Admin site path (change it with MM_ADMIN_URL, e.g. "control-panel-x7/")
ADMIN_URL = os.environ.get('MM_ADMIN_URL', 'admin/').strip('/') + '/'

# Application definition
INSTALLED_APPS = [
    'django.contrib.admin',
    'django.contrib.auth',
    'django.contrib.contenttypes',
    'django.contrib.sessions',
    'django.contrib.messages',
    'django.contrib.staticfiles',
    'django.contrib.humanize',
    
    # Internal project apps
    'apps.accounts',
    'apps.core',
    'apps.inventory',
    'apps.sales',
    'apps.expenses',
    'apps.suppliers',
    'apps.intelligence',
]

MIDDLEWARE = [
    'django.middleware.security.SecurityMiddleware',
    'apps.core.middleware.SecurityHeadersMiddleware',
    'django.middleware.gzip.GZipMiddleware',
    'whitenoise.middleware.WhiteNoiseMiddleware',
    'django.contrib.sessions.middleware.SessionMiddleware',
    'django.middleware.common.CommonMiddleware',
    'django.middleware.csrf.CsrfViewMiddleware',
    'django.contrib.auth.middleware.AuthenticationMiddleware',
    'apps.core.middleware.AdminGuardMiddleware',
    'django.contrib.messages.middleware.MessageMiddleware',
    'django.middleware.clickjacking.XFrameOptionsMiddleware',
]

ROOT_URLCONF = 'market_core.urls'

TEMPLATES = [
    {
        'BACKEND': 'django.template.backends.django.DjangoTemplates',
        'DIRS': [BASE_DIR / 'templates'],
        'APP_DIRS': True,
        'OPTIONS': {
            'context_processors': [
                'django.template.context_processors.debug',
                'django.template.context_processors.request',
                'django.contrib.auth.context_processors.auth',
                'django.contrib.messages.context_processors.messages',
                'apps.core.context_processors.global_settings',
            ],
        },
    },
]

WSGI_APPLICATION = 'market_core.wsgi.application'

DATABASES = {
    'default': {
        'ENGINE': 'django.db.backends.sqlite3',
        'NAME': os.environ.get('MM_DB_PATH') or (BASE_DIR / 'db.sqlite3'),
    }
}

# Shared cache (file based) so login/API throttle counters are shared by all gunicorn workers.
_CACHE_DIR = os.environ.get('MM_CACHE_DIR') or str(BASE_DIR / '.cache')
CACHES = {
    'default': {
        'BACKEND': 'django.core.cache.backends.filebased.FileBasedCache',
        'LOCATION': _CACHE_DIR,
    }
}

AUTH_USER_MODEL = 'accounts.User'

AUTH_PASSWORD_VALIDATORS = [
    {
        'NAME': 'django.contrib.auth.password_validation.UserAttributeSimilarityValidator',
    },
    {
        'NAME': 'django.contrib.auth.password_validation.MinimumLengthValidator',
        'OPTIONS': {'min_length': 8},
    },
    {
        'NAME': 'django.contrib.auth.password_validation.CommonPasswordValidator',
    },
    {
        'NAME': 'django.contrib.auth.password_validation.NumericPasswordValidator',
    },
]

LANGUAGE_CODE = 'ar'
TIME_ZONE = 'Africa/Cairo'
USE_I18N = True
USE_TZ = True

STATIC_URL = '/static/'
STATICFILES_DIRS = [BASE_DIR / 'static']
STATIC_ROOT = BASE_DIR / 'staticfiles'

MEDIA_URL = '/media/'
MEDIA_ROOT = BASE_DIR / 'media'

BACKUPS_DIR = BASE_DIR / 'backups'
BACKUPS_DIR.mkdir(exist_ok=True)

DEFAULT_AUTO_FIELD = 'django.db.models.BigAutoField'

LOGIN_URL = 'accounts:login'
LOGIN_REDIRECT_URL = 'core:dashboard'
LOGOUT_REDIRECT_URL = 'accounts:login'

CSRF_TRUSTED_ORIGINS = [
    'http://127.0.0.1:8000',
    'http://localhost:8000',
    'https://*.run.app',
    'https://*.appspot.com',
    'https://*.trycloudflare.com',
    'https://*.loca.lt',
    'https://*.ngrok-free.app',
    'https://*.ngrok.io',
    'https://*.serveo.net',
    'https://*.pinggy.link',
    'https://*.onrender.com',
    'https://*.up.railway.app',
]

# Google Gemini AI Configuration
GEMINI_API_KEY = os.environ.get('GEMINI_API_KEY', '')
GEMINI_MODELS = [
    'gemini-3-flash-preview',
    'gemini-3.5-flash-lite',
    'gemini-3.5-flash',
    'gemini-flash-lite-latest',
]

# Static Files Caching
WHITENOISE_USE_FINDERS = True
WHITENOISE_MAX_AGE = 31536000  # 1 year caching for static assets

# SQLite High-Performance Optimization (WAL mode + RAM caching)
from django.db.backends.signals import connection_created

def configure_sqlite_performance(sender, connection, **kwargs):
    if connection.vendor == 'sqlite':
        cursor = connection.cursor()
        cursor.execute('PRAGMA journal_mode = WAL;')
        cursor.execute('PRAGMA synchronous = NORMAL;')
        cursor.execute('PRAGMA cache_size = -64000;')  # 64MB cache
        cursor.execute('PRAGMA temp_store = MEMORY;')

connection_created.connect(configure_sqlite_performance)



# Security logging: failed logins, throttling, denied access (console + rotating file)
LOG_DIR = BASE_DIR / 'logs'
try:
    LOG_DIR.mkdir(exist_ok=True)
except OSError:
    LOG_DIR = BASE_DIR
LOGGING = {
    'version': 1,
    'disable_existing_loggers': False,
    'formatters': {'std': {'format': '%(asctime)s %(levelname)s %(name)s %(message)s'}},
    'handlers': {
        'console': {'class': 'logging.StreamHandler', 'formatter': 'std'},
        'security_file': {'class': 'logging.handlers.RotatingFileHandler', 'formatter': 'std',
                          'filename': str(LOG_DIR / 'security.log'), 'maxBytes': 2_000_000, 'backupCount': 5,
                          'encoding': 'utf-8'},
    },
    'loggers': {
        'security': {'handlers': ['console', 'security_file'], 'level': 'INFO', 'propagate': False},
        'django.security': {'handlers': ['console', 'security_file'], 'level': 'WARNING', 'propagate': False},
    },
}

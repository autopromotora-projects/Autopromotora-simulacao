from pathlib import Path

import environ

BASE_DIR = Path(__file__).resolve().parent.parent

env = environ.Env()
environ.Env.read_env(BASE_DIR / ".env")

SECRET_KEY = env("DJANGO_SECRET_KEY", default="dev-insecure-change-me")
DEBUG = env.bool("DJANGO_DEBUG", default=False)
ALLOWED_HOSTS = env.list("DJANGO_ALLOWED_HOSTS", default=["localhost", "127.0.0.1"])

INSTALLED_APPS = [
    "django.contrib.contenttypes",
    "django.contrib.auth",
    "django.contrib.staticfiles",
    "rest_framework",
    "core",
    "fgts",
    "clt",
]

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "core.middleware.CorrelationIdMiddleware",
    "django.middleware.common.CommonMiddleware",
]

ROOT_URLCONF = "config.urls"
WSGI_APPLICATION = "config.wsgi.application"

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [],
        "APP_DIRS": True,
        "OPTIONS": {"context_processors": []},
    }
]

DATABASES = {
    "default": env.db(
        "DATABASE_URL",
        default="postgres://simulacoes:simulacoes@localhost:5432/simulacoes",
    )
}
DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

REDIS_URL = env("REDIS_URL", default="redis://localhost:6379/0")
CACHES = {
    "default": {
        "BACKEND": "django.core.cache.backends.redis.RedisCache",
        "LOCATION": env("CACHE_URL", default=REDIS_URL),
    }
}

LANGUAGE_CODE = "pt-br"
TIME_ZONE = "America/Sao_Paulo"
USE_I18N = True
USE_TZ = True
STATIC_URL = "static/"

# --- API interna -------------------------------------------------------------
INTERNAL_API_KEY = env("INTERNAL_API_KEY", default="")
# Chave Fernet dos logins dos operadores nos bancos (core.operators). Trocar a chave invalida os logins salvos.
CREDENTIALS_KEY = env("CREDENTIALS_KEY", default="")

REST_FRAMEWORK = {
    "DEFAULT_AUTHENTICATION_CLASSES": [],
    "DEFAULT_PERMISSION_CLASSES": ["core.api.auth.HasInternalApiKey"],
    "DEFAULT_RENDERER_CLASSES": ["rest_framework.renderers.JSONRenderer"],
    "DEFAULT_PARSER_CLASSES": ["rest_framework.parsers.JSONParser"],
    "EXCEPTION_HANDLER": "core.api.exceptions.api_exception_handler",
    "UNAUTHENTICATED_USER": None,
}

# --- Celery ------------------------------------------------------------------
CELERY_BROKER_URL = env("CELERY_BROKER_URL", default=REDIS_URL)
CELERY_RESULT_BACKEND = None
CELERY_TASK_ALWAYS_EAGER = env.bool("CELERY_TASK_ALWAYS_EAGER", default=False)
CELERY_TASK_EAGER_PROPAGATES = True
CELERY_TASK_ACKS_LATE = True
CELERY_TASK_SERIALIZER = "json"
CELERY_ACCEPT_CONTENT = ["json"]

# --- Parceiros -----------------------------------------------------------------
# Módulo de cada parceiro conhecido. Ele expõe `PARTNER` (integrations.base.registry.PartnerInfo).
# O domínio nunca importa estes módulos diretamente: só o registry, e de forma preguiçosa.
PARTNER_MODULES = {
    "v8": "integrations.v8",
    "presenca": "integrations.presenca",
    "hubcredito": "integrations.hubcredito",
    "c6": "integrations.c6",
    "unno": "integrations.unno",
}
ENABLED_PARTNERS = [s.strip() for s in env.list("ENABLED_PARTNERS", default=["v8"]) if s.strip()]  # "v8, unno" também vale

# Handler de domínio que recebe os eventos de webhook normalizados de cada produto.
PRODUCT_WEBHOOK_HANDLERS = {
    "fgts": "fgts.services.handle_webhook_event",
    "clt": "clt.services.handle_webhook_event",
}

# Polling (parceiros sem webhook): backoff exponencial limitado.
BALANCE_POLLING_BASE_DELAY_SECONDS = env.int("BALANCE_POLLING_BASE_DELAY_SECONDS", default=5)
BALANCE_POLLING_MAX_DELAY_SECONDS = env.int("BALANCE_POLLING_MAX_DELAY_SECONDS", default=300)
BALANCE_POLLING_MAX_ATTEMPTS = env.int("BALANCE_POLLING_MAX_ATTEMPTS", default=20)

# --- Logging -----------------------------------------------------------------
LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "filters": {
        "mask_sensitive": {"()": "core.logging.MaskSensitiveDataFilter"},
        "correlation": {"()": "core.logging.CorrelationIdFilter"},
    },
    "formatters": {
        "default": {
            "format": "%(asctime)s %(levelname)s %(name)s [%(correlation_id)s] %(message)s",
        }
    },
    "handlers": {
        "console": {
            "class": "logging.StreamHandler",
            "filters": ["mask_sensitive", "correlation"],
            "formatter": "default",
        }
    },
    "root": {"handlers": ["console"], "level": env("LOG_LEVEL", default="INFO")},
}

from .settings import *  # noqa: F401,F403
from .settings import env

# Por padrão os testes usam SQLite em memória (nenhum serviço externo é necessário).
# Para rodar contra o Postgres do docker-compose, defina TEST_DATABASE_URL.
DATABASES = {"default": env.db("TEST_DATABASE_URL", default="sqlite://:memory:")}
CACHES = {"default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache"}}
CELERY_TASK_ALWAYS_EAGER = True
CELERY_TASK_EAGER_PROPAGATES = True
CELERY_BROKER_URL = "memory://"
INTERNAL_API_KEY = "test-api-key"
ENABLED_PARTNERS = ["v8"]
PASSWORD_HASHERS = ["django.contrib.auth.hashers.MD5PasswordHasher"]
CREDENTIALS_KEY = "0A4XXOSFVxF8ckOxTUB0CsriLCvrbEO_KCHbj0ioIrs="

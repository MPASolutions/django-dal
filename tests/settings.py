"""Minimal settings to exercise the package on its own, without a host project."""

SECRET_KEY = "django-dal-tests"
DEBUG = False
# the JWT tests use the host names of an issuer and of an audience
ALLOWED_HOSTS = ["*"]
USE_TZ = True
TIME_ZONE = "UTC"
LANGUAGE_CODE = "en"

DATABASES = {
    "default": {
        "ENGINE": "django.db.backends.sqlite3",
        "NAME": ":memory:",
    }
}

INSTALLED_APPS = [
    "django.contrib.contenttypes",
    "django.contrib.auth",
    "django.contrib.sessions",
    "mptt",
    "django_dal",
    "tests.testapp",
]

MIDDLEWARE = [
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django_dal.middleware.ContextParamsMiddleware",
]

ROOT_URLCONF = "tests.urls"

CONTEXT_PARAMS = "tests.testapp.params.ProjectContextParams"

DJANGO_DAL_RULES = []

# MD5 keeps the many users the suite creates cheap
PASSWORD_HASHERS = ["django.contrib.auth.hashers.MD5PasswordHasher"]

DEFAULT_AUTO_FIELD = "django.db.models.AutoField"

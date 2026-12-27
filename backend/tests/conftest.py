import os

# Force isolated settings before app.main is imported. Tests must never inherit a
# developer's PostgreSQL DATABASE_URL from their shell environment.
os.environ["APP_ENV"] = "test"
os.environ["APP_NAME"] = "Krikbuzz Test API"
os.environ["DATABASE_URL"] = "sqlite+pysqlite:///:memory:"
os.environ["API_PREFIX"] = "/api"
os.environ["JWT_SECRET_KEY"] = "test-only-secret-key-that-is-long-enough-for-hs256"
os.environ["JWT_ALGORITHM"] = "HS256"
os.environ["ACCESS_TOKEN_EXPIRE_MINUTES"] = "15"
os.environ["ADMIN_EMAIL"] = "admin@example.com"

web: cd backend && pip install -e . && alembic upgrade head && python -m app.simulator init-demo ; uvicorn app.main:app --host 0.0.0.0 --port $PORT --workers 2

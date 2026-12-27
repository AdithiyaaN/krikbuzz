#!/bin/bash
set -e
echo "Running migrations..."
alembic upgrade head
echo "Initializing demo match..."
python -m app.simulator init-demo || true
echo "Bootstrapping admin..."
python -m app.cli bootstrap-admin || true
echo "Starting API server..."
exec uvicorn app.main:app --host 0.0.0.0 --port "${PORT:-8000}" --workers 2

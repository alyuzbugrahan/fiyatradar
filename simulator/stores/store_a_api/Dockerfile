FROM python:3.12-slim

WORKDIR /app
RUN pip install --no-cache-dir "fastapi==0.165.0" "uvicorn==0.54.0"

# Only the API package; snapshots and the clock are mounted read-only at runtime.
COPY simulator/__init__.py simulator/__init__.py
COPY simulator/stores/__init__.py simulator/stores/__init__.py
COPY simulator/stores/store_a_api/__init__.py simulator/stores/store_a_api/app.py simulator/stores/store_a_api/

EXPOSE 8000
CMD ["uvicorn", "simulator.stores.store_a_api.app:app_from_env", "--factory", "--host", "0.0.0.0", "--port", "8000"]

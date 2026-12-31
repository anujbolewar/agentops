FROM python:3.12-slim
WORKDIR /app
COPY requirements.txt .
RUN python -m pip install --no-cache-dir -r requirements.txt
COPY --chmod=644 *.py ./
COPY --chmod=755 web/ ./web/
USER 10001
CMD ["uvicorn","api:app","--host","0.0.0.0","--port","8080"]

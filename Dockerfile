FROM python:3.12-slim
WORKDIR /app
COPY serving/requirements.txt /app/serving/
RUN pip install --no-cache-dir -r serving/requirements.txt
COPY serving/drift.py serving/api.py serving/__init__.py /app/serving/
COPY src/basket.bin /app/src/basket.bin
USER 10001:10001
EXPOSE 8000
HEALTHCHECK --interval=10s --timeout=3s CMD python -c "import urllib.request; urllib.request.urlopen('http://localhost:8000/ready', timeout=2)"
CMD ["python","-m","uvicorn","serving.api:app","--host","0.0.0.0","--port","8000","--no-access-log"]

FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    DATA_DIR=/data \
    TZ=Asia/Jakarta

WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY app ./app
COPY wsgi.py manage.py ./

RUN useradd --create-home --uid 1000 bsb && mkdir -p /data && chown -R bsb:bsb /data
USER bsb
VOLUME ["/data"]
EXPOSE 8000

# 1 proses (thread optimasi berbagi memori), 8 thread untuk melayani halaman.
CMD ["gunicorn", "--bind", "0.0.0.0:8000", "--workers", "1", "--threads", "8", "--timeout", "300", \
     "--access-logfile", "-", "--error-logfile", "-", "--forwarded-allow-ips", "*", "wsgi:app"]

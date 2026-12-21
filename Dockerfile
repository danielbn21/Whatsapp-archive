FROM python:3.12-slim
WORKDIR /app
RUN pip install --no-cache-dir flask gunicorn whatsapp-chat-exporter==0.14.0 \
  https://github.com/ElDavoo/wa-crypt-tools/archive/refs/heads/main.zip
COPY app.py .
COPY static static
CMD ["gunicorn","-b","0.0.0.0:8000","--threads","8","--access-logfile","-","app:app"]

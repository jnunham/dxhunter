FROM python:3.12-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /srv/hunter
COPY requirements.txt .
RUN pip install --disable-pip-version-check --no-cache-dir -r requirements.txt
COPY app app
RUN chmod -R a+rX app
USER 10001:10001
EXPOSE 8096 2237/udp
CMD ["python","-m","uvicorn","app.main:app","--host","0.0.0.0","--port","8096","--workers","1","--no-access-log","--ssl-keyfile","/run/dxhunter/tls.key","--ssl-certfile","/run/dxhunter/tls.crt"]


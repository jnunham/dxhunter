FROM python:3.12-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 DXH_DATA=/data
WORKDIR /srv/hunter
COPY requirements.txt .
RUN pip install --disable-pip-version-check --no-cache-dir -r requirements.txt
COPY app app
# /data is created here (owned by the app user) so a fresh named volume
# inherits the right ownership and nothing needs chown on the host.
RUN chmod -R a+rX app \
 && install -d -m 0700 -o 10001 -g 10001 /data
USER 10001:10001
VOLUME ["/data"]
EXPOSE 8096/tcp 2237/udp
HEALTHCHECK --interval=30s --timeout=5s --start-period=30s --retries=3 \
  CMD ["python", "-m", "app.healthcheck"]
CMD ["python", "-m", "app.run"]
# Which commit this image was built from (set by the updater).
ARG APP_REVISION=""
LABEL org.opencontainers.image.revision=$APP_REVISION

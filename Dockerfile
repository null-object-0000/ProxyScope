FROM python:3.12-slim
WORKDIR /app
ENV HOME=/data PYTHONDONTWRITEBYTECODE=1
COPY scope.py discovery.py budget.py health.py index.html quality-panel.html console.js quality.js ./
RUN mkdir /data && chown 10001:10001 /data
USER 10001:10001
VOLUME /data
ENTRYPOINT ["python","scope.py","--config","/config/clients.json"]

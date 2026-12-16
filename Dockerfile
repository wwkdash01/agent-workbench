FROM node:24-alpine AS web
WORKDIR /web
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci --ignore-scripts --no-audit
COPY frontend/index.html ./
COPY frontend/src ./src
RUN npm run build

FROM python:3.12-slim
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1
WORKDIR /opt/starter
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY workbench ./workbench
COPY --from=web /web/dist ./frontend/dist
USER 10001:10001
EXPOSE 8000
CMD ["python","-m","uvicorn","workbench.main:create_app","--factory","--host","0.0.0.0","--port","8000","--no-access-log"]

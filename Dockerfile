FROM node:24-bookworm-slim AS web
WORKDIR /web
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci --ignore-scripts --no-audit
COPY frontend/index.html frontend/vite.config.js ./
COPY frontend/src ./src
COPY frontend/ui ./ui
ARG VITE_WORKBENCH_PLATFORM_TABS=0
ARG VITE_WORKBENCH_NATIVE_NON1=0
ARG VITE_WORKBENCH_PAGES=[]
RUN npm run build

FROM python:3.12-slim
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1
WORKDIR /opt/starter
COPY backend/requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY backend/workbench ./backend/workbench
COPY backend/agent_workbench ./backend/agent_workbench
COPY --from=web /web/dist ./frontend/dist
RUN chmod -R a+rX backend frontend/dist
ENV PYTHONPATH=/opt/starter/backend
USER 10001:10001
EXPOSE 8000
CMD ["python","-m","uvicorn","workbench.main:create_app","--factory","--host","0.0.0.0","--port","8000","--no-access-log"]

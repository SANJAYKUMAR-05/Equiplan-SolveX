FROM node:24-bookworm-slim AS web
WORKDIR /src/frontend
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY frontend/ ./
ARG VITE_SUPABASE_URL
ARG VITE_SUPABASE_PUBLISHABLE_KEY
ENV VITE_SUPABASE_URL=$VITE_SUPABASE_URL VITE_SUPABASE_PUBLISHABLE_KEY=$VITE_SUPABASE_PUBLISHABLE_KEY
RUN npm run build

FROM python:3.12-slim-bookworm
WORKDIR /app
COPY requirements_v1.txt requirements_app.txt ./
RUN pip install --no-cache-dir -r requirements_app.txt
COPY equiplan_poc.py ./
COPY equiplan_v1 ./equiplan_v1
COPY equiplan_app ./equiplan_app
COPY --from=web /src/frontend/dist ./frontend/dist
RUN useradd --create-home --uid 10001 equiplan && chown -R equiplan:equiplan /app
USER equiplan
EXPOSE 8000
CMD ["python","-m","uvicorn","equiplan_app.api:create_app","--factory","--host","0.0.0.0","--port","8000"]

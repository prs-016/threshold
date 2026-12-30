# THRESHOLD frontend. Build context is the threshold/ folder (see docker-compose.yml):
#   docker build -f frontend/Dockerfile --build-arg VITE_API_URL=https://api.example.com -t threshold-web .
#
# Targets:
#   dev      -> Vite dev server on :3000 (docker compose uses this for hot reload)
#   runtime  -> (default) static build served by nginx with an SPA fallback

FROM node:20-alpine AS deps
WORKDIR /app
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci --no-audit --no-fund

FROM deps AS dev
COPY frontend/ ./
EXPOSE 3000
CMD ["npm", "run", "dev", "--", "--host", "0.0.0.0", "--port", "3000"]

FROM deps AS build
# Vite inlines these at build time; both may stay empty (demo mode).
ARG VITE_API_URL=""
ARG VITE_STRIPE_PUBLISHABLE_KEY=""
ENV VITE_API_URL=$VITE_API_URL \
    VITE_STRIPE_PUBLISHABLE_KEY=$VITE_STRIPE_PUBLISHABLE_KEY
COPY frontend/ ./
RUN npm run build

FROM nginx:1.27-alpine AS runtime
# The nginx image renders /etc/nginx/templates/*.template with envsubst at start,
# so hosts that inject $PORT (Render, Railway, Fly) work without changes.
ENV PORT=3000
COPY frontend/nginx.conf.template /etc/nginx/templates/default.conf.template
COPY --from=build /app/dist /usr/share/nginx/html
EXPOSE 3000

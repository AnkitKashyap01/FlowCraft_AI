FROM node:24-slim
WORKDIR /app
RUN npm install --global pnpm@10.28.2
COPY package.json pnpm-workspace.yaml pnpm-lock.yaml ./
COPY apps/web/package.json apps/web/
COPY services/code-runner/package.json services/code-runner/
RUN pnpm install --frozen-lockfile
COPY apps/web apps/web
ARG VITE_API_BASE_URL=http://localhost:8000/api/v1
ENV VITE_API_BASE_URL=$VITE_API_BASE_URL
RUN pnpm build
FROM nginx:stable-alpine
COPY infra/docker/web.nginx.conf /etc/nginx/conf.d/default.conf
COPY --from=0 /app/apps/web/dist /usr/share/nginx/html

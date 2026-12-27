FROM node:24-slim
WORKDIR /app
RUN npm install --global pnpm@10.28.2
COPY package.json pnpm-workspace.yaml pnpm-lock.yaml ./
COPY apps/web/package.json apps/web/
COPY services/code-runner/package.json services/code-runner/
RUN pnpm --filter @flowcraft/code-runner install --prod --frozen-lockfile
COPY services/code-runner/server.js services/code-runner/execute.js services/code-runner/
USER node
CMD ["node", "services/code-runner/server.js"]

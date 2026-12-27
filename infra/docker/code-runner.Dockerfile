FROM node:24-slim
WORKDIR /runner
COPY services/code-runner/server.js services/code-runner/package.json ./
USER node
CMD ["node", "server.js"]

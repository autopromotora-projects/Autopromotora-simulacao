FROM node:20-alpine AS build
WORKDIR /app
COPY package.json package-lock.json ./
RUN npm ci
COPY . .
RUN npm run build

FROM node:20-alpine
ENV NODE_ENV=production PORT=3000 HOSTNAME=0.0.0.0
WORKDIR /app
COPY --from=build /app/.next/standalone ./
COPY --from=build /app/.next/static ./.next/static
# Sem pasta public/ (vazia, o git não versiona). Ao adicionar arquivos nela: COPY --from=build /app/public ./public
USER node
EXPOSE 3000
# BACKEND_URL e INTERNAL_API_KEY são lidos em tempo de execução (variáveis do container).
CMD ["node", "server.js"]

# tree-app. `deps` has node_modules (built for Linux, so never the Windows copy in the
# folder); the dev server (docker-compose.dev.yml) runs from it with the source bind-mounted.
# The default target builds the app and serves the production build. No data goes in:
# the app reads everything through dna-api and the database at run time.
FROM node:22-slim AS deps
WORKDIR /app
COPY package.json package-lock.json ./
RUN npm ci

FROM deps AS build
COPY . .
RUN npm run build

FROM node:22-slim AS prod
WORKDIR /app
ENV NODE_ENV=production
COPY --from=build /app/package.json /app/next.config.ts ./
COPY --from=build /app/node_modules ./node_modules
COPY --from=build /app/.next ./.next
EXPOSE 3110
CMD ["npm", "run", "start"]

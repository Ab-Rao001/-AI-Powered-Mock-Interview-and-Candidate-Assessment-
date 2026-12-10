FROM node:22-alpine AS build
WORKDIR /app
COPY frontend/package*.json ./
RUN npm ci
COPY frontend/ ./
# The site's https address: canonical link, social preview tags and sitemap (see scripts/prerender.mjs).
ARG PUBLIC_APP_URL=
RUN PUBLIC_APP_URL="$PUBLIC_APP_URL" npm run build

FROM nginx:1.29-alpine
COPY frontend/nginx.conf /etc/nginx/conf.d/default.conf
COPY --from=build /app/dist /usr/share/nginx/html
EXPOSE 80

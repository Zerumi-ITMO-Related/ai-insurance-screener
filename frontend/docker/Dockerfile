# Фронтенд собирается в статику Vite и отдаётся nginx. Vite подставляет
# VITE_API_BASE_URL на сборке, поэтому адрес API — build-arg, а не переменная
# рантайма: браузер обращается к опубликованному порту API напрямую.
FROM node:22-alpine AS build
WORKDIR /app

COPY package.json package-lock.json ./
RUN npm ci

COPY . .
ARG VITE_API_BASE_URL=http://localhost:8080
ENV VITE_API_BASE_URL=${VITE_API_BASE_URL}
RUN npm run build

FROM nginx:1.27-alpine
COPY docker/nginx.conf /etc/nginx/conf.d/default.conf
COPY --from=build /app/dist /usr/share/nginx/html
EXPOSE 80

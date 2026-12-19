FROM node:18-alpine AS build
WORKDIR /app
COPY dashboard/package.json ./
RUN npm install
COPY dashboard/ .
ARG VITE_API_URL=http://localhost:8000
ARG VITE_API_KEY=change-me-to-a-strong-random-key
ENV VITE_API_URL=$VITE_API_URL
ENV VITE_API_KEY=$VITE_API_KEY
RUN npm run build

FROM nginx:alpine
COPY --from=build /app/dist /usr/share/nginx/html
EXPOSE 80
CMD ["nginx", "-g", "daemon off;"]

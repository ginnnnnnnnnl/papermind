# Stage 1: build the React app. VITE_API_URL is empty, so the app calls
# /api/... on the same address it was loaded from (nginx forwards it).
FROM node:20-alpine AS build
WORKDIR /app
COPY package*.json ./
RUN npm ci
COPY . .
ENV VITE_API_URL=""
RUN npm run build

# Stage 2: nginx serves the built files and forwards /api, /admin, /static to Django.
FROM nginx:1.27-alpine
COPY nginx.conf /etc/nginx/conf.d/default.conf
COPY --from=build /app/dist /usr/share/nginx/html

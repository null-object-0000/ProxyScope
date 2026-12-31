FROM node:22-alpine AS web
WORKDIR /src
COPY package*.json tsconfig.json ./
RUN npm ci
COPY web ./web
RUN npm run web

FROM golang:1.25-alpine AS build
WORKDIR /src
COPY go.mod go.sum ./
RUN go mod download
COPY *.go *.html package.json ./
COPY --from=web /src/web ./web
RUN CGO_ENABLED=0 go build -trimpath -ldflags="-s -w" -o /proxyscope .

FROM alpine:3.22
RUN apk add --no-cache ca-certificates tzdata && mkdir /data && chown 10001:10001 /data
COPY --from=build /proxyscope /usr/local/bin/proxyscope
ENV HOME=/data
USER 10001:10001
VOLUME /data
ENTRYPOINT ["proxyscope","--config","/config/clients.json"]

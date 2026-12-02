# The DX Hunter updater (same as QTHClock's): git + the Docker CLI with Compose, plus a tiny Go
# service. Built from the repo root by compose.yaml.
FROM golang:1.22-alpine AS build
WORKDIR /src
COPY updater/ ./
RUN CGO_ENABLED=0 go build -trimpath -ldflags="-s -w" -o /out/updater .

FROM alpine:3.20
RUN apk add --no-cache git docker-cli docker-cli-compose docker-cli-buildx ca-certificates
COPY --from=build /out/updater /usr/local/bin/updater
ENTRYPOINT ["/usr/local/bin/updater"]

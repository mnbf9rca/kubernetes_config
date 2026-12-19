FROM alpine:3.24.4@sha256:f59abe656b692d901e184be3445e084786602108599d2a51d229c0f5a48c71bf AS base
RUN apk add --no-cache ca-certificates curl jq

FROM base AS download
WORKDIR /tmp
COPY verify.sh .
ARG ENTE_VERSION=0.4.9
RUN set -eu; \
    tag="ente-cli-v${ENTE_VERSION}"; file="$tag-linux-amd64.tar.gz"; \
    url="https://github.com/ente-io/ente/releases/download/$tag"; \
    curl -fsSL --retry 3 "$url/SHA256SUMS" -o sums; \
    curl -fsSL --retry 3 "$url/$file" -o "$file"; \
    sh verify.sh "$file" sums; \
    tar -xzf "$file" ente
ARG KOPIA_VERSION=0.23.1
RUN set -eu; \
    file="kopia-${KOPIA_VERSION}-linux-x64.tar.gz"; \
    url="https://github.com/kopia/kopia/releases/download/v${KOPIA_VERSION}"; \
    curl -fsSL --retry 3 "$url/checksums.txt" -o sums; \
    curl -fsSL --retry 3 "$url/$file" -o "$file"; \
    sh verify.sh "$file" sums; \
    tar -xzf "$file"; cp kopia-*/kopia /tmp/kopia

FROM base
RUN addgroup -g 1999 exportuser && adduser -D -u 1999 -G exportuser exportuser
COPY --from=download /tmp/ente /tmp/kopia /usr/local/bin/
COPY --chmod=755 run.sh /usr/local/bin/ente-run
USER 1999:1999
ENV HOME=/home/exportuser
ENTRYPOINT ["ente-run"]

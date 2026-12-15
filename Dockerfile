# syntax=docker/dockerfile:1@sha256:572cebbc2b15e6f84c077742952674889cb63cd5e9b80abdffcbe587b6f19183
# Normalize checked-in sources even when a private checkout was unpacked with umask 077.
# The application runs without root and cannot modify these root-owned files.
FROM python:3.12-slim-trixie@sha256:5b5fe805d367f8f5a359ded6ab2652b7f9a206453ee6ee789c0045ba6ec15016 AS python
FROM oven/bun:1.2.16@sha256:ffd754d1d771513d7b21fb013b60bfc1e22e862d310e9727726d25d1827b6a06 AS bun
FROM node:22-bookworm-slim@sha256:bb1bfa8eeb0ecbb463fc52f1b689d147b73f53cc57ab6cf0d22eb27504e27070 AS node

FROM python AS embedding-model
COPY --chmod=u=rwX,go=rX deploy/download_model.py /build/
RUN python /build/download_model.py /model

FROM python AS code-interpreters
COPY --chmod=u=rwX,go=rX deploy/download_wasi.py /build/
RUN python /build/download_wasi.py /wasi

FROM python AS python-deps
WORKDIR /opt/modulex/py
RUN pip install --no-cache-dir uv==0.7.11
COPY --chmod=u=rwX,go=rX py/pyproject.toml py/uv.lock ./
COPY --chmod=u=rwX,go=rX py/integrations ./integrations
RUN --mount=type=cache,target=/root/.cache/uv \
    UV_LINK_MODE=copy uv sync --frozen --no-dev --no-install-project

RUN TIKTOKEN_CACHE_DIR=/opt/modulex/encodings .venv/bin/python -c "import tiktoken; tiktoken.get_encoding('cl100k_base')"

FROM node AS realtime-build
WORKDIR /build
COPY --chmod=u=rwX,go=rX realtime/package*.json ./
RUN --mount=type=cache,target=/root/.npm npm ci --ignore-scripts --no-audit --no-fund
COPY --chmod=u=rwX,go=rX realtime/tsconfig.json ./
COPY --chmod=u=rwX,go=rX realtime/src ./src
# The dependency tarball also includes editor settings and test archives.
RUN npm run build && npm prune --omit=dev --ignore-scripts --no-audit --no-fund && \
    rm -rf node_modules/thread-stream/.claude node_modules/thread-stream/test

FROM node AS web-build
ENV NEXT_TELEMETRY_DISABLED=1
COPY --from=bun /usr/local/bin/bun /usr/local/bin/bun
WORKDIR /build
COPY --chmod=u=rwX,go=rX web/bun.lock web/package.json ./
RUN --mount=type=cache,target=/root/.bun/install/cache bun install --frozen-lockfile --ignore-scripts
COPY --chmod=u=rwX,go=rX web ./
RUN --mount=type=cache,target=/build/.next/cache \
    --network=none node node_modules/next/dist/bin/next build && node dependency-notices.mjs

# Build just PostgreSQL, the client utilities and our two extensions.
# Avoid server packages that bring optional XML, Kerberos, LDAP or Perl runtimes.
FROM python AS postgres-build
RUN apt-get update && DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends \
    build-essential bzip2 zlib1g-dev libssl-dev && rm -rf /var/lib/apt/lists/*
WORKDIR /build
ADD --checksum=sha256:30e65cbbb771a39b553ed2df7e65622e65647aed55dbc19bd0fe853ff0a08442 \
    https://ftp.postgresql.org/pub/source/v15.20/postgresql-15.20.tar.bz2 postgres.tar.bz2
RUN tar -xjf postgres.tar.bz2 && cd postgresql-15.20 && \
    ./configure --prefix=/opt/pgsql --without-readline --disable-nls --with-ssl=openssl \
      CFLAGS="-O2 -fstack-protector-strong -D_FORTIFY_SOURCE=2" LDFLAGS="-Wl,-z,relro,-z,now" && \
    make -s -j4 && make -s install && make -s -C contrib/pg_trgm install && \
    install -D -m 0644 COPYRIGHT /opt/pgsql/share/licenses/POSTGRESQL
ADD --checksum=sha256:4c51677b5620bce4544f06b34e354805ce05662be58927ae6119ce54c4d15952 \
    https://codeload.github.com/pgvector/pgvector/tar.gz/refs/tags/v1.0.0 pgvector.tar.gz
RUN tar -xzf pgvector.tar.gz && cd pgvector-1.0.0 && \
    make -s -j4 PG_CONFIG=/opt/pgsql/bin/pg_config OPTFLAGS="" && \
    make -s install PG_CONFIG=/opt/pgsql/bin/pg_config && \
    install -m 0644 LICENSE /opt/pgsql/share/licenses/PGVECTOR && \
    rm -rf /opt/pgsql/include /opt/pgsql/share/doc /opt/pgsql/lib/*.a

# The data services bind only to loopback. Compile Valkey without an external service manager.
FROM postgres-build AS utilities
ADD --checksum=sha256:a7209703940c745f2b687c41d6f0b902e07037da2ba32093e9c5f29fa1fb9ccc \
    https://codeload.github.com/valkey-io/valkey/tar.gz/refs/tags/8.1.13 valkey.tar.gz
RUN tar -xzf valkey.tar.gz && cd valkey-8.1.13 && \
    make -s -j4 USE_SYSTEMD=no MALLOC=libc OPTIMIZATION="-O2 -fstack-protector-strong" valkey-server && \
    install -D -s src/valkey-server /export/bin/valkey-server && \
    install -D -m 0644 COPYING /export/share/licenses/VALKEY
# Keep the standard Python SQLite module available without a second database service.
ADD --checksum=sha256:1d9c4569215c99f8e8e1c4a8aa405a89105de45bb1ce010a6bfba9dfa74049e8 \
    https://www.sqlite.org/2026/sqlite-autoconf-3550000.tar.gz sqlite.tar.gz
RUN tar -xzf sqlite.tar.gz && cd sqlite-autoconf-3550000 && mkdir -p /export/lib && \
    cc -fPIC -shared -Wl,-soname,libsqlite3.so.0,-z,relro,-z,now -O2 -fstack-protector-strong \
      -D_FORTIFY_SOURCE=2 -DSQLITE_ENABLE_FTS5 -DSQLITE_ENABLE_RTREE -DSQLITE_ENABLE_COLUMN_METADATA \
      -DSQLITE_ENABLE_MATH_FUNCTIONS -DSQLITE_THREADSAFE=1 sqlite3.c -o /export/lib/libsqlite3.so.0 -lm -ldl -lpthread

# Use the stable proxy release. TLS terminates at the operator's external ingress.
FROM postgres-build AS proxy-build
RUN apt-get update && apt-get install -y --no-install-recommends libpcre2-dev
ADD --checksum=sha256:ac9d2bdee6da1f98e12eedf25775048dab2ca2253a4979f54f0402eaaf414039 \
    https://nginx.org/download/nginx-1.30.9.tar.gz nginx.tar.gz
RUN tar -xzf nginx.tar.gz && cd nginx-1.30.9 && \
    ./configure --prefix=/usr/local --without-http_ssi_module --without-http_auth_basic_module \
      --without-http_autoindex_module --without-http_memcached_module --without-http_browser_module \
      --with-cc-opt="-O2 -fstack-protector-strong -D_FORTIFY_SOURCE=2" --with-ld-opt="-Wl,-z,relro,-z,now" && \
    make -s -j4 && install -D -s objs/nginx /export/bin/nginx && \
    install -D -m 0644 LICENSE /export/share/licenses/NGINX

FROM python AS foundation
RUN apt-get update && DEBIAN_FRONTEND=noninteractive apt-get upgrade -y --no-install-recommends && \
    DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends \
      tini libstdc++6 libpcre2-8-0 ca-certificates && \
    rm -rf /var/lib/apt/lists/* && python -m pip uninstall -y pip && \
    useradd -u 100 --system --no-create-home --shell /usr/sbin/nologin postgres && \
    for name in modulex queue web socket; do useradd --system --no-create-home --shell /usr/sbin/nologin "$name"; done
COPY --from=postgres-build /opt/pgsql /opt/pgsql
COPY --from=utilities /export/ /usr/local/
COPY --from=proxy-build /export/ /usr/local/
COPY --from=node /usr/local/bin/node /usr/local/bin/node
ADD --chmod=0644 --checksum=sha256:c738ae413cf561f174e34f6961f8ca458aae2369a73640dda6234c629b98bcc4 \
    https://raw.githubusercontent.com/nodejs/node/v22.24.0/LICENSE /usr/local/share/licenses/NODE
ENV PATH="/opt/pgsql/bin:${PATH}" PYTHONDONTWRITEBYTECODE=1 NEXT_TELEMETRY_DISABLED=1
RUN echo /opt/pgsql/lib > /etc/ld.so.conf.d/modulex-postgresql.conf && ldconfig && \
    node --version && nginx -v && postgres --version && valkey-server --version

COPY --chmod=u=rwX,go=rX deploy/runtime_files.py /build/
RUN python /build/runtime_files.py

# Normalize directory traversal and read-only source modes before adding any
# application layer. Nested directories must be traversable by all services.
FROM python AS application-source
WORKDIR /app
COPY py/app ./py/app
COPY py/data ./py/data
COPY py/migrations ./py/migrations
COPY deploy ./deploy
RUN find . -type d -exec chmod 0755 {} + && find . -type f -exec chmod 0644 {} +

FROM scratch AS runtime
COPY --from=foundation /export/ /
ENV PATH="/opt/pgsql/bin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin" \
    PYTHONDONTWRITEBYTECODE=1 NEXT_TELEMETRY_DISABLED=1 ORT_DISABLE_TELEMETRY=1 LANG=C.UTF-8
WORKDIR /opt/modulex
RUN --network=none python -B -c "import ssl, sqlite3, ctypes, uuid; ctypes.CDLL('libpq.so.5'); \
    assert sqlite3.sqlite_version == '3.55.0'; assert ssl.create_default_context().get_ca_certs()" && \
    node --version && postgres --version && nginx -v && valkey-server --version
COPY --from=python-deps /opt/modulex/py/.venv ./py/.venv
RUN --network=none py/.venv/bin/python -B -c "import asyncpg, psycopg, wasmtime, onnxruntime" && \
    test ! -e /root/.cache/Microsoft && test ! -e /tmp/.ses
COPY --from=python-deps /opt/modulex/encodings ./encodings
COPY --from=embedding-model /model ./model
COPY --from=code-interpreters /wasi ./wasi
COPY --from=realtime-build /build/node_modules ./realtime/node_modules
COPY --from=realtime-build /build/dist ./realtime/dist
COPY --from=realtime-build /build/package.json ./realtime/
COPY --from=web-build /build/.next/standalone ./web/
COPY --from=web-build /build/.next/static ./web/.next/static
COPY --from=web-build /build/public ./web/public
COPY --chmod=u=rwX,go=rX LICENSE THIRD_PARTY.md ./
COPY --chmod=u=rwX,go=rX web/LICENSE web/NOTICE ./web/
COPY --from=python-deps /opt/modulex/py/integrations ./py/integrations
COPY --from=application-source --chown=0:0 /app/ ./
VOLUME ["/data"]
EXPOSE 8080
HEALTHCHECK --interval=20s --timeout=5s --start-period=120s --retries=3 \
  CMD ["python", "/opt/modulex/deploy/runtime.py", "health"]
ENTRYPOINT ["/usr/bin/tini", "--", "python", "/opt/modulex/deploy/runtime.py"]

ARG MODULEX_VERSION=development
ARG MODULEX_REVISION=local
LABEL org.opencontainers.image.title="ModuleX" \
      org.opencontainers.image.source="https://github.com/ModuleXAI/modulex" \
      org.opencontainers.image.version=$MODULEX_VERSION \
      org.opencontainers.image.revision=$MODULEX_REVISION

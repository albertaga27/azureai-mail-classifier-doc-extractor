ARG PORTAL_PACKAGE_MODE=runtime
FROM scratch AS portal-npm-cache
COPY package-lock.json /cache-marker.json

FROM node:24-trixie-slim@sha256:0820eaa85e07d0490446dd01d14707e17e6108a36988cf374899cd057eb3812d AS dependencies
WORKDIR /app
COPY package.json package-lock.json ./
ARG NPM_OFFLINE=false
RUN --mount=type=bind,from=portal-npm-cache,target=/npm-cache,ro \
        case "$NPM_OFFLINE" in \
            true) cp -R /npm-cache /tmp/npm-cache \
                && npm ci --offline --cache /tmp/npm-cache --no-audit --no-fund \
                && rm -rf /tmp/npm-cache ;; \
            false) npm ci --no-audit --no-fund ;; \
            *) exit 2 ;; \
        esac

FROM dependencies AS build
COPY index.html tsconfig.json ./
COPY src ./src
COPY public ./public
RUN npm run build && npm prune --omit=dev --no-audit --no-fund

FROM gcr.io/distroless/nodejs24-debian13:nonroot@sha256:088a01637f22908632ba09018be2e0b516f2fa6f7869c191d29491139db43c78 AS server-runtime
ENV NODE_ENV=production HOST=0.0.0.0 PORT=8080
WORKDIR /app
COPY --from=build --chown=65532:65532 /app/node_modules ./node_modules
COPY --chown=65532:65532 package.json ./
COPY --chown=65532:65532 server/app.mjs server/config.mjs server/index.mjs server/policy.mjs ./server/
USER 65532:65532
EXPOSE 8080
HEALTHCHECK --interval=30s --timeout=5s --start-period=10s --retries=3 \
    CMD ["/nodejs/bin/node", "--input-type=module", "-e", "const result = await fetch('http://127.0.0.1:' + (process.env.PORT || 8080) + '/healthz'); process.exit(result.ok ? 0 : 1)"]
CMD ["server/index.mjs"]

FROM server-runtime AS api
ENV PORTAL_SERVE_STATIC=false

FROM server-runtime AS runtime
COPY --from=build --chown=65532:65532 /app/dist ./dist

FROM ${PORTAL_PACKAGE_MODE} AS final
# Builds Valargroup s-nomp at 749658d21f30a96358f202eba4e01dd752a11f02.
# The source comes from the s-nomp-src build context, which compose sets to
# https://github.com/valargroup/s-nomp.git#749658d21f30a96358f202eba4e01dd752a11f02
#
# Upstream builds this with Dockerfile.arch, which compiles Python 3.10 via
# pyenv. That build failed here on current Arch Linux images:
#   "patch: command not found"
#   "ERROR: The Python ssl extension was not compiled. Missing the OpenSSL lib?"
# Ubuntu 22.04 ships Python 3.10, which satisfies the old node-gyp used by the
# native Equihash module, and Node 10.24.1 is installed from the official
# release tarball. The npm install and the Zebra RPC patches below are the
# same as upstream Dockerfile.arch.

FROM s-nomp-src AS src

FROM ubuntu:22.04

ENV DEBIAN_FRONTEND=noninteractive

RUN apt-get -qq update && \
    apt-get -qq install -y --no-install-recommends \
        ca-certificates \
        curl \
        xz-utils \
        git \
        make \
        gcc \
        g++ \
        python3 \
        libboost-dev \
        libsodium-dev \
        libgmp-dev \
        redis-server && \
    rm -rf /var/lib/apt/lists/*

# Node publishes official builds for both amd64 (x64) and arm64.
ARG TARGETARCH
RUN case "${TARGETARCH:-amd64}" in \
        amd64) node_arch=x64 ;; \
        arm64) node_arch=arm64 ;; \
        *) echo "unsupported TARGETARCH: ${TARGETARCH}" >&2; exit 1 ;; \
    esac && \
    curl -fsSL "https://nodejs.org/dist/v10.24.1/node-v10.24.1-linux-${node_arch}.tar.xz" \
    | tar -xJ -C /usr/local --strip-components=1 && \
    node --version && python3 --version

# Same dummy library as upstream Dockerfile.arch: libboost_system is
# header-only in modern Boost, but the old binding.gyp still links it.
RUN echo 'void boost_system_dummy() {}' > /tmp/boost_system.c && \
    gcc -shared -fPIC -o /usr/lib/libboost_system.so /tmp/boost_system.c && \
    rm /tmp/boost_system.c

WORKDIR /app

COPY --from=src package*.json ./

ENV CXXFLAGS="-std=gnu++17"

RUN npm update && npm install

RUN sed -i "s/'Content-Length': jsonData.length/'Content-Length': jsonData.length,\n                'Content-Type': 'application\/json'/" \
    /app/node_modules/stratum-pool/lib/daemon.js && \
    sed -i 's/requestJson.push({/requestJson.push({ jsonrpc: "2.0",/' \
    /app/node_modules/stratum-pool/lib/daemon.js && \
    sed -i 's/var requestJson = JSON.stringify({/var requestJson = JSON.stringify({ jsonrpc: "2.0",/' \
    /app/node_modules/stratum-pool/lib/daemon.js

COPY --from=src . .

ENV LD_LIBRARY_PATH="/app/node_modules/stratum-pool/node_modules/equihashverify/build/Release:/app/node_modules/equihashverify/build/Release"

COPY --from=src docker-entrypoint.sh /usr/local/bin/
RUN chmod +x /usr/local/bin/docker-entrypoint.sh

LABEL org.opencontainers.image.title="Zokor s-nomp" \
      org.opencontainers.image.description="Valargroup s-nomp Zcash Equihash solo mining pool for Zokor" \
      org.opencontainers.image.source="https://github.com/karpuzmining/zokor" \
      org.opencontainers.image.licenses="GPL-2.0-only" \
      org.opencontainers.image.revision="749658d21f30a96358f202eba4e01dd752a11f02"

EXPOSE 3333 8080

ENTRYPOINT ["docker-entrypoint.sh"]
CMD ["node", "init.js"]

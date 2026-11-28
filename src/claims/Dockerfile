FROM scratch AS claims-wheels
COPY src/claims/requirements.txt /requirements.txt

FROM scratch AS claims-runtime-sources
COPY src/claims/runtime-sources.json /runtime-sources.json

FROM python:3.13-slim-trixie AS build

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PYTHONPATH=/app:/app/shared
WORKDIR /app
COPY src/claims/requirements.txt ./requirements.txt
COPY src/claims/runtime-sources.json /tmp/runtime-sources.json
ARG PIP_NO_INDEX=false
RUN --mount=type=bind,from=claims-wheels,target=/wheels \
    apt-get update && apt-get upgrade -y --no-install-recommends && rm -rf /var/lib/apt/lists/* \
	&& pip install --no-cache-dir --find-links=/wheels -r requirements.txt \
	&& python -m pip check && python -m pip uninstall --yes pip \
	&& useradd --uid 10001 --create-home claims
RUN apt-get update && apt-get install -y --no-install-recommends build-essential \
	&& rm -rf /var/lib/apt/lists/*
RUN --mount=type=bind,from=claims-runtime-sources,target=/sources python - <<'PY'
import hashlib
import io
import json
from pathlib import Path
import tarfile
import urllib.request

specification = json.loads(Path('/tmp/runtime-sources.json').read_text())['sqlite']
cached = Path('/sources/sqlite.tar.gz')
if cached.is_file():
	content = cached.read_bytes()
else:
	with urllib.request.urlopen(specification['url'], timeout=90) as response:
		content = response.read()
if hashlib.sha3_256(content).hexdigest() != specification['sha3_256']:
	raise ValueError('SQLite source checksum mismatch')
with tarfile.open(fileobj=io.BytesIO(content), mode='r:gz') as archive:
	archive.extractall('/tmp/sqlite-source', filter='data')
PY
RUN cd /tmp/sqlite-source/sqlite-autoconf-* \
	&& ./configure --prefix=/usr/local --disable-static --disable-readline \
	&& make -j"$(nproc)" && make install \
	&& rm -f /usr/local/bin/sqlite3 \
	&& LD_LIBRARY_PATH=/usr/local/lib python -c "import sqlite3; assert sqlite3.sqlite_version == '3.54.1'"
RUN find /usr/local/lib/python3.13/lib-dynload -maxdepth 1 \
		\( -name '_curses*' -o -name 'readline*' -o -name '_uuid*' -o -name '_dbm*' -o -name '_gdbm*' -o -name '_tkinter*' \) -delete \
	&& mkdir -p /runtime/lib /runtime/var/lib/dpkg/status.d \
	&& library_dir="/usr/lib/$(dpkg-architecture -qDEB_HOST_MULTIARCH)" \
	&& cp -L "$library_dir/libbz2.so.1.0" /runtime/lib/libbz2.so.1.0 \
	&& cp -L "$library_dir/libffi.so.8" /runtime/lib/libffi.so.8 \
	&& cp -L "$library_dir/liblzma.so.5" /runtime/lib/liblzma.so.5 \
	&& for package in libbz2-1.0 libffi8 liblzma5; do \
		dpkg-query -s "$package" > "/runtime/var/lib/dpkg/status.d/$package"; \
	done

FROM gcr.io/distroless/cc-debian13:nonroot@sha256:cc66d222f0a7ec996b78a99fe76a969bc80b539a5016ad866c14d1949bc6d0ab AS runtime
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PYTHONPATH=/app:/app/shared \
	PATH=/usr/local/bin:$PATH LD_LIBRARY_PATH=/usr/local/lib HOME=/home/claims
WORKDIR /app
COPY --from=build /usr/local /usr/local
COPY --from=build /runtime/lib/ /usr/local/lib/
COPY --from=build /runtime/var/lib/dpkg/status.d/ /var/lib/dpkg/status.d/
COPY --from=build /etc/passwd /etc/passwd
COPY --from=build /etc/group /etc/group
COPY --from=build --chown=10001:10001 /home/claims /home/claims
COPY src/claims/runtime-sources.json /usr/local/share/claims-runtime-sources.json
COPY src/backend/common ./shared/common
COPY src/claims/claim_assessment ./claim_assessment
USER 10001:10001
EXPOSE 8080
CMD ["uvicorn", "claim_assessment.api:create_engine_app", "--factory", "--host", "0.0.0.0", "--port", "8080", "--no-proxy-headers"]
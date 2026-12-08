# Build with a local, approved linux/amd64 image and an offline installation context.
ARG PYTHON_BASE=python@sha256:7249d5587b78209a006dc4a3b5340678f84ea729239193aa559962cd8c1fce50
FROM ${PYTHON_BASE}
ENV PIP_NO_INDEX=1 PIP_DISABLE_PIP_VERSION_CHECK=1 PYTHONNOUSERSITE=1 PYTHONDONTWRITEBYTECODE=1
WORKDIR /opt/ship
COPY wheels/ /tmp/ship-wheels/
COPY runtime.lock project.lock /tmp/
RUN python -m venv /opt/ship/env && /opt/ship/env/bin/python -m pip install --no-index --only-binary=:all: --no-cache-dir --find-links=/tmp/ship-wheels --require-hashes -r /tmp/runtime.lock -r /tmp/project.lock && /opt/ship/env/bin/python -m pip check && rm -rf /tmp/ship-wheels
WORKDIR /work
ENTRYPOINT ["/opt/ship/env/bin/ship-reconstruction"]
CMD ["preflight"]

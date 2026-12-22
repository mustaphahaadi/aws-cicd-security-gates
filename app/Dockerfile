# Two stages: dependencies are installed in a throwaway build stage, and the
# runtime stage carries no package manager. pip and setuptools are not needed
# to run the app, and the image scan flagged vulnerabilities in both.

# Base image pinned by digest: a tag can be moved, a digest cannot.
FROM python:3.13-slim@sha256:608ead88b4be5e5f73e861b3fc7cc07076c9565a907051140a252e4d7be36534 AS build

RUN python -m venv /opt/venv
COPY requirements.txt .
RUN /opt/venv/bin/pip install --no-cache-dir -r requirements.txt \
    && /opt/venv/bin/python -m pip uninstall --yes pip


FROM python:3.13-slim@sha256:608ead88b4be5e5f73e861b3fc7cc07076c9565a907051140a252e4d7be36534

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PATH=/opt/venv/bin:$PATH

RUN python -m pip uninstall --yes setuptools wheel pip

WORKDIR /app
COPY --from=build /opt/venv /opt/venv
COPY app.py .

# Non-root, and nothing below needs to write to the image filesystem:
# the task definition mounts the root filesystem read-only.
RUN useradd --system --uid 10001 --no-create-home app
USER 10001

EXPOSE 8080
HEALTHCHECK --interval=15s --timeout=3s --start-period=10s --retries=3 \
    CMD ["python", "-c", "import urllib.request as u; u.urlopen('http://127.0.0.1:8080/healthz', timeout=2)"]

CMD ["gunicorn", "--bind", "0.0.0.0:8080", "--workers", "2", \
     "--worker-tmp-dir", "/dev/shm", "--access-logfile", "-", "app:app"]

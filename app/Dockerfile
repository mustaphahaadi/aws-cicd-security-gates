# Two stages: dependencies are installed in a throwaway build stage, and the
# runtime stage carries no package manager. pip and setuptools are not needed
# to run the app, and the image scan flagged vulnerabilities in both.

# Base image pinned by digest: a tag can be moved, a digest cannot.
FROM python:3.15-slim@sha256:614f36057c9e5cc2d5e0f537d9e6986170e27bc010d05aefe969ab3e11da9f5f AS build

RUN python -m venv /opt/venv
COPY requirements.txt .
RUN /opt/venv/bin/pip install --no-cache-dir -r requirements.txt \
    && /opt/venv/bin/python -m pip uninstall --yes pip


FROM python:3.15-slim@sha256:614f36057c9e5cc2d5e0f537d9e6986170e27bc010d05aefe969ab3e11da9f5f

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

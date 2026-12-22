"""Sample app shared by portfolio projects 1-3.

Three endpoints, each with a distinct job:
  /healthz  liveness  - process is up. Never touches the database.
  /readyz   readiness - can reach the database.
  /         demo      - writes a row and reports which task and AZ answered.
"""

import json
import os
import socket
import urllib.request
from functools import lru_cache

import psycopg
from flask import Flask, jsonify

app = Flask(__name__)

VERSION = os.environ.get("APP_VERSION", "dev")


def _conninfo() -> str:
    return psycopg.conninfo.make_conninfo(
        host=os.environ.get("DB_HOST", "localhost"),
        port=os.environ.get("DB_PORT", "5432"),
        dbname=os.environ.get("DB_NAME", "app"),
        user=os.environ.get("DB_USER", "app"),
        password=os.environ.get("DB_PASSWORD", ""),
        sslmode=os.environ.get("DB_SSLMODE", "require"),
        connect_timeout=3,
    )


@lru_cache(maxsize=1)
def _availability_zone() -> str:
    """Read the AZ from the ECS task metadata endpoint (absent outside ECS)."""
    base = os.environ.get("ECS_CONTAINER_METADATA_URI_V4", "")
    if not base.startswith("http://"):
        return "local"
    try:
        # The scheme is checked above, so this cannot be steered to file:// or similar.
        with urllib.request.urlopen(f"{base}/task", timeout=2) as resp:  # noqa: S310
            return json.load(resp).get("AvailabilityZone", "unknown")
    except Exception:
        return "unknown"


@app.get("/healthz")
def healthz():
    return jsonify(status="ok")


@app.get("/readyz")
def readyz():
    try:
        with psycopg.connect(_conninfo()) as conn:
            conn.execute("SELECT 1")
        return jsonify(status="ready")
    except Exception as exc:
        return jsonify(status="not ready", error=type(exc).__name__), 503


@app.get("/")
def index():
    body = {
        "service": "portfolio-sample-app",
        "version": VERSION,
        "task": socket.gethostname(),
        "availability_zone": _availability_zone(),
    }
    try:
        with psycopg.connect(_conninfo()) as conn:
            conn.execute(
                "CREATE TABLE IF NOT EXISTS hits ("
                "id bigserial PRIMARY KEY, az text, at timestamptz DEFAULT now())"
            )
            conn.execute("INSERT INTO hits (az) VALUES (%s)", (body["availability_zone"],))
            body["hits"] = conn.execute("SELECT count(*) FROM hits").fetchone()[0]
            body["database"] = "connected"
    except Exception as exc:
        body["database"] = f"unavailable ({type(exc).__name__})"
    return jsonify(body)

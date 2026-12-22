"""Unit tests. No database is needed: psycopg.connect is replaced with a fake."""

import pytest

import app as service


class FakeConnection:
    """Just enough of a psycopg connection for the handlers."""

    def __init__(self):
        self.statements = []

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def execute(self, sql, params=None):
        self.statements.append(sql)
        return self

    def fetchone(self):
        return (7,)


@pytest.fixture
def client():
    service.app.config.update(TESTING=True)
    return service.app.test_client()


@pytest.fixture
def database_up(monkeypatch):
    connection = FakeConnection()
    monkeypatch.setattr(service.psycopg, "connect", lambda *a, **kw: connection)
    return connection


@pytest.fixture
def database_down(monkeypatch):
    def refuse(*args, **kwargs):
        raise service.psycopg.OperationalError("connection refused")

    monkeypatch.setattr(service.psycopg, "connect", refuse)


def test_healthz_never_touches_the_database(client, database_down):
    response = client.get("/healthz")

    assert response.status_code == 200
    assert response.get_json() == {"status": "ok"}


def test_readyz_is_ready_when_the_database_answers(client, database_up):
    assert client.get("/readyz").status_code == 200


def test_readyz_fails_when_the_database_is_unreachable(client, database_down):
    response = client.get("/readyz")

    assert response.status_code == 503
    assert response.get_json()["error"] == "OperationalError"


def test_index_counts_hits_and_reports_the_version(client, database_up, monkeypatch):
    monkeypatch.setattr(service, "VERSION", "abc1234")

    body = client.get("/").get_json()

    assert body["version"] == "abc1234"
    assert body["database"] == "connected"
    assert body["hits"] == 7
    assert any(sql.startswith("INSERT INTO hits") for sql in database_up.statements)


def test_index_degrades_instead_of_failing_when_the_database_is_down(client, database_down):
    response = client.get("/")

    assert response.status_code == 200
    assert response.get_json()["database"].startswith("unavailable")


def test_error_responses_do_not_leak_connection_details(client, monkeypatch):
    def refuse(*args, **kwargs):
        raise service.psycopg.OperationalError("password authentication failed for user app")

    monkeypatch.setattr(service.psycopg, "connect", refuse)

    assert "password" not in client.get("/readyz").get_data(as_text=True)
    assert "password" not in client.get("/").get_data(as_text=True)

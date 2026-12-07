from unittest.mock import Mock

import mongomock
import pytest
from bson.errors import InvalidDocument
from pymongo.errors import DuplicateKeyError, ServerSelectionTimeoutError

from app import create_app


@pytest.fixture
def app():
    return create_app({"TESTING": True}, mongo_client=mongomock.MongoClient())


@pytest.fixture
def client(app):
    return app.test_client()


def test_welcome_has_time(client):
    response = client.get("/")
    assert response.status_code == 200
    assert response.text.startswith("Welcome to the Flask app! The current time is: ")
    assert "+00:00" in response.text


def test_empty_database(client):
    assert client.get("/data").json == []


@pytest.mark.parametrize(
    "document", [{}, {"sampleKey": "sampleValue"}, {"nested": {"values": [1, True, None]}}]
)
def test_round_trip(client, document):
    response = client.post("/data", json=document)
    assert response.status_code == 201
    assert response.json == {"status": "Data inserted"}
    assert client.get("/data").json == [document]


@pytest.mark.parametrize("document", [[], [1], "text", 42, True])
def test_reject_non_object(client, document):
    assert client.post("/data", json=document).status_code == 400
    assert client.get("/data").json == []


def test_reject_null(client):
    assert client.post("/data", data="null", content_type="application/json").status_code == 400


def test_reject_client_id(client):
    assert client.post("/data", json={"_id": "custom"}).status_code == 400


def test_invalid_json(client):
    assert client.post("/data", data="{broken", content_type="application/json").status_code == 400


def test_wrong_content_type(client):
    assert client.post("/data", data="hello").status_code == 415


def test_body_limit(client):
    assert client.post("/data", json={"large": "x" * (1024 * 1024)}).status_code == 413


def test_http_errors_are_json(client):
    assert client.get("/missing").status_code == 404
    assert client.delete("/data").status_code == 405
    assert client.get("/missing").is_json


def test_live_is_independent_of_mongo():
    mongo = Mock()
    mongo.__getitem__ = Mock(return_value=Mock())
    mongo.__getitem__.return_value.command.side_effect = ServerSelectionTimeoutError("private details")
    client = create_app({"TESTING": True}, mongo_client=mongo).test_client()
    assert client.get("/health/live").status_code == 200
    response = client.get("/health/ready")
    assert response.status_code == 503
    assert "private" not in response.text


def test_database_errors_do_not_leak_secrets():
    mongo = Mock()
    mongo.__getitem__ = Mock(return_value=Mock())
    collection = mongo.__getitem__.return_value.data
    collection.insert_one.side_effect = ServerSelectionTimeoutError("password=secret")
    collection.find.side_effect = ServerSelectionTimeoutError("password=secret")
    client = create_app({"TESTING": True}, mongo_client=mongo).test_client()
    for response in (client.post("/data", json={"a": 1}), client.get("/data")):
        assert response.status_code == 503
        assert "secret" not in response.text
    collection.insert_one.side_effect = DuplicateKeyError("duplicate")
    assert client.post("/data", json={"a": 1}).status_code == 409
    collection.insert_one.side_effect = InvalidDocument("invalid key")
    assert client.post("/data", json={"a": 1}).status_code == 400


def test_partial_credentials_fail_fast(monkeypatch):
    monkeypatch.delenv("MONGODB_URI", raising=False)
    monkeypatch.setenv("MONGODB_USERNAME", "user")
    monkeypatch.delenv("MONGODB_PASSWORD", raising=False)
    with pytest.raises(ValueError, match="both"):
        create_app()


def test_credentials_are_driver_options(monkeypatch):
    monkeypatch.delenv("MONGODB_URI", raising=False)
    monkeypatch.setenv("MONGODB_USERNAME", "user@name")
    monkeypatch.setenv("MONGODB_PASSWORD", "p@ss:/?#%")
    constructor = Mock(return_value=mongomock.MongoClient())
    monkeypatch.setattr("app.MongoClient", constructor)
    create_app()
    assert constructor.call_args.kwargs["username"] == "user@name"
    assert constructor.call_args.kwargs["password"] == "p@ss:/?#%"
    assert constructor.call_args.kwargs["authSource"] == "flask_db"


def test_uri_override(monkeypatch):
    monkeypatch.setenv("MONGODB_URI", "mongodb://localhost:27017/flask_db")
    constructor = Mock(return_value=mongomock.MongoClient())
    monkeypatch.setattr("app.MongoClient", constructor)
    create_app()
    assert constructor.call_args.args == ("mongodb://localhost:27017/flask_db",)

"""Opt-in real MongoDB tests. Never substitute mongomock for these checks."""

import os
import uuid

import pytest
from pymongo import MongoClient
from pymongo.errors import OperationFailure

from app import create_app

pytestmark = pytest.mark.integration


@pytest.fixture
def mongo():
    uri = os.getenv("TEST_MONGODB_URI")
    if not uri:
        pytest.skip("Set TEST_MONGODB_URI to an authenticated test server")
    client = MongoClient(uri, serverSelectionTimeoutMS=3000)
    client.admin.command("ping")
    yield client
    client.close()


def test_real_round_trip_across_app_instances(mongo):
    document = {"integration_test": str(uuid.uuid4()), "sampleKey": "sampleValue"}
    client = create_app({"TESTING": True}, mongo_client=mongo).test_client()
    try:
        assert client.post("/data", json=document).status_code == 201
        second = create_app({"TESTING": True}, mongo_client=mongo).test_client()
        assert document in second.get("/data").json
        assert second.get("/health/ready").status_code == 200
    finally:
        mongo.flask_db.data.delete_many({"integration_test": document["integration_test"]})


def test_real_authentication_and_least_privilege(mongo):
    assert mongo.flask_db.command("connectionStatus")["authInfo"]["authenticatedUsers"]
    with pytest.raises(OperationFailure):
        mongo.admin.command("usersInfo")


def test_unauthenticated_access_is_rejected(mongo):
    host, port = next(iter(mongo.nodes))
    with MongoClient(host, port, serverSelectionTimeoutMS=3000) as anonymous:
        with pytest.raises(OperationFailure):
            anonymous.flask_db.data.find_one()


def test_wrong_password_is_rejected(mongo):
    host, port = next(iter(mongo.nodes))
    with MongoClient(
        host,
        port,
        username="flask_app",
        password="intentionally-wrong",
        authSource="flask_db",
        serverSelectionTimeoutMS=3000,
    ) as wrong:
        with pytest.raises(OperationFailure):
            wrong.flask_db.data.find_one()


def test_real_invalid_document_returns_400(mongo):
    client = create_app({"TESTING": True}, mongo_client=mongo).test_client()
    assert client.post("/data", json={"invalid\x00key": "value"}).status_code == 400

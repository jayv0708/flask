"""Assignment API. Run with Flask locally or Gunicorn in the container."""

import os
from datetime import datetime, timezone

from bson.errors import InvalidDocument
from flask import Flask, jsonify, request
from pymongo import MongoClient
from pymongo.errors import DuplicateKeyError, PyMongoError
from werkzeug.exceptions import HTTPException


def create_app(config=None, mongo_client=None):
    app = Flask(__name__)
    app.config.from_mapping(
        MAX_CONTENT_LENGTH=1024 * 1024,
        MONGODB_DATABASE=os.getenv("MONGODB_DATABASE", "flask_db"),
    )
    if config:
        app.config.update(config)

    if mongo_client is None:
        options = dict(
            serverSelectionTimeoutMS=2000,
            connectTimeoutMS=2000,
            socketTimeoutMS=5000,
            maxPoolSize=20,
            tz_aware=True,
            connect=False,
        )
        uri = os.getenv("MONGODB_URI")
        if uri:
            mongo_client = MongoClient(uri, **options)
        else:
            username = os.getenv("MONGODB_USERNAME")
            password = os.getenv("MONGODB_PASSWORD")
            if bool(username) != bool(password):
                raise ValueError("Set both MONGODB_USERNAME and MONGODB_PASSWORD")
            if username:
                options.update(
                    username=username,
                    password=password,
                    authSource=os.getenv("MONGODB_AUTH_SOURCE", "flask_db"),
                )
            mongo_client = MongoClient(
                host=os.getenv("MONGODB_HOST", "localhost"),
                port=int(os.getenv("MONGODB_PORT", "27017")),
                **options,
            )

    app.extensions["mongo_client"] = mongo_client
    database = mongo_client[app.config["MONGODB_DATABASE"]]
    collection = database.data

    @app.get("/")
    def index():
        return "Welcome to the Flask app! The current time is: " + str(datetime.now(timezone.utc))

    @app.route("/data", methods=["GET", "POST"])
    def data():
        if request.method == "POST":
            document = request.get_json()
            if not isinstance(document, dict):
                return jsonify(error="JSON body must be an object"), 400
            if "_id" in document:
                return jsonify(error="The _id field is managed by MongoDB"), 400
            collection.insert_one(document)
            return jsonify(status="Data inserted"), 201
        return jsonify(list(collection.find({}, {"_id": 0}))), 200

    @app.get("/health/live")
    def live():
        return jsonify(status="ok")

    @app.get("/health/ready")
    def ready():
        database.command("ping")
        return jsonify(status="ready")

    @app.errorhandler(DuplicateKeyError)
    def conflict(_error):
        return jsonify(error="Duplicate document"), 409

    @app.errorhandler(InvalidDocument)
    def invalid_document(_error):
        return jsonify(error="JSON object contains an invalid MongoDB field"), 400

    @app.errorhandler(PyMongoError)
    def database_error(error):
        # Do not log exception text: driver errors can contain host/credential details.
        app.logger.warning("Database operation failed (%s)", type(error).__name__)
        return jsonify(error="Database temporarily unavailable"), 503

    @app.errorhandler(HTTPException)
    def http_error(error):
        return jsonify(error=error.description), error.code

    return app


if __name__ == "__main__":
    create_app().run(host="0.0.0.0", port=5000)

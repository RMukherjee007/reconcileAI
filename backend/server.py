"""Synthetic loopback demo. Use a single worker with the local checkpoint journal."""

import os
from pathlib import Path

import psycopg

from .api import create_app
from .review_index import ReviewIndex
from .reviews import Store

directory = Path(os.environ.get("REVIEW_DIR", ".review-data"))
directory.mkdir(parents=True, exist_ok=True)
dsn = os.environ.get("REVIEW_DSN")
replica = None
if uri := os.environ.get("REVIEW_NEO4J_URI"):
    from neo4j import GraphDatabase
    from qdrant_client import QdrantClient

    from .projections import MiniLM

    driver = GraphDatabase.driver(
        uri, auth=(os.environ["REVIEW_NEO4J_USER"], os.environ["REVIEW_NEO4J_PASSWORD"])
    )
    replica = ReviewIndex(driver, MiniLM(), QdrantClient(":memory:"))
app = create_app(
    Store(
        directory / "cases.db",
        replica=replica,
        connection=psycopg.connect(dsn, autocommit=True) if dsn else None,
    ),
    demo=True,
    tokens={
        value: role
        for role in ("admin", "research", "ingest")
        if (value := os.environ.get("REVIEW_" + role.upper() + "_TOKEN"))
    },
)

"""Create an isolated, password-authenticated PostgreSQL cluster for local checks."""

import os
import secrets
import subprocess
import tempfile
from contextlib import contextmanager
from pathlib import Path

import psycopg
from psycopg import sql

ROOT = Path(__file__).resolve().parents[1]
ROLES = ("ingest", "runtime", "reviewer", "evaluator")


def migrate(conn):
    with conn.transaction():
        conn.execute("CREATE TABLE IF NOT EXISTS public.rai_migration (name text PRIMARY KEY)")
        conn.execute("LOCK public.rai_migration IN EXCLUSIVE MODE")
        for path in sorted((ROOT / "migrations").glob("*.sql")):
            if not conn.execute(
                "SELECT 1 FROM public.rai_migration WHERE name=%s", (path.name,)
            ).fetchone():
                conn.execute(path.read_text())
                conn.execute("INSERT INTO public.rai_migration VALUES (%s)", (path.name,))


@contextmanager
def isolated_database():
    bindir = Path(subprocess.check_output(["pg_config", "--bindir"], text=True).strip())
    passwords = {name: secrets.token_hex(24) for name in ("owner", *ROLES)}
    # Do not inherit the caller's PGHOST, connection service or data directory.
    env = {"PATH": os.environ["PATH"], "LC_ALL": "C"}
    with tempfile.TemporaryDirectory(dir="/tmp", prefix="rai-") as folder:
        root = Path(folder)
        pw = root / "pw"
        pw.write_text(passwords["owner"] + "\n")
        db = root / "db"
        control = [bindir / "pg_ctl", "-D", db, "-w"]
        subprocess.run(
            [
                bindir / "initdb",
                "-D",
                db,
                "-U",
                "rai_test_owner",
                "--auth=scram-sha-256",
                "--pwfile",
                pw,
                "--encoding=UTF8",
                "--no-locale",
                "--no-sync",
            ],
            check=True,
            env=env,
            stdout=subprocess.DEVNULL,
        )
        pw.unlink()

        def connect(role):
            return psycopg.connect(
                host=folder,
                dbname="postgres",
                user="rai_test_" + role,
                password=passwords[role],
                port=5432,
                autocommit=True,
                options="-c timezone=UTC",
            )

        try:
            subprocess.run(
                [
                    *control,
                    "-l",
                    root / "server.log",
                    "-o",
                    f"-k {folder} -c listen_addresses='' -F",
                    "start",
                ],
                env=env,
                check=True,
                stdout=subprocess.DEVNULL,
            )
        except subprocess.CalledProcessError:
            print((root / "server.log").read_text())
            raise
        try:
            with connect("owner") as conn:
                migrate(conn)
                for role in ROLES:
                    conn.execute(
                        sql.SQL("CREATE ROLE {} LOGIN PASSWORD {} IN ROLE {}").format(
                            sql.Identifier("rai_test_" + role),
                            sql.Literal(passwords[role]),
                            sql.Identifier("rai_" + role),
                        )
                    )
            yield connect
        finally:
            subprocess.run(
                [*control, "-m", "fast", "stop"], env=env, check=True, stdout=subprocess.DEVNULL
            )

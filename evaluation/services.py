"""Download pinned local test inputs on explicit setup. Integration uses a disposable graph."""

import hashlib
import json
import os
import secrets
import shutil
import socket
import subprocess
import tarfile
import tempfile
import time
from contextlib import contextmanager
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
ASSETS = ROOT / ".local-services"
NEO = "neo4j-community-5.26.5"
MODEL = "1110a243fdf4706b3f48f1d95db1a4f5529b4d41"


def setup():
    checks = json.loads((ROOT / "evaluation/assets.json").read_text())
    for name, expected in checks.items():
        target = ASSETS / name
        if not target.exists():
            target.parent.mkdir(parents=True, exist_ok=True)
            url = {
                "neo.tar.gz": f"https://dist.neo4j.org/{NEO}-unix.tar.gz",
                "eng.traineddata": "https://raw.githubusercontent.com/tesseract-ocr/tessdata_fast/main/eng.traineddata",
            }.get(
                name,
                f"https://huggingface.co/sentence-transformers/all-MiniLM-L6-v2/resolve/{MODEL}/{name.removeprefix('minilm/')}",
            )
            if name.startswith("smollm/"):
                url = (
                    "https://huggingface.co/HuggingFaceTB/SmolLM2-135M-Instruct/resolve/12fd25f77366fa6b3b4b768ec3050bf629380bac/"
                    + target.name
                )
            with tempfile.NamedTemporaryFile(dir=target.parent) as temp:
                subprocess.run(
                    [
                        "curl",
                        "--fail",
                        "--silent",
                        "--show-error",
                        "--location",
                        "--retry",
                        "2",
                        "--max-time",
                        "300",
                        url,
                        "-o",
                        temp.name,
                    ],
                    check=True,
                )
                if hashlib.file_digest(temp, "sha256").hexdigest() != expected:
                    raise ValueError("Checksum mismatch: " + name)
                shutil.copyfile(temp.name, target)
        with target.open("rb") as file:
            if hashlib.file_digest(file, "sha256").hexdigest() != expected:
                raise ValueError("Checksum mismatch: " + name)
    if not (ASSETS / NEO / "bin/neo4j").exists():
        with tarfile.open(ASSETS / "neo.tar.gz") as archive:
            archive.extractall(ASSETS, filter="data")


@contextmanager
def isolated_graph():
    import jdk4py
    import neo4j

    with tempfile.TemporaryDirectory(prefix="rai-neo-") as folder:
        root = Path(folder)
        home = ASSETS / NEO
        conf = root / "conf"
        shutil.copytree(home / "conf", conf)
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", 0))
            port = sock.getsockname()[1]
        config = conf / "neo4j.conf"
        lines = [
            line
            for line in config.read_text().splitlines()
            if not line.startswith("server.http.enabled=")
        ]
        lines.extend(
            [
                "server.http.enabled=false",
                f"server.bolt.listen_address=127.0.0.1:{port}",
                "server.memory.heap.initial_size=256m",
                "server.memory.heap.max_size=512m",
                "server.memory.pagecache.size=64m",
                "dbms.usage_report.enabled=false",
                *(f"server.directories.{d}={root / d}" for d in ("data", "run", "logs")),
            ]
        )
        config.write_text("\n".join(lines) + "\n")
        env = {
            "JAVA_HOME": str(jdk4py.JAVA_HOME),
            "PATH": os.environ["PATH"],
            "NEO4J_CONF": str(conf),
            "HOME": folder,
            "LANG": "en_US.UTF-8",
        }
        pwd = secrets.token_hex(24)
        subprocess.run(
            [home / "bin/neo4j-admin", "dbms", "set-initial-password", pwd],
            env=env,
            check=True,
            stdout=subprocess.DEVNULL,
            timeout=40,
        )
        with (root / "console.log").open("w") as log:
            proc = subprocess.Popen(
                [home / "bin/neo4j", "console"],
                stdout=log,
                stderr=log,
                env=env,
                start_new_session=True,
            )
            try:
                with neo4j.GraphDatabase.driver(
                    f"bolt://127.0.0.1:{port}",
                    auth=("neo4j", pwd),
                    connection_timeout=2,
                    max_transaction_retry_time=1,
                ) as driver:
                    for _ in range(120):
                        if proc.poll() is not None:
                            raise RuntimeError((root / "console.log").read_text()[-2000:])
                        try:
                            with socket.create_connection(("127.0.0.1", port), timeout=0.3):
                                pass
                            driver.verify_connectivity()
                            break
                        except (OSError, neo4j.exceptions.ServiceUnavailable):
                            time.sleep(0.5)
                    else:
                        raise RuntimeError((root / "console.log").read_text()[-2000:])
                    yield driver
            finally:
                import signal

                if proc.poll() is None:
                    os.killpg(proc.pid, signal.SIGTERM)
                    proc.wait(timeout=45)


if __name__ == "__main__":
    setup()
    print("Local graph, embedding and OCR assets verified.")

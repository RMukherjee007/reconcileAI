"""Real local report inference and MCP protocol verification on synthetic inputs."""

import asyncio
import platform
import resource
import sys
import time
import unittest
from concurrent.futures import ThreadPoolExecutor

from mcp.shared.memory import create_connected_server_and_client_session

from backend.agent_tools import BoundTools, mcp_server
from backend.local_report import LocalReport
from backend.workflow import Workflow
from simulator.agents import demo

MEASUREMENTS = {}


class LocalChecks(unittest.TestCase):
    def test_local_reporting(self):
        start = time.monotonic()
        provider = LocalReport()
        MEASUREMENTS.update(model=provider.model, load_seconds=time.monotonic() - start)
        baseline = Workflow(BoundTools(demo), "scripted").run()

        def execute(key):
            t = time.monotonic()
            r = Workflow(BoundTools(demo), key, provider=provider).run()
            self.assertEqual(r["execution"], "completed", r.get("reasons"))
            self.assertEqual(r["disposition"], "escalate")
            self.assertEqual(sorted(r["report"]["summary"]), sorted(baseline["report"]["summary"]))
            self.assertEqual(r["report"]["amounts"], baseline["report"]["amounts"])
            self.assertGreater(r["usage"]["model_time"], 0)
            return {
                "elapsed": time.monotonic() - t,
                "model_time": r["usage"]["model_time"],
                "tokens": r["usage"]["tokens"],
                "emphasis": r["report"]["emphasis"],
            }

        MEASUREMENTS["single"] = execute("solo")
        MEASUREMENTS["machine"] = platform.machine()
        MEASUREMENTS["system"] = platform.system()
        started = time.monotonic()
        with ThreadPoolExecutor(5) as workers:
            MEASUREMENTS["concurrent"] = list(workers.map(execute, range(5)))

        MEASUREMENTS["runs_per_second"] = 5 / (time.monotonic() - started)
        MEASUREMENTS["process_peak_bytes"] = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss * (
            1 if sys.platform == "darwin" else 1024
        )

    def test_protocol_workflow(self):
        tools = BoundTools(demo)

        async def request(name):
            async with create_connected_server_and_client_session(mcp_server(tools)) as client:
                result = await client.call_tool(name, {})
                if result.isError:
                    raise RuntimeError
                return result.structuredContent

        def transport(name, **kw):
            return asyncio.run(request(name))

        r = Workflow(tools, "mcp", transport=transport).run()
        self.assertEqual(r["execution"], "completed")
        self.assertEqual(r["usage"]["calls"], 5)

"""Local LangGraph state machine with replay-safe branch commits and a single terminal result."""

import json
import sqlite3
import time
from copy import deepcopy
from dataclasses import asdict, dataclass
from graphlib import CycleError, TopologicalSorter
from importlib.metadata import version
from queue import Empty, Queue
from threading import Event, Thread
from typing import TypedDict

from langgraph.graph import END, START, StateGraph
from langsmith import tracing_context
from pydantic import ValidationError

from .agent_tools import TOOLS, BoundTools, Denied
from .report_gate import Draft, check_result, template, verify
from .run_store import Changed, Journal, status
from .runtime import digest, source_digest

DEPENDENCIES = {
    "evidence": (),
    "transactions": (),
    "graph": ("evidence",),
    "policy": (),
    "detector": ("evidence", "transactions", "graph", "policy"),
}
STAGES = ("plan", *TOOLS, "report", "critic", "verify")


@dataclass(frozen=True)
class Limits:
    steps: int = 20
    calls: int = 12
    seconds: float = 60
    reserve: float = 2
    model_seconds: float = 60
    tokens: int = 16000
    cost: int = 0
    context: int = 24
    retries: int = 2

    def __post_init__(self):
        if not (
            1 <= self.steps <= 20
            and 1 <= self.calls <= 12
            and 0 <= self.reserve < self.seconds <= 60
            and 0 < self.model_seconds <= 60
            and 0 <= self.tokens <= 16000
            and self.cost >= 0
            and 1 <= self.context <= 100
            and 0 <= self.retries <= 2
        ):
            raise ValueError("invalid limits")


class Provider:
    """Local scripted baseline. Providers never receive database or tool capabilities."""

    model = "scripted-v1"
    cost = 0

    def plan(self, available):
        return available[0]

    def estimate(self, proposal):
        return len(json.dumps(proposal).encode()) + 1

    def report(self, proposal, stop):
        return proposal

    def critic(self, draft, expected):
        if sorted(draft["summary"]) != sorted(expected["summary"]):
            return "revise"
        checked = {**expected, "emphasis": draft["emphasis"], "summary": draft["summary"]}
        return "approve" if digest(checked) == digest(draft) else "revise"

    def settlement(self, amounts):
        return amounts


class Cursor(TypedDict):
    stage: str


class Workflow:
    def __init__(
        self,
        tools: BoundTools,
        key: str,
        *,
        journal=None,
        provider=None,
        limits=Limits(),
        optional_graph=False,
        dependencies=None,
        transport=None,
    ):
        self.tools = tools
        self.key = digest([tools.initial.actor, key])
        self.db = journal or Journal()
        self.provider = provider or Provider()
        self.limits = limits
        self.optional = optional_graph
        self.deps = DEPENDENCIES if dependencies is None else dependencies
        self.transport = transport or tools.read
        self.stop = Event()
        p = tools.initial.packet
        self.manifest = {
            "snapshot": tools.scope,
            "access": digest([tools.initial.actor, tools.initial.revision]),
            "case": digest(p.grant.case_id),
            "cutoff": p.cutoff.isoformat(),
            "mark": p.mark,
            "ledger_mark": p.ledger["watermark"] if p.ledger else None,
            "documents": p.version,
            "graph": tools.initial.graph.version,
            "workflow": "phase5-v1",
            "langgraph": version("langgraph"),
            "source": source_digest(),
            "schema": "003",
            "tenant": "synthetic",
            "extractor": "documents-v3",
            "reconciliation": "ledger-v2",
            "generator": self.provider.model,
            "critic": "source-comparison-v1",
            "prompt": "restricted-draft-v1",
            "policy": "synthetic-v4",
            "detector": "comparison-v1",
            "limits": asdict(limits),
            "optional_graph": optional_graph,
            "dependencies": digest(self.deps),
            "retrieval": tools.initial.retrieval,
            "unused": ["hosted", "classifier", "graph_model"]
            + (["embedding", "reranker"] if tools.initial.retrieval == "canonical" else []),
        }
        self.scope = digest(self.manifest)

    def cancel(self):
        self.stop.set()
        return self.db.cancel(self.key, self.scope)

    def save(self, terminal=None):
        self.rev = self.db.save(self.key, self.scope, self.rev, self.state, terminal)

    def check(self, final=False):
        if self.stop.is_set() or self.db.stopped(self.key, self.scope):
            raise Changed
        remaining = self.state["deadline"] - time.time() - (0 if final else self.limits.reserve)
        if remaining <= 0:
            raise Denied("timeout")
        return remaining

    def bounded(self, fn, *, final=False, model=False):
        budget = self.check(final)
        if model:
            budget = min(budget, self.limits.model_seconds - self.state["model_time"])
        if budget <= 0:
            raise Denied("timeout")
        start = time.monotonic()
        out = Queue()

        def perform():
            try:
                out.put((True, fn()))
            except Exception as exc:
                out.put((False, exc))

        Thread(target=perform, daemon=True).start()
        try:
            while True:
                left = min(self.check(final), budget - (time.monotonic() - start))
                if left <= 0:
                    raise Denied("timeout")
                try:
                    success, result = out.get(timeout=min(left, 0.05))
                except Empty:
                    continue
                self.check(final)
                if not success:
                    raise result
                return result
        finally:
            if model:
                self.state["model_time"] += time.monotonic() - start

    def trace(self, stage, outcome, **more):
        self.state["trace"].append({"stage": stage, "outcome": outcome, **more})

    def schedule(self):
        done = self.state["done"]
        available = [k for k in TOOLS if k not in done and set(self.deps[k]) <= set(done)]
        if not available:
            return "report"
        task = self.bounded(lambda: self.provider.plan(available.copy()))
        if task == "plan":
            self.trace("plan", "repeat")
            return "plan"
        if task not in TOOLS:
            self.trace("plan", "denied", attempt=digest(str(task)))
            raise Denied("unknown_tool")
        if task in done:
            self.trace("plan", "unchanged_call", tool=task)
            raise Denied("unchanged_call")
        if task not in available:
            self.trace("plan", "precondition", tool=task)
            return "plan"
        return task

    def read(self, name):
        s = self.state
        while True:
            self.check()
            if s["calls"] >= self.limits.calls:
                raise Denied("call_limit")
            s["calls"] += 1
            self.save()
            try:
                enrich = not s["degraded"]
                data = self.bounded(lambda: self.transport(name, enrich=enrich))
                canonical = self.bounded(lambda: self.tools.read(name, enrich=enrich))
                check_result(self.tools.scope, name, data, canonical)
                break
            except (TimeoutError, ConnectionError):
                self.check()
                if name == "graph" and self.optional:
                    s["degraded"] = True
                    s["done"].append(name)
                    self.trace(name, "optional_timeout")
                    return "plan"
                if s["retries"] >= self.limits.retries:
                    raise Denied("unavailable")
                s["retries"] += 1
                self.trace(name, "retry")
                self.save()
                self.stop.wait(min(0.025 * 2 ** (s["retries"] - 1), self.check()))
        if name == "evidence" and {"ocr_failed", "parser_failed"}.intersection(data["warnings"]):
            raise Denied("processing_failed")
        if name == "transactions":
            alternative = self.bounded(lambda: self.provider.settlement(deepcopy(data["facts"])))
            if digest(alternative) != digest(data["facts"]):
                s["disputed"] = True
                self.trace(name, "ledger_precedence", alternative=digest(alternative))
        s["branches"][name] = deepcopy(data)
        s["done"].append(name)
        self.trace(name, "validated" if data["facts"] else "empty", result=digest(data))
        return "plan"

    def expected(self):
        s = self.state
        return template(
            s["branches"], self.limits.context, degraded=s["degraded"], disputed=s["disputed"]
        )

    def draft(self):
        proposal = self.expected()
        s = self.state
        estimate = self.bounded(lambda: self.provider.estimate(deepcopy(proposal)))
        if type(estimate) is not int or estimate < 1 or s["tokens"] + estimate > self.limits.tokens:
            raise Denied("token_limit")
        price = self.provider.cost
        if type(price) is not int or price < 0 or price + s["cost"] > self.limits.cost:
            raise Denied("cost_limit")
        if price:
            raise Denied("external_disabled")
        s["tokens"] += estimate
        s["cost"] += price
        self.save()
        try:
            raw = self.bounded(
                lambda: self.provider.report(deepcopy(proposal), self.stop), model=True
            )
        except (ConnectionError, TimeoutError) as exc:
            reason = "timeout" if isinstance(exc, TimeoutError) else "unavailable"
            if s["retries"] >= self.limits.retries:
                raise Denied(reason) from exc
            delay = 0.025 * 2 ** s["retries"]
            s["retries"] += 1
            self.trace("report", reason, backoff_ms=int(delay * 1000))
            self.stop.wait(min(delay, self.check()))
            return "report"
        try:
            parsed = Draft.model_validate(raw).model_dump()
        except ValidationError:
            self.trace("report", "malformed")
            if s["repairs"]:
                raise Denied("malformed_report")
            s["repairs"] += 1
            return "report"
        # Never checkpoint or log arbitrary generated fields. Keep the proposal in memory only.
        parsed["note"] = ""
        self.candidate = parsed
        # Only a known-safe permutation can be recovered after a crash.
        s.pop("draft_order", None)
        if Provider().critic(parsed, proposal) == "approve":
            s["draft_order"] = {
                "emphasis": parsed["emphasis"],
                "indices": [proposal["summary"].index(line) for line in parsed["summary"]],
            }
        self.trace("report", "draft", outcome_id=digest(parsed))
        return "critic"

    def step(self, name):
        s = self.state
        self.check(name == "verify")
        if s["steps"] >= self.limits.steps:
            raise Denied("step_limit")
        s["steps"] += 1
        start = time.monotonic()
        if name == "plan":
            next_stage = self.schedule()
        elif name in TOOLS:
            next_stage = self.read(name)
        elif name == "report":
            next_stage = self.draft()
        elif name == "critic":
            verdict = self.bounded(
                lambda: self.provider.critic(deepcopy(self.candidate), self.expected())
            )
            if verdict == "approve":
                self.trace("critic", "approved")
                next_stage = "verify"
            elif verdict == "revise" and not s["revisions"]:
                self.trace("critic", "revision")
                s["revisions"] += 1
                next_stage = "report"
            else:
                raise Denied("critic_unresolved")
        else:
            verified = self.bounded(
                lambda: verify(
                    self.tools.fresh(),
                    s["branches"],
                    self.candidate,
                    self.limits.context,
                    degraded=s["degraded"],
                    disputed=s["disputed"],
                ),
                final=True,
            )
            self.bounded(self.tools.fresh, final=True)
            s["timings"].append([name, round((time.monotonic() - start) * 1000, 3)])
            self.trace("verify", "verified")
            self.finish(
                {
                    "execution": "completed",
                    "disposition": verified["disposition"],
                    "review": "pending",
                    "reasons": verified["uncertainty"],
                    "report": verified,
                }
            )
            return {"stage": END}
        s["timings"].append([name, round((time.monotonic() - start) * 1000, 3)])
        s["next"] = (
            next_stage if next_stage not in ("critic", "verify") or "draft_order" in s else "report"
        )
        self.save()
        if self.pause_after == name:
            self.result = status("checkpoint", "partially_completed")
            return {"stage": END}
        return {"stage": next_stage}

    def finish(self, result):
        s = self.state
        result.update(
            {
                "run": self.key,
                "manifest": self.manifest,
                "trace": s["trace"],
                "usage": {
                    k: s[k]
                    for k in (
                        "steps",
                        "tokens",
                        "calls",
                        "retries",
                        "revisions",
                        "repairs",
                        "model_time",
                        "cost",
                        "timings",
                    )
                },
                "coverage": "reduced"
                if s["degraded"]
                else "complete"
                if result["report"]
                else "partial",
            }
        )
        self.save(result)
        self.result = result

    def graph(self):
        graph = StateGraph(Cursor)
        for name in STAGES:

            def invoke(state, stage=name):
                return self.step(stage)

            graph.add_node(name, invoke)
            graph.add_conditional_edges(name, lambda state: state["stage"], [*STAGES, END])
        graph.add_conditional_edges(START, lambda state: state["stage"], list(STAGES))
        return graph.compile()

    def run(self, *, pause_after=None):
        self.pause_after = pause_after
        initial = {
            "deadline": time.time() + self.limits.seconds,
            "steps": 0,
            "tokens": 0,
            "calls": 0,
            "cost": 0,
            "model_time": 0,
            "retries": 0,
            "repairs": 0,
            "revisions": 0,
            "timings": [],
            "degraded": False,
            "disputed": False,
            "trace": [],
            "done": [],
            "branches": {},
            "next": "plan",
        }
        try:
            self.rev, self.state, terminal = self.db.open(self.key, self.scope, initial)
            if terminal:
                try:
                    self.tools.fresh()
                except Exception:
                    return status("access_denied")
                return terminal
            self.bounded(self.tools.fresh)
            tuple(TopologicalSorter(self.deps).static_order())
            if set(self.deps) != set(TOOLS) or any(
                not set(DEPENDENCIES[k]) <= set(v) or not set(v) <= set(TOOLS)
                for k, v in self.deps.items()
            ):
                raise Denied("invalid_plan")
            stage = self.state["next"]
            if stage in {"critic", "verify"}:
                order = self.state["draft_order"]
                draft = self.expected()
                self.candidate = {
                    **draft,
                    "emphasis": order["emphasis"],
                    "summary": [draft["summary"][i] for i in order["indices"]],
                }
            with tracing_context(enabled=False):
                self.graph().invoke({"stage": stage}, config={"recursion_limit": 24})
            return self.result
        except sqlite3.Error:
            return status("checkpoint_unavailable")
        except PermissionError:
            self.stop.set()
            return status("access_denied")
        except Changed:
            return self.raced()
        except TimeoutError:
            reason = "timeout"
        except CycleError:
            reason = "dependency_cycle"
        except Denied as exc:
            reason = str(exc)
            if reason not in {
                "timeout",
                "step_limit",
                "unknown_tool",
                "unchanged_call",
                "invalid_plan",
                "token_limit",
                "call_limit",
                "cost_limit",
                "external_disabled",
                "unavailable",
                "malformed_report",
                "critic_unresolved",
                "invalid_span",
                "processing_failed",
                "scope_error",
                "unsupported_report",
                "incomplete_branch",
                "missing_required_branch",
                "inconsistent_ledger",
                *["unsupported_" + n for n in TOOLS],
            }:
                reason = "validation_error"
        except Exception:
            reason = "required_step_failed"
        self.stop.set()
        outcome = status(reason, "partially_completed" if self.state["done"] else "failed")
        if reason == "critic_unresolved":
            outcome["disposition"] = "escalate"
        try:
            self.finish(outcome)
            return self.result
        except sqlite3.Error:
            return status("checkpoint_unavailable")
        except Changed:
            return self.raced()

    def raced(self):
        self.stop.set()
        try:
            self.tools.fresh()
            _, _, terminal = self.db.open(self.key, self.scope, {})
            return terminal or status("concurrent_attempt")
        except Exception:
            return status("access_denied")

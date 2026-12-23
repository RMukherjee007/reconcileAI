import { useEffect, useRef, useState } from "react";
import { createRoot } from "react-dom/client";
import {
  Activity,
  ArrowDownToLine,
  ChartColumn,
  ChevronDown,
  ChevronRight,
  Clock3,
  Files,
  FlaskConical,
  GitFork,
  History,
  ChevronLeft,
  CalendarDays,
  Flag,
  LayoutDashboard,
  Menu,
  PenLine,
  RefreshCw,
  Search,
  ShieldCheck,
  UploadCloud,
  Workflow,
} from "lucide-react";
import "@fontsource-variable/inter";
import { useAppearance } from "./appearance";
import { Wordmark, Artwork } from "./design";
import "./style.css";
import {
  Benchmarks,
  Benchmark,
  Detail,
  Dialog,
  Graph,
  Item,
  Overview,
  Result,
  Sources,
  Table,
  Timeline,
  Trace,
  date,
  label,
  requests,
} from "./panels";

const tabs = [
  "Overview",
  "Timeline",
  "Evidence graph",
  "Agent trace",
  "History",
];
const icons = [LayoutDashboard, Clock3, GitFork, Workflow, History];
const choices = [
  "accept",
  "request_evidence",
  "second_review",
  "override",
  "reject",
];
const names: Record<string, string> = { maya: "Maya Shah", noah: "Noah Chen" };
const states: Record<string, string> = {
  ready_for_human_review: "Ready for review",
  escalate: "Escalation needed",
  request_evidence: "Evidence needed",
  withhold: "Report withheld",
};
type Run = Item & {
  result: Result;
  run: string;
  previous: string | null;
  equivalent: boolean;
};
type ErrorItem = {
  review: number;
  category: string;
  actor: string;
  adjudicated: boolean;
  confirmed?: string;
};
const key = () => crypto.randomUUID();
const path = (id: string) => "/api/cases/" + id;
function App() {
  const { theme, control } = useAppearance();
  const [scope, setScope] = useState("All cases");
  const [actor, setActor] = useState("maya"),
    [id, setId] = useState("RA-4101"),
    [list, setList] = useState<Item[]>([]);
  const [detail, setDetail] = useState<Detail>(),
    [run, setRun] = useState<Run>(),
    [tab, setTab] = useState("Overview"),
    [bench, setBench] = useState<Benchmark>();
  const [modal, setModal] = useState(""),
    [search, setSearch] = useState(""),
    [finding, setFinding] = useState<Result["observations"][number] | null>(
      null,
    );
  const [loading, setLoading] = useState(true),
    [error, setError] = useState(""),
    [feedback, setFeedback] = useState<ErrorItem[]>([]),
    [toast, setToast] = useState("");
  const [action, setAction] = useState(""),
    [reason, setReason] = useState(""),
    [missing, setMissing] = useState(""),
    [replacement, setReplacement] = useState("escalate"),
    [category, setCategory] = useState("other");
  const token = useRef(""),
    generation = useRef(0);
  const d = run?.result;
  const closed =
    !!detail &&
    !["pending", "reopened", "second_review"].includes(detail.state);
  const assigned =
    detail?.awaiting_reassignment ||
    (detail?.assigned && detail.assigned !== actor);
  const matches = list.filter((item) => {
    if (scope === "Assigned to me" && item.assigned !== actor) return false;
    if (scope === "Pending" && item.state !== "pending") return false;
    if (scope === "Second review" && item.state !== "second_review")
      return false;
    return (item.id + " " + item.title)
      .toLowerCase()
      .includes(search.trim().toLowerCase());
  });
  const items = missing
    .split(",")
    .map((x) => x.trim().replace(/\s+/g, "_"))
    .filter(Boolean);
  const invalidItems =
    action === "request_evidence" &&
    (!items.length ||
      items.length > 15 ||
      items.some((x) => !/^[-.:_\p{L}\p{N}]{1,100}$/u.test(x)));
  async function api<T>(url: string, data?: object): Promise<T> {
    const response = await fetch(url, {
      method: data ? "POST" : "GET",
      headers: {
        Authorization: "Bearer " + token.current,
        "Content-Type": "application/json",
      },
      body: data ? JSON.stringify(data) : undefined,
      cache: "no-store",
    });
    if (!response.ok) {
      const msg = await response.json().catch(() => null);
      throw new Error(
        response.status === 409
          ? "Case changed or action unavailable. Refresh the case before reviewing."
          : response.status === 403 || response.status === 410
            ? "Access restricted. This record is unavailable."
            : typeof msg?.detail === "string"
              ? msg.detail
              : "Service unavailable. Try again.",
      );
    }
    return response.json();
  }
  const fail = (e: unknown) => {
    setRun(undefined);
    setDetail(undefined);
    setFeedback([]);
    setList([]);
    const active = generation.current;
    void api<Item[]>("/api/cases")
      .then((rows) => {
        if (active === generation.current) setList(rows);
      })
      .catch(() => {});
    setModal("");
    setError(e instanceof Error ? e.message : "Unable to load workspace.");
  };
  async function refresh(init = false) {
    const active = ++generation.current;
    setLoading(true);
    setError("");
    setDetail(undefined);
    setRun(undefined);
    setModal("");
    try {
      const session = await api<{ token: string }>("/api/demo/" + actor);
      if (active !== generation.current) return;
      token.current = session.token;
      let status = await api<Detail>(path(id));
      if (active !== generation.current) return;
      if (!status.latest && init && status.runs.length === 0) {
        const first = await api<Run>(path(id) + "/investigations", {
          key: "initial-" + id,
          version: status.version,
        });
        if (!first.run)
          throw Error("Evidence changed. Refresh to investigate again.");
        if (active !== generation.current) return;
        status = await api<Detail>(path(id));
        if (active !== generation.current) return;
      }
      const latest = status.runs.find((r) => r.id === status.latest);
      const [cases, errors, record] = await Promise.all([
        api<Item[]>("/api/cases"),
        api<ErrorItem[]>(path(id) + "/errors"),
        latest?.status === "complete"
          ? api<Run>(path(id) + "/reports/" + latest.id)
          : undefined,
      ]);
      if (active !== generation.current) return;
      if (record && record.revision !== status.revision)
        throw Error("Case changed. Refresh to review the new revision.");
      setList(cases);
      setFeedback(errors);
      setDetail(status);
      setRun(record);
    } catch (e) {
      if (active === generation.current) fail(e);
    } finally {
      if (active === generation.current) setLoading(false);
    }
  }
  useEffect(() => {
    setTab("Overview");
    setToast("");
    void refresh(true);
  }, [actor, id]);
  useEffect(() => {
    if (!detail || loading) return;
    const current = generation.current;
    async function check() {
      try {
        const latest = await api<Item>(path(id));
        if (
          current === generation.current &&
          latest.revision !== detail!.revision
        )
          throw Error(
            "A newer revision is available. Refresh before continuing.",
          );
      } catch (e) {
        if (current === generation.current) {
          generation.current++;
          fail(e);
        }
      }
    }
    const timer = setInterval(check, 4000);
    window.addEventListener("focus", check);
    return () => {
      clearInterval(timer);
      window.removeEventListener("focus", check);
    };
  }, [detail, loading, id]);
  async function mutate(route: string, data: object, message: string) {
    if (loading) return;
    setLoading(true);
    const active = ++generation.current;
    setToast("");
    try {
      const reply = await api<{ status?: string }>(path(id) + route, data);
      if (active !== generation.current) return;
      if (reply.status === "superseded")
        throw Error("Superseded by new evidence. Refresh the case.");
      setToast(message);
      setTab("Overview");
      await refresh();
    } catch (e) {
      if (active !== generation.current) return;
      fail(e);
      setLoading(false);
    }
  }
  function openReview(a = "") {
    setReason("");
    setCategory("other");
    setAction(
      closed
        ? "reopen"
        : a ||
            (d?.disposition === "ready_for_human_review"
              ? "accept"
              : "request_evidence"),
    );
    setMissing(
      [
        ...new Set([
          ...(d?.gaps || []),
          ...(d?.reasons || []),
          ...(d?.issues || []),
        ]),
      ].join(", "),
    );
    setModal("Review case");
  }
  async function download() {
    if (!run) return;
    const active = generation.current;
    try {
      const payload = await api(path(id) + "/reports/" + run.run + "/export");
      if (active !== generation.current) return;
      const link = document.createElement("a");
      link.href = URL.createObjectURL(
        new Blob([JSON.stringify(payload, null, 2)], {
          type: "application/json",
        }),
      );
      link.download = "review-summary.json";
      link.click();
      URL.revokeObjectURL(link.href);
    } catch (e) {
      if (active === generation.current) fail(e);
    }
  }
  async function compare() {
    window.scrollTo(0, 0);
    const active = generation.current;
    setTab("Benchmarks");
    setBench(undefined);
    setModal("");
    try {
      const results = await api<Benchmark>("/api/benchmark");
      if (active === generation.current) setBench(results);
    } catch {
      if (active !== generation.current) return;
      setToast(
        "Benchmark unavailable. Run the local evaluation to publish metrics.",
      );
    }
  }
  function select(value: string) {
    window.scrollTo(0, 0);
    setModal("");
    setSearch("");
    if (value === id) {
      setTab("Overview");
      void refresh(true);
    } else {
      generation.current++;
      setRun(undefined);
      setDetail(undefined);
      setId(value);
    }
  }
  function queue() {
    setScope("All cases");
    setSearch("");
    setModal("Case queue");
  }
  function start(replay = false) {
    if (!detail) return;
    void mutate(
      "/investigations",
      {
        key: key(),
        version: detail.version,
        replay: replay ? detail.latest : null,
      },
      replay
        ? "Replay complete. See History for version compatibility."
        : "New investigation complete.",
    );
  }
  const status =
    detail && detail.state !== "pending"
      ? label(detail.state)
      : states[d?.disposition || ""] || "Pending";
  const position = list.findIndex((item) => item.id === id);
  const previous = list[position - 1];
  const next = position >= 0 ? list[position + 1] : undefined;
  useEffect(() => {
    function shortcut(event: KeyboardEvent) {
      if (
        !modal &&
        (event.ctrlKey || event.metaKey) &&
        event.key.toLowerCase() === "k"
      ) {
        event.preventDefault();
        queue();
      }
    }
    window.addEventListener("keydown", shortcut);
    return () => window.removeEventListener("keydown", shortcut);
  }, [modal]);
  const menu = (
    <>
      <button
        aria-current={tab !== "Benchmarks" ? "page" : undefined}
        onClick={queue}
      >
        <Files /> Case queue <b>{list.length}</b>
      </button>
      <button
        aria-current={tab === "Benchmarks" ? "page" : undefined}
        onClick={compare}
      >
        <ChartColumn /> Benchmarks
      </button>
    </>
  );
  const profile = (
    <button
      className="profile"
      aria-label={"Switch reviewer, " + names[actor]}
      onClick={() => setModal("Switch reviewer")}
    >
      <b>{actor === "maya" ? "MS" : "NC"}</b>
      {names[actor]}
      <ChevronDown />
    </button>
  );
  return (
    <div data-theme={theme} className="app">
      <main>
        <div className="mast">
          <button
            className="icon mobile"
            aria-label="Navigation"
            onClick={() => setModal("Workspace")}
          >
            <Menu />
          </button>
          <Wordmark />
          <div className="workspace">{menu}</div>
          <div className="mastRight">
            <button
              className="icon"
              aria-label="Find a case"
              title="Find a case (Ctrl / ⌘ K)"
              onClick={queue}
            >
              <Search />
            </button>
            {control}
            {profile}
          </div>
        </div>
        <div className="content">
          {toast && (
            <button
              className="notice"
              role="status"
              onClick={() => setToast("")}
            >
              {toast} ×
            </button>
          )}
          {error && (
            <div role="alert">
              {error} <button onClick={() => refresh()}>Refresh case</button>
            </div>
          )}
          {loading && (
            <p role="status">
              <Activity /> Loading investigation…
            </p>
          )}
          {tab === "Benchmarks" ? (
            <>
              <div className="benchTitle">
                <button className="text" onClick={() => select(id)}>
                  <ChevronLeft />
                  Back to case
                </button>
                <h1>Benchmarks</h1>
              </div>
              {bench && <Benchmarks data={bench} />}
            </>
          ) : (
            detail &&
            !loading && (
              <>
                <div className="caseBand">
                  <div className="artwork" aria-hidden="true">
                    <Artwork />
                  </div>
                  <div className="identity">
                    <div className="meta">
                      <button onClick={queue}>Cases</button>
                      <ChevronRight />
                      <span>{id}</span>
                      <div className="pager">
                        <button
                          aria-label="Previous case"
                          disabled={!previous}
                          onClick={() => select(previous.id)}
                        >
                          <ChevronLeft />
                        </button>
                        <button
                          aria-label="Next case"
                          disabled={!next}
                          onClick={() => next && select(next.id)}
                        >
                          <ChevronRight />
                        </button>
                      </div>
                    </div>
                    <h1>{detail.title}</h1>
                    <div className="caseFacts">
                      <span
                        className={
                          "badge " +
                          (d?.disposition === "ready_for_human_review"
                            ? "green"
                            : "amber")
                        }
                      >
                        <Flag />
                        {status}
                      </span>
                      {d && (
                        <span>
                          <CalendarDays />
                          As of {date(d.cutoff)}
                        </span>
                      )}
                      <span>Version {detail.version}</span>
                      {detail.awaiting_reassignment && (
                        <span>
                          Waiting for independent reviewer reassignment
                        </span>
                      )}
                      {detail.assigned && (
                        <span>Assigned to {names[detail.assigned]}</span>
                      )}
                    </div>
                    <div className="actions">
                      {run && (
                        <button
                          aria-label="Export sanitized summary"
                          title="Export sanitized summary"
                          className="outline export"
                          onClick={download}
                        >
                          <ArrowDownToLine />
                          <span>Export</span>
                        </button>
                      )}
                      {run ? (
                        <button
                          className="primary"
                          disabled={!!assigned}
                          onClick={() => openReview()}
                        >
                          <PenLine />
                          {closed ? "Reopen case" : "Review case"}
                        </button>
                      ) : (
                        <button className="primary" onClick={() => start()}>
                          <RefreshCw />
                          Investigate
                        </button>
                      )}
                    </div>
                  </div>
                </div>
                <div className="toolbar">
                  <nav aria-label="Case views">
                    {tabs.map((t, i) => {
                      const Icon = icons[i];
                      return (
                        <button
                          key={t}
                          aria-current={t === tab ? "page" : undefined}
                          disabled={!d && t !== "History"}
                          onClick={() => setTab(t)}
                        >
                          <Icon />
                          {t}
                        </button>
                      );
                    })}
                  </nav>
                </div>
                {!d && tab !== "History" && (
                  <section>
                    <h2>New investigation required</h2>
                    <p>
                      Previous results are unavailable for this evidence
                      version.
                    </p>
                  </section>
                )}
                {d && tab === "Overview" && (
                  <Overview
                    data={d}
                    go={setTab}
                    show={(f) => {
                      setFinding(f);
                      setModal("Evidence sources");
                    }}
                    request={
                      closed || assigned
                        ? undefined
                        : () => openReview("request_evidence")
                    }
                  />
                )}
                {d && tab === "Timeline" && <Timeline data={d} />}
                {d && tab === "Evidence graph" && (
                  <Graph data={d} theme={theme} />
                )}
                {d && tab === "Agent trace" && <Trace data={d} />}
                {tab === "History" && (
                  <>
                    <section>
                      <h2>Review history</h2>
                      <Table
                        head={[
                          "Version",
                          "Date",
                          "Reviewer",
                          "Action",
                          "Reason",
                          "Details",
                        ]}
                        rows={detail.history.map((h) => [
                          h.version,
                          date(h.at),
                          label(h.actor),
                          label(h.action),
                          h.reason,
                          h.replacement || h.missing?.join(", ") || "—",
                        ])}
                      />
                    </section>
                    <section>
                      <h2>Investigation versions</h2>
                      <Table
                        head={[
                          "Version",
                          "Run",
                          "Status",
                          "Compared with prior run",
                        ]}
                        rows={detail.runs.map((r, i) => [
                          r.version,
                          r.id.slice(0, 8),
                          label(r.status),
                          !i
                            ? "First run"
                            : r.equivalent
                              ? "Compatible"
                              : "Changed inputs or configuration",
                        ])}
                      />
                    </section>
                    {!!feedback.length && (
                      <section>
                        <h2>Offline error review</h2>
                        {feedback.map((e) => (
                          <p key={e.review}>
                            {label(e.category)} ·{" "}
                            {e.confirmed ? (
                              "Adjudicated as " + label(e.confirmed)
                            ) : e.actor === actor ? (
                              "Awaiting independent review"
                            ) : (
                              <button
                                className="outline"
                                onClick={() =>
                                  mutate(
                                    "/errors/" + e.review,
                                    { category: e.category },
                                    "Error category confirmed.",
                                  )
                                }
                              >
                                Confirm category
                              </button>
                            )}
                          </p>
                        ))}
                      </section>
                    )}
                  </>
                )}
                <div className="tools">
                  <span>
                    <ShieldCheck />
                    Local demo · Human review only
                  </span>
                  {detail.can_advance && (
                    <button onClick={() => setModal("Add late evidence")}>
                      <UploadCloud />
                      Late evidence
                    </button>
                  )}
                  {run &&
                    !closed &&
                    !detail.assigned &&
                    !detail.awaiting_reassignment && (
                      <>
                        <button onClick={() => start(true)}>
                          <History />
                          Replay
                        </button>
                        <button onClick={() => start()}>
                          <RefreshCw />
                          Run again
                        </button>
                      </>
                    )}
                </div>
              </>
            )
          )}
        </div>
      </main>
      {modal && (
        <Dialog name={modal} close={() => setModal("")}>
          {modal === "Workspace" && (
            <div className="mobileMenu">
              {menu}
              <span className="mobileDemo">
                <FlaskConical /> Local demo
              </span>
            </div>
          )}
          {modal === "Case queue" && (
            <>
              <input
                autoFocus
                placeholder="Search by case ID or title"
                aria-label="Search cases"
                value={search}
                onKeyDown={(event) => {
                  if (
                    event.key === "Enter" &&
                    !event.nativeEvent.isComposing &&
                    matches.length === 1
                  )
                    select(matches[0].id);
                }}
                onChange={(e) => setSearch(e.target.value)}
              />
              <select
                aria-label="Filter cases"
                value={scope}
                onChange={(e) => setScope(e.target.value)}
              >
                {[
                  "All cases",
                  "Pending",
                  "Assigned to me",
                  "Second review",
                ].map((filter) => (
                  <option key={filter}>{filter}</option>
                ))}
              </select>
              <div className="queue">
                {!!list.length && !matches.length && (
                  <p role="status">
                    No matching cases. Try a different case ID or title.
                  </p>
                )}
                {matches.map((l) => (
                  <button
                    key={l.id}
                    aria-current={l.id === id ? "true" : undefined}
                    onClick={() => select(l.id)}
                  >
                    <code>{l.id}</code>
                    <span>
                      {l.title}
                      <small>{label(l.state)}</small>
                    </span>
                    <ChevronRight />
                  </button>
                ))}
                {!list.length && (
                  <button onClick={() => refresh()}>Reload cases</button>
                )}
              </div>
            </>
          )}
          {modal === "Switch reviewer" &&
            Object.entries(names).map(([a, name]) => (
              <button
                className="wide outline"
                key={a}
                onClick={() => {
                  setModal("");
                  if (actor !== a) {
                    generation.current++;
                    setList([]);
                    setDetail(undefined);
                    setRun(undefined);
                    setActor(a);
                  }
                }}
              >
                {name} {actor === a ? " · current" : ""}
              </button>
            ))}
          {modal === "Evidence sources" && d && (
            <Sources data={d} f={finding} />
          )}
          {modal === "Add late evidence" && detail && (
            <>
              <p>
                Advance the synthetic evidence snapshot. This supersedes the
                current report and reopens the case. Only scenarios with a later
                event will add new records.
              </p>
              <button
                className="primary"
                disabled={loading}
                onClick={() =>
                  mutate(
                    "/evidence",
                    {
                      key: key(),
                      revision: detail.revision,
                      kind: "advance",
                      reason: "Late evidence received",
                    },
                    "Snapshot updated. Investigate the new version.",
                  )
                }
              >
                Advance snapshot
              </button>
            </>
          )}
          {modal === "Review case" && run && detail && (
            <form
              onSubmit={(e) => {
                e.preventDefault();
                void mutate(
                  "/reviews",
                  {
                    revision: detail.revision,
                    run: run.run,
                    action,
                    reason,
                    category,
                    replacement: action === "override" ? replacement : null,
                    missing: action === "request_evidence" ? items : [],
                  },
                  "Review saved. No funds moved.",
                );
              }}
            >
              <h3>{detail.title}</h3>
              <p>
                {detail.id} · Version {detail.version} · {names[actor]}
              </p>
              <label>
                Decision
                <select
                  value={action}
                  onChange={(e) => setAction(e.target.value)}
                >
                  {(closed ? ["reopen"] : choices).map((c) => (
                    <option
                      key={c}
                      value={c}
                      disabled={
                        (c === "accept" &&
                          d?.disposition !== "ready_for_human_review") ||
                        (c === "override" && !d?.report) ||
                        (c === "second_review" && !!detail.assigned)
                      }
                    >
                      {label(c)}
                    </option>
                  ))}
                </select>
              </label>
              {action === "request_evidence" && (
                <label>
                  Missing items, separated by commas
                  <textarea
                    required
                    rows={3}
                    value={missing}
                    aria-invalid={invalidItems}
                    placeholder={requests.delivery_confirmation}
                    onChange={(e) => setMissing(e.target.value)}
                  />
                  {invalidItems && (
                    <small>
                      Enter 1–15 comma-separated items, each up to 100
                      characters. Use letters, numbers, spaces, periods,
                      underscores, colons or hyphens.
                    </small>
                  )}
                </label>
              )}
              {action === "override" && (
                <label>
                  Replacement
                  <select
                    value={replacement}
                    onChange={(e) => setReplacement(e.target.value)}
                  >
                    <option value="escalate">Escalate</option>
                    <option value="request_evidence">Request evidence</option>
                  </select>
                </label>
              )}
              {["override", "reject"].includes(action) && (
                <label>
                  Error category
                  <select
                    value={category}
                    onChange={(e) => setCategory(e.target.value)}
                  >
                    {["identity", "amount", "policy", "evidence", "other"].map(
                      (c) => (
                        <option key={c} value={c}>
                          {label(c)}
                        </option>
                      ),
                    )}
                  </select>
                </label>
              )}
              <label>
                Rationale
                <textarea
                  required
                  minLength={3}
                  maxLength={500}
                  value={reason}
                  placeholder="Explain your decision without personal details"
                  onChange={(e) => setReason(e.target.value)}
                />
              </label>
              <button
                className="primary wide"
                disabled={
                  loading ||
                  invalidItems ||
                  reason.trim().length < 3 ||
                  !!assigned
                }
              >
                Save review
              </button>
              <p className="reviewNote">
                Saving records your decision. No funds will move.
              </p>
            </form>
          )}
        </Dialog>
      )}
    </div>
  );
}
createRoot(document.getElementById("root")!).render(<App />);

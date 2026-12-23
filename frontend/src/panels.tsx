import { useEffect, useState, useRef, ReactNode } from "react";
import {
  X,
  AlertTriangle,
  FileQuestion,
  ArrowUpRight,
  CheckCircle2,
  FileText,
  ClipboardList,
  ArrowRight,
  MapPin,
  Copy,
  ReceiptText,
} from "lucide-react";

export type Item = {
  id: string;
  title: string;
  version: number;
  revision: number;
  state: string;
  latest: string | null;
  assigned: string | null;
};
export type Detail = Item & {
  can_advance: boolean;
  awaiting_reassignment: boolean;
  history: {
    at: string;
    reason: string;
    action: string;
    version: number;
    actor: string;
    missing?: string[];
    replacement?: string;
  }[];
  runs: {
    id: string;
    status: string;
    version: number;
    equivalent: boolean;
    time: string;
  }[];
};
type Amount = { kind: string; minor: number; currency: string; leg: string };
type Event = {
  kind: string;
  ref: string;
  source: string;
  state: string;
  line: string;
  occurred: string;
  recorded: string;
  amount?: number;
  currency?: string;
};
type Finding = {
  id: string;
  revision: string;
  state: string;
  reason: string;
  refs: string[];
  line: string;
};
type Relation = {
  from: string;
  to: string;
  source: string;
  kind: string;
  strength: string;
};
type Citation = {
  id: string;
  version: number;
  kind: string;
  speaker: string;
  page: number;
  start: number;
  end: number;
  uncertain: boolean;
};
export type Result = {
  budget: { tokens: number };
  cutoff: string;
  execution: string;
  coverage: string;
  disposition: string;
  reasons: string[];
  issues: string[];
  gaps: string[];
  timeline: Event[];
  documents: {
    ref: string;
    source: string;
    version: number;
    recorded: string;
  }[];
  graph: Relation[];
  retrieval: string;
  observations: Finding[];
  graph_path: { truncated: boolean } | null;
  trace: { stage: string; outcome: string; backoff_ms?: number }[];
  report: null | {
    amounts: Amount[];
    citations: Citation[];
    clauses: { ref: string; effect: string }[];
    findings: { state: string; reason: string }[];
  };
  policy: { applied: string[]; status: string };
  usage: { calls: number; tokens: number; retries: number; cost: number };
  timing_ms: { total: number };
};
export type Benchmark = {
  quality: Record<string, Record<string, number>>;
  queries: number;
  k: number;
  latency: {
    cache: string;
    attempts: number;
    completed: number;
    concurrency: number;
    p95: Record<string, number>;
  }[];
};
export const label = (s: string) =>
  s.replaceAll("_", " ").replace(/^./, (c) => c.toUpperCase());
export const date = (s: string) =>
  s
    ? new Date(s).toLocaleDateString("en-GB", {
        month: "short",
        day: "numeric",
        year: "numeric",
        timeZone: "UTC",
      })
    : "Unknown";
export const money = (n: number, currency = "INR") =>
  new Intl.NumberFormat("en-IN", {
    style: "currency",
    currency,
    minimumFractionDigits: 0,
    maximumFractionDigits: currency === "KWD" ? 3 : 2,
  }).format(
    n /
      (["JPY", "KRW"].includes(currency) ? 1 : currency === "KWD" ? 1000 : 100),
  );
export const requests: Record<string, string> = {
  delivery_confirmation: "Proof of delivery",
  issuer_confirmation: "Invoice ownership confirmation",
  redirect_authorization: "Authorization for address change",
  resolve_status: "Verified settlement status",
};
const explanations: Record<string, [string, string]> = {
  destination_mismatch: [
    "Delivery location mismatch",
    "The carrier scan and the order show different destinations. Check for an authorized redirect.",
  ],
  verify_reuse: [
    "Possible invoice reuse",
    "An invoice reference also appears in another case. The issuer needs to confirm ownership.",
  ],
  confirmation_absent: [
    "Delivery unconfirmed",
    "No verified receipt was available for this item at the investigation cutoff.",
  ],
  exclusive_states: [
    "Conflicting status reports",
    "Two sources report incompatible outcomes. Both records need review.",
  ],
  authorized_destination: [
    "Authorized destination",
    "The delivery location is consistent with the documented recipient instructions.",
  ],
  verified_role: [
    "Recipient authorized",
    "The recipient and buyer have different, documented roles.",
  ],
  superseded: [
    "Correction recorded",
    "The later correction replaces an earlier statement.",
  ],
  goodwill_credit: [
    "Goodwill refund",
    "The merchant explained why the credit preceded the complaint.",
  ],
};
export function Dialog({
  name,
  close,
  children,
}: {
  name: string;
  close: () => void;
  children: ReactNode;
}) {
  const ref = useRef<HTMLDialogElement>(null);
  useEffect(() => {
    const node = ref.current!;
    node.showModal();
    return () => node.close();
  }, []);
  return (
    <dialog ref={ref} onCancel={close} aria-label={name}>
      <header>
        <h2>{name}</h2>
        <button className="icon" aria-label="Close" onClick={close}>
          <X />
        </button>
      </header>
      {children}
    </dialog>
  );
}
export function Table({ head, rows }: { head: string[]; rows: ReactNode[][] }) {
  return (
    <div className="scroll">
      <table>
        <thead>
          <tr>
            {head.map((h) => (
              <th key={h}>{h}</th>
            ))}
          </tr>
        </thead>
        <tbody>
          {rows.map((r, i) => (
            <tr key={i}>
              {r.map((c, j) => (
                <td key={j}>{c}</td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
      {!rows.length && <p>No records at this cutoff.</p>}
    </div>
  );
}
export function Timeline({ data }: { data: Result }) {
  const [sort, setSort] = useState<"occurred" | "recorded">("occurred"),
    [until, setUntil] = useState(data.cutoff.slice(0, 10));
  const rows = data.timeline
    .filter((t) => !until || t.recorded.slice(0, 10) <= until)
    .sort((a, b) => (a[sort] || "").localeCompare(b[sort] || ""));
  return (
    <section>
      <h2>Event timeline</h2>
      <div className="filters">
        <label>
          Sort by
          <select
            value={sort}
            onChange={(e) => setSort(e.target.value as typeof sort)}
          >
            <option value="occurred">Occurrence</option>
            <option value="recorded">Recording time</option>
          </select>
        </label>
        <label>
          Recorded through (UTC)
          <input
            type="date"
            value={until}
            max={data.cutoff.slice(0, 10)}
            onChange={(e) => setUntil(e.target.value)}
          />
        </label>
      </div>
      <Table
        head={["Event", "Source", "Occurred", "Recorded", "Status", "Amount"]}
        rows={rows.map((t) => [
          label(t.kind) + " · " + t.ref,
          label(t.source),
          date(t.occurred),
          date(t.recorded),
          label(t.state),
          t.amount ? money(t.amount, t.currency) : "—",
        ])}
      />
    </section>
  );
}
export function Graph({ data }: { data: Result }) {
  const root = useRef<HTMLDivElement>(null);
  const [error, setError] = useState(false);
  useEffect(() => {
    let disposed = false,
      release = () => {};
    if (data.graph.length)
      import("cytoscape")
        .then(({ default: cy }) => {
          if (disposed) return;
          const edges = data.graph;
          const instance = cy({
            container: root.current,
            elements: [
              ...Array.from(
                new Set(edges.flatMap((e) => [e.from, e.to])),
                (id) => ({ data: { id, label: id } }),
              ),
              ...edges.map((e) => ({
                data: { source: e.from, target: e.to },
                classes: e.strength,
              })),
            ],
            style: [
              {
                selector: "node",
                style: {
                  label: "data(label)",
                  "background-color": "#6554d9",
                  color: "#2c304a",
                  "font-size": 13,
                  "text-margin-y": -6,
                },
              },
              {
                selector: "edge",
                style: { "line-color": "#91a3bc", width: 2 },
              },
              {
                selector: ".possible",
                style: { "line-style": "dashed", "line-color": "#ca791d" },
              },
            ],
            layout: {
              name: "concentric",
              padding: 55,
              concentric: (node) => node.degree(),
              levelWidth: () => 1,
              minNodeSpacing: 110,
            },
            userZoomingEnabled: false,
          });
          release = () => {
            instance.destroy();
          };
        })
        .catch(() => setError(true));
    return () => {
      disposed = true;
      release();
    };
  }, [data]);
  return (
    <section>
      <h2>Evidence graph</h2>
      {data.graph.length && !error ? (
        <>
          <p>
            Solid lines show recorded events. Dashed lines indicate possible
            links.
          </p>
          <div ref={root} className="graph" aria-hidden="true" />
        </>
      ) : (
        <p>Graph unavailable.</p>
      )}
      {data.graph_path?.truncated && (
        <p>Traversal limit reached. Some paths are omitted.</p>
      )}
      <Table
        head={["Case", "Record", "Relationship", "Link", "Source"]}
        rows={data.graph.map((e) => [
          e.from,
          e.to,
          label(e.kind),
          label(e.strength),
          label(e.source),
        ])}
      />
    </section>
  );
}
export function Trace({ data: d }: { data: Result }) {
  return (
    <section>
      <h2>Agent trace</h2>
      <p>
        {label(d.execution)} · {label(d.coverage || "unknown")} coverage ·{" "}
        {label(d.retrieval)} retrieval · {Math.round(d.timing_ms.total)} ms
      </p>
      {d.usage && (
        <p>
          {d.usage.calls} calls · {d.usage.retries} retries ·{" "}
          {d.usage.tokens.toLocaleString()} / {d.budget.tokens.toLocaleString()}{" "}
          estimated tokens · {d.usage.cost} external spend
        </p>
      )}
      <Table
        head={["Step", "Stage", "Outcome", "Backoff"]}
        rows={(d.trace || []).map((t, i) => [
          i + 1,
          label(t.stage),
          label(t.outcome),
          t.backoff_ms ? t.backoff_ms + " ms" : "—",
        ])}
      />
    </section>
  );
}
export function Benchmarks({ data: b }: { data: Benchmark }) {
  return (
    <>
      <section>
        <h2>Retrieval quality</h2>
        <p>
          {b.queries} frozen queries per method · Top {b.k} results
        </p>
        <Table
          head={["Method", "Recall", "Counterevidence recall", "MRR", "nDCG"]}
          rows={Object.entries(b.quality).map(([k, m]) => [
            label(k),
            ...["recall", "counter_recall", "rr", "ndcg"].map((key, i) =>
              i ? (
                m[key].toFixed(3)
              ) : (
                <div className="bar">
                  <i style={{ width: 100 * m[key] + "%" }} />
                  <span>{Math.round(m[key] * 100)}%</span>
                </div>
              ),
            ),
          ])}
        />
      </section>
      <section>
        <h2>Local performance</h2>
        <p>
          Scripted reporter · Hybrid retrieval · P95 latency in milliseconds
        </p>
        <Table
          head={[
            "Cache",
            "Parallel",
            "Completed",
            "Metadata",
            "Ledger",
            "Graph",
            "Retrieval",
            "Total",
            "Cost",
          ]}
          rows={b.latency.map((t) => [
            label(t.cache),
            t.concurrency,
            t.completed + " / " + t.attempts,
            ...[
              "metadata",
              "ledger",
              "graph",
              "retrieval",
              "total",
              "cost",
            ].map((k) => t.p95[k]),
          ])}
        />
      </section>
    </>
  );
}
export function Overview({
  data: d,
  go,
  show,
  request,
}: {
  data: Result;
  go: (s: string) => void;
  show: (f: Finding | null) => void;
  request?: () => void;
}) {
  const amounts = d.report?.amounts || [],
    missing = [...new Set([...d.gaps, ...d.reasons, ...d.issues])];
  const findings = [...d.observations].reverse();
  const lookup: Record<string, string> = {
    captured: "Captured",
    refunded: "Settled refunds",
    unrefunded: "Unrefunded",
    pending: "Pending refunds",
    open_chargeback: "Open chargeback",
    final_credit: "Final chargeback credit",
    lost_exposure: "Lost exposure",
    fees: "Fees",
    requested: "Requested refunds",
    refund_reversed: "Reversed refunds",
    capture_reversed: "Reversed captures",
  };
  const legs = [...new Set(amounts.map((a) => a.leg + "/" + a.currency))];
  return (
    <>
      {!d.report && (
        <div role="alert">
          Report withheld · {d.reasons.map(label).join(", ")}. Only the source
          records and outstanding checks are available.
        </div>
      )}
      {legs.map((leg, i) => (
        <section key={leg} className="amounts">
          {legs.length > 1 && <small>Payment leg {i + 1}</small>}
          <div>
            {Object.entries(lookup).map(([key, l]) => {
              const a = amounts.find(
                (a) => a.leg + "/" + a.currency === leg && a.kind === key,
              );
              if (!a && key !== "unrefunded") return null;
              return (
                <div key={key}>
                  <span>{l}</span>
                  <strong className={key === "unrefunded" ? "purple" : ""}>
                    {a ? money(a.minor, a.currency) : "Withheld"}
                  </strong>
                </div>
              );
            })}
          </div>
        </section>
      ))}
      <div className="columns">
        <section className="findings">
          <header>
            <h2>
              {d.report ? "Investigation findings" : "Preliminary observations"}{" "}
              <small>{findings.length}</small>
            </h2>
            <button className="text" onClick={() => show(null)}>
              Sources <ArrowUpRight />
            </button>
          </header>
          {findings.map((f) => {
            const state = f.state || "source_observation";
            const clear =
              state.includes("explain") || state.includes("resolved");
            const Icon = clear
              ? CheckCircle2
              : f.reason === "destination_mismatch"
                ? MapPin
                : f.reason === "verify_reuse"
                  ? Copy
                  : f.reason === "confirmation_absent"
                    ? FileQuestion
                    : AlertTriangle;
            return (
              <article key={f.id + f.revision}>
                <div
                  className={
                    "symbol " +
                    (clear ? "green" : f.refs.length ? "amber" : "gray")
                  }
                >
                  <Icon />
                </div>
                <div>
                  <h3>{explanations[f.reason]?.[0] || label(f.reason)}</h3>
                  <p>
                    {explanations[f.reason]?.[1] ||
                      label(state) + " · " + label(f.line)}
                  </p>
                  <div className="chips">
                    {f.refs.map((ref) => (
                      <button key={ref} onClick={() => show(f)}>
                        <FileText />
                        {label(
                          d.timeline.find((t) => t.ref === ref)?.source ||
                            d.documents.find((doc) => doc.ref === ref)
                              ?.source ||
                            "record",
                        )}{" "}
                        · {ref}
                      </button>
                    ))}
                    {!f.refs.length && (
                      <small>Missing evidence · {label(f.line)}</small>
                    )}
                  </div>
                </div>
              </article>
            );
          })}
          {!findings.length && (
            <p>
              {d.report
                ? "No conflicting statements identified. Check the ledger and outstanding requirements."
                : "No verified findings available."}
            </p>
          )}
          <footer>
            <button className="text" onClick={() => go("Timeline")}>
              View timeline <ArrowRight />
            </button>
          </footer>
        </section>
        <div className="stack">
          <section>
            <h2>
              <ClipboardList /> Required checks
            </h2>
            {missing.length ? (
              <>
                {missing.map((x) => (
                  <div key={x} className="check">
                    <i />
                    {requests[x] || label(x)}
                  </div>
                ))}
                {request && (
                  <button className="outline wide" onClick={request}>
                    Request evidence
                  </button>
                )}
              </>
            ) : (
              <p>No outstanding requests.</p>
            )}
          </section>
          <section>
            <h2>
              <ReceiptText /> Policy review
            </h2>
            <p>
              {label(d.policy.status)} · {d.policy.applied.length} applicable
              clauses
            </p>
            {(d.report?.clauses || []).map((c) => (
              <div key={c.ref} className="clause">
                <span>{label(c.effect)}</span>
                <small>{c.ref}</small>
              </div>
            ))}
          </section>
        </div>
      </div>
    </>
  );
}
export function Sources({ data, f }: { data: Result; f: Finding | null }) {
  return (
    <>
      {f ? (
        <>
          <p>{explanations[f.reason]?.[0] || label(f.reason)}</p>
          <Table
            head={["Ref", "Source", "Event", "Recorded"]}
            rows={[
              ...data.timeline,
              ...data.documents.map((doc) => ({
                ...doc,
                kind: "Document v" + doc.version,
              })),
            ]
              .filter((t) => f.refs.includes(t.ref))
              .map((t) => [
                t.ref,
                label(t.source),
                label(t.kind),
                date(t.recorded),
              ])}
          />
        </>
      ) : (
        <>
          <p>Document references · Page and character range</p>
          <Table
            head={["Source", "Version", "Claim", "Location"]}
            rows={(data.report?.citations || []).map((c) => [
              label(c.speaker),
              c.version,
              label(c.kind) + (c.uncertain ? " (uncertain)" : ""),
              c.page + " · " + c.start + "–" + c.end,
            ])}
          />
        </>
      )}
    </>
  );
}

import { useId, useState } from "react";
import { List, Waypoints } from "lucide-react";

export type Amount = {
  kind: string;
  minor: number;
  currency: string;
  leg: string;
};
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

const labels: Record<string, string> = {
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
const principal = ["captured", "refunded", "unrefunded"];

// Each ribbon keeps the same thickness at both ends, proportional to its
// share of captured principal. Pending and disputed funds stay separate.
function Ribbons({ share }: { share: number }) {
  const id = useId();
  function band(top: number, center: number, height: number, color: string) {
    if (!height) return null;
    const end = center - height / 2;
    const curve = (offset: number) =>
      `M0 ${top + offset} C 178 ${top + offset} 147 ${end + offset} 360 ${end + offset}`;
    const count = Math.ceil(height / 3);
    const bottom = end + height;
    return (
      <g>
        <path
          d={`${curve(0)} V${bottom} C147 ${bottom} 178 ${top + height} 0 ${top + height} Z`}
          fill={color}
          opacity=".34"
        />
        <g stroke={color} fill="none" strokeWidth={(height / count) * 0.56}>
          {Array.from({ length: count }, (_, n) => (
            <path key={n} d={curve(((n + 0.5) * height) / count)} />
          ))}
        </g>
      </g>
    );
  }
  function terminal(x: number, y: number, height: number, color: string) {
    return (
      <path
        d={`M${x} ${y - height / 2} v${height}`}
        stroke={color}
        strokeLinecap="round"
        strokeWidth={5}
        vectorEffect="non-scaling-stroke"
      />
    );
  }
  return (
    <svg viewBox="0 0 360 160" preserveAspectRatio="none" aria-hidden="true">
      <defs>
        <linearGradient id={id}>
          <stop stopColor="var(--flow)" />
          <stop offset="1" stopColor="var(--refund)" />
        </linearGradient>
      </defs>
      {band(45, 40, 70 * share, "var(--flow)")}
      {band(45 + 70 * share, 120, 70 * (1 - share), "url(#" + id + ")")}
      {terminal(0, 80, 70, "var(--flow)")}
      {terminal(360, 40, 70 * share, "var(--flow)")}
      {terminal(360, 120, 70 * (1 - share), "var(--refund)")}
    </svg>
  );
}

function Payment({ entries, number }: { entries: Amount[]; number?: number }) {
  const [ledger, setLedger] = useState(false);
  const value = (key: string) => entries.find((a) => a.kind === key)?.minor;
  const currency = entries[0].currency;
  const captured = value("captured"),
    refunded = value("refunded"),
    balance = value("unrefunded");
  const canSplit =
    captured != null &&
    captured > 0 &&
    balance != null &&
    balance >= 0 &&
    refunded != null &&
    refunded >= 0 &&
    balance + refunded === captured;
  const flow = canSplit && !ledger;
  const other = Object.keys(labels).filter(
    (key) => !principal.includes(key) && value(key) != null,
  );
  function figure(key: string) {
    const n = value(key);
    return (
      <div className={key} key={key}>
        <dt>{labels[key]}</dt>
        <dd>{n == null ? "Withheld" : money(n, currency)}</dd>
      </div>
    );
  }
  return (
    <section className="amounts">
      <header>
        <h2>
          Payment {flow ? "flow" : "ledger"}{" "}
          <small>
            {number && "Leg " + number + " · "}
            {currency}
          </small>
        </h2>
        {canSplit && (
          <div className="switch" role="group" aria-label="Payment view">
            <button
              title="Flow view"
              aria-label="Flow view"
              aria-pressed={!ledger}
              onClick={() => setLedger(false)}
            >
              <Waypoints />
            </button>
            <button
              title="Ledger view"
              aria-label="Ledger view"
              aria-pressed={ledger}
              onClick={() => setLedger(true)}
            >
              <List />
            </button>
          </div>
        )}
      </header>
      {flow ? (
        <dl className="diagram">
          {figure("captured")}
          <Ribbons share={balance / captured} />
          {figure("unrefunded")}
          {figure("refunded")}
        </dl>
      ) : (
        <dl className="ledger">
          {principal
            .filter((key) => key === "unrefunded" || value(key) != null)
            .map(figure)}
        </dl>
      )}
      {other.length > 0 && <dl className="other">{other.map(figure)}</dl>}
    </section>
  );
}
export function Payments({ amounts }: { amounts: Amount[] }) {
  const legs = [...new Set(amounts.map((a) => a.leg + "/" + a.currency))];
  return (
    <>
      {legs.map((leg, i) => (
        <Payment
          key={leg}
          entries={amounts.filter((a) => a.leg + "/" + a.currency === leg)}
          number={legs.length > 1 ? i + 1 : undefined}
        />
      ))}
    </>
  );
}

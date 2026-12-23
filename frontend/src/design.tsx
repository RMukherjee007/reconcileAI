import "@fontsource-variable/manrope";

export function Artwork() {
  return (
    <svg
      className="ribbon"
      viewBox="0 0 850 400"
      aria-hidden="true"
      fill="none"
    >
      <defs>
        <linearGradient id="thread" x1="0" x2="1" y1="0" y2=".3">
          <stop stopColor="#ffac58" />
          <stop offset=".23" stopColor="#ff5928" />
          <stop offset=".50" stopColor="#d72c28" />
          <stop offset=".7" stopColor="#ff8250" />
          <stop offset="1" stopColor="#ff4125" />
        </linearGradient>
      </defs>
      <g stroke="url(#thread)" strokeWidth="1.25">
        {Array.from({ length: 72 }, (_, i) => {
          const t = i / 71;
          return (
            <path
              key={i}
              d={`M ${-8 + t * 45} ${460 - 102 * t} C ${130 + t * 31} ${110 - 250 * t}, ${290 - t * 77} ${-165 + 660 * t}, ${450 + 100 * t} ${197 + 63 * t} S ${805 - 190 * t} ${-180 - 50 * t}, 944 ${90 + 350 * t}`}
            />
          );
        })}
      </g>
    </svg>
  );
}
export function Wordmark() {
  return (
    <div className="brand">
      <svg viewBox="0 0 36 34" aria-hidden="true">
        {[0, 1, 2, 3].map((n) => (
          <ellipse
            key={n}
            cx={11 + n * 4.7}
            cy="17"
            rx="6.3"
            ry="15"
            transform={`rotate(22 ${11 + n * 4.7} 17)`}
            fill="none"
            stroke="currentColor"
            strokeWidth="2.1"
          />
        ))}
      </svg>
      Reconcile<span>AI</span>
    </div>
  );
}

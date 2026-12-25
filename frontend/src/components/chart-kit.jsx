import { createContext, useCallback, useContext, useEffect, useRef, useState } from "react";

const TipContext = createContext(() => {});

/** One tooltip for the page. `tip(node)` gives a mark its hover and focus handlers. */
export function TipProvider({ children }) {
  const [tip, setTip] = useState(null);
  return (
    <TipContext value={setTip}>
      {children}
      {tip && (
        <div className="tip" role="tooltip" style={{
          left: Math.min(tip.x + 14, window.innerWidth - 290), top: tip.y + 16,
        }}>{tip.node}</div>
      )}
    </TipContext>
  );
}

export function useTip() {
  const setTip = useContext(TipContext);
  return useCallback((node, label) => {
    const move = (e) => setTip({ x: e.clientX, y: e.clientY, node });
    return {
      onPointerEnter: move, onPointerMove: move, onPointerLeave: () => setTip(null),
      onFocus: (e) => {
        const box = e.currentTarget.getBoundingClientRect();
        setTip({ x: box.right, y: box.top, node });
      },
      onBlur: () => setTip(null),
      ...(label && { tabIndex: 0, role: "img", "aria-label": label }),
    };
  }, [setTip]);
}

export function useWidth() {
  const ref = useRef(null);
  const [width, setWidth] = useState(0);
  useEffect(() => {
    const observer = new ResizeObserver(([entry]) => setWidth(Math.floor(entry.contentRect.width)));
    observer.observe(ref.current);
    return () => observer.disconnect();
  }, []);
  return [ref, width];
}

/** A titled chart that can always be read as a table instead. table = {cols, rows}. */
export function Figure({ title, note, legend, table, className = "", children }) {
  const [asTable, setAsTable] = useState(false);
  return (
    <section className={`figure ${className}`}>
      <header>
        <div>
          <h2>{title}</h2>
          {note && <p className="note">{note}</p>}
        </div>
        {table && (
          <button type="button" className="quiet" aria-pressed={asTable} onClick={() => setAsTable(!asTable)}>
            {asTable ? "Show chart" : "Show table"}
          </button>
        )}
      </header>
      {asTable ? <Table {...table} /> : (
        <>
          {legend && <Legend items={legend} />}
          {children}
        </>
      )}
    </section>
  );
}

export function Table({ cols, rows }) {
  return (
    <div className="scroll">
      <table>
        <thead><tr>{cols.map((c) => <th key={c} scope="col">{c}</th>)}</tr></thead>
        <tbody>
          {rows.map((row, i) => <tr key={i}>{row.map((cell, j) => <td key={j}>{cell}</td>)}</tr>)}
        </tbody>
      </table>
    </div>
  );
}

/** items: [name, colour, shape] where shape is line, dot, ring or dash. */
export function Legend({ items }) {
  return (
    <ul className="legend">
      {items.map(([name, colour, shape = "dot"]) => (
        <li key={name}>
          <svg width="18" height="12" aria-hidden="true">
            {shape === "dot" && <circle cx="9" cy="6" r="4.5" fill={colour} />}
            {shape === "ring" && <circle cx="9" cy="6" r="3.5" fill="#fff" stroke={colour} strokeWidth="2" />}
            {(shape === "line" || shape === "dash") && (
              <line x1="0" x2="18" y1="6" y2="6" stroke={colour} strokeWidth="2.5"
                strokeDasharray={shape === "dash" ? "4 3" : undefined} />)}
          </svg>
          {name}
        </li>
      ))}
    </ul>
  );
}

export const Empty = ({ children }) => <p className="empty">{children}</p>;

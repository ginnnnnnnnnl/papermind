import { useEffect, useRef, useState } from "react";
import { api } from "../api.js";
import Summary from "./Summary.jsx";

const POLL_INTERVAL_MS = 2000;

const STATUS_LABEL = {
  queued: "Queued",
  processing: "Processing...",
  ready: "Ready",
  failed: "Failed",
};

export default function PaperList({ refreshSignal, onPapersChange, onAsk }) {
  const [papers, setPapers] = useState([]);
  const [error, setError] = useState("");
  const pollingIds = useRef(new Set());

  async function refresh() {
    try {
      const data = await api.listPapers();
      setPapers(data);
      setError("");
    } catch (err) {
      setError(err.message);
    }
  }

  // The library chat needs the ready papers for its "Ask about" list.
  useEffect(() => {
    onPapersChange?.(papers);
  }, [papers]);

  // Re-fetch the full list whenever a new paper is uploaded.
  useEffect(() => {
    refresh();
  }, [refreshSignal]);

  // Poll status for any paper still queued/processing (Sec. 5.1.5:
  // GET /api/papers/<id>/status/ is exactly what this indicator uses).
  useEffect(() => {
    const inProgress = papers.filter((p) => p.status === "queued" || p.status === "processing");
    if (inProgress.length === 0) return;

    const interval = setInterval(async () => {
      let changed = false;
      const updates = await Promise.all(
        inProgress.map(async (p) => {
          try {
            const s = await api.getPaperStatus(p.id);
            if (s.status !== p.status) changed = true;
            return s;
          } catch {
            return null;
          }
        })
      );
      if (changed) {
        setPapers((prev) =>
          prev.map((p) => {
            const u = updates.find((x) => x && x.id === p.id);
            return u ? { ...p, status: u.status, error_message: u.error_message } : p;
          })
        );
        // A paper that just became "ready" needs its summary re-fetched
        // (the status endpoint only returns status + error_message).
        refresh();
      }
    }, POLL_INTERVAL_MS);

    return () => clearInterval(interval);
  }, [papers]);

  async function handleRetry(id) {
    try {
      const updated = await api.reprocessPaper(id);
      setPapers((prev) => prev.map((p) => (p.id === id ? updated : p)));
    } catch (err) {
      setError(err.message);
    }
  }

  async function handleOpen(id) {
    try {
      await api.openPaperFile(id);
    } catch (err) {
      setError(err.message);
    }
  }

  async function handleDelete(id) {
    if (!confirm("Delete this paper? Its file, text, summary and notes are permanently removed.")) return;
    try {
      await api.deletePaper(id);
      setPapers((prev) => prev.filter((p) => p.id !== id));
    } catch (err) {
      setError(err.message);
    }
  }

  return (
    <div className="card">
      <h2>Your library</h2>
      {error && <p className="error">{error}</p>}
      {papers.length === 0 && <p className="muted">No papers yet -- upload one above.</p>}
      <ul className="paper-list">
        {papers.map((p) => (
          <li key={p.id} className={`paper-item status-${p.status}`}>
            <div className="paper-item-header">
              <strong>{p.title}</strong>
              <span className={`badge badge-${p.status}`}>{STATUS_LABEL[p.status] || p.status}</span>
              <button className="link-button" onClick={() => handleOpen(p.id)}>
                Open PDF
              </button>
              {p.status === "ready" && onAsk && (
                <button className="link-button" onClick={() => onAsk(p)}>
                  Ask about this paper
                </button>
              )}
              {p.status === "failed" && (
                <button className="link-button" onClick={() => handleRetry(p.id)}>
                  Retry
                </button>
              )}
              <button className="link-button danger" onClick={() => handleDelete(p.id)}>
                Delete
              </button>
            </div>
            {p.status === "failed" && p.error_message && (
              <p className="error small">{p.error_message}</p>
            )}
            {p.summary?.abstract_summary && <Summary text={p.summary.abstract_summary} />}
          </li>
        ))}
      </ul>
    </div>
  );
}

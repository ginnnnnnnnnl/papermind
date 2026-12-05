import { useEffect, useRef, useState } from "react";
import Markdown from "./Markdown.jsx";

// Suggested questions (PS3: P4 found the "GLUE" example unhelpful and asked
// for prompts like "Explain the method" and "What are the limitations?").
const SUGGESTIONS = [
  "What is this paper about?",
  "Explain the method simply",
  "What are the limitations?",
  "Which datasets and results are reported?",
];

const toMessages = (logs) =>
  logs.flatMap((log) => [
    { role: "user", text: log.question },
    { role: "assistant", text: log.answer, sources: log.sources },
  ]);

/**
 * Reusable RAG chat for the personal library and for "Ask this collection".
 *
 *   ask(question, paperIds)  -> QueryLog {answer, sources:[{n, paper_id, page_no, score, ...}]}
 *   loadHistory()            -> [QueryLog]   (your earlier questions, from the server)
 *   openSource(source)       -> opens the PDF at the source's page
 *   scopeOptions             -> [{id, title}] papers you can narrow the question to
 *   scope / onScopeChange    -> selected paper id ("" = everything), owned by the parent
 */
export default function ChatBox({
  title, hint, ask, loadHistory, openSource, scopeOptions = [], scope = "", onScopeChange,
  everythingLabel = "All my papers", placeholder = "Ask a question about your papers…",
}) {
  const [question, setQuestion] = useState("");
  const [messages, setMessages] = useState([]); // {role, text, sources?, error?}
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [showScoreHelp, setShowScoreHelp] = useState(false);
  const logRef = useRef(null);

  // Keep the newest message in view (after history loads and after each answer).
  useEffect(() => {
    if (logRef.current) logRef.current.scrollTop = logRef.current.scrollHeight;
  }, [messages, busy]);

  // History lives on the server (QueryLog), so it survives logout and other devices.
  useEffect(() => {
    let alive = true;
    loadHistory?.()
      .then((logs) => alive && setMessages(toMessages(logs)))
      .catch(() => {}); // no history is fine; the chat still works
    return () => {
      alive = false;
    };
  }, []);

  // A paper that was deleted or unshared disappears from the scope list.
  useEffect(() => {
    if (scope && !scopeOptions.some((p) => String(p.id) === String(scope))) onScopeChange?.("");
  }, [scopeOptions, scope]);

  async function send(q) {
    q = q.trim();
    if (!q || busy) return;
    setMessages((prev) => [...prev, { role: "user", text: q }]);
    setQuestion("");
    setBusy(true);
    try {
      const log = await ask(q, scope ? [Number(scope)] : undefined);
      setMessages((prev) => [...prev, { role: "assistant", text: log.answer, sources: log.sources }]);
    } catch (err) {
      setMessages((prev) => [...prev, { role: "assistant", text: `Error: ${err.message}`, error: true }]);
    } finally {
      setBusy(false);
    }
  }

  async function open(source) {
    setError("");
    try {
      await openSource(source);
    } catch (err) {
      setError(err.message);
    }
  }

  const scopeTitle = scope ? scopeOptions.find((p) => String(p.id) === String(scope))?.title : null;

  return (
    <div className="card">
      <div className="row-between">
        <h2>{title}</h2>
        {messages.length > 0 && (
          <button className="link-button" onClick={() => setMessages([])}
                  title="Hides the conversation here. Your questions stay in your private history.">
            Clear view
          </button>
        )}
      </div>

      {error && <p className="error small">{error}</p>}
      <div className="chat-log" ref={logRef}>
        {messages.length === 0 && <p className="muted">{hint}</p>}
        {messages.map((m, i) => {
          const byN = new Map((m.sources || []).map((s) => [s.n, s]));
          return (
            <div key={i} className={`chat-msg chat-${m.role}`}>
              <span className="chat-role">{m.role === "user" ? "You" : "PaperMind"}</span>
              {m.role === "assistant" && !m.error ? (
                <div className="chat-bubble">
                  <Markdown
                    text={m.text}
                    onCite={(n) => byN.has(n) && open(byN.get(n))}
                    sourceLabel={(n) => byN.has(n) && `${byN.get(n).paper_title || "paper"}, page ${byN.get(n).page_no}`}
                  />
                </div>
              ) : (
                <p className={m.error ? "error" : ""}>{m.text}</p>
              )}
              {m.sources?.length > 0 && (
                <ol className="sources">
                  {m.sources.map((s) => (
                    <li key={s.chunk_id}>
                      <button type="button" className="link-button source-link" onClick={() => open(s)}
                              title="Open the PDF at this page">
                        [{s.n}] {s.paper_title || "Untitled"}, p.{s.page_no}
                      </button>{" "}
                      <span className="muted">match {Number(s.score).toFixed(2)}</span>
                    </li>
                  ))}
                  <li className="score-help-row">
                    <button type="button" className="link-button small" onClick={() => setShowScoreHelp((v) => !v)}>
                      What is “match”?
                    </button>
                  </li>
                </ol>
              )}
            </div>
          );
        })}
        {busy && <p className="muted">Thinking…</p>}
      </div>

      {showScoreHelp && (
        <p className="note small">
          <strong>Match</strong> (0–1) is how close a passage's meaning is to your question. It decides which
          passages the AI reads. It is <em>not</em> how confident or correct the answer is: a good answer can come
          from passages with a low match. Click a source to check it in the PDF.
        </p>
      )}

      {scopeOptions.length > 0 && (
        <label className="scope">
          Ask about
          <select value={scope} onChange={(e) => onScopeChange?.(e.target.value)}>
            <option value="">{everythingLabel}</option>
            {scopeOptions.map((p) => (
              <option key={p.id} value={p.id}>{p.title || "Untitled"}</option>
            ))}
          </select>
        </label>
      )}

      <div className="suggestions">
        {SUGGESTIONS.map((s) => (
          <button key={s} type="button" className="chip" disabled={busy} onClick={() => send(s)}>{s}</button>
        ))}
      </div>

      <form onSubmit={(e) => { e.preventDefault(); send(question); }} className="chat-form">
        <input
          value={question}
          maxLength={1000}
          onChange={(e) => setQuestion(e.target.value)}
          placeholder={scopeTitle ? `Ask about “${scopeTitle}”…` : placeholder}
        />
        <button type="submit" disabled={busy || !question.trim()}>
          {busy ? "Asking..." : "Ask"}
        </button>
      </form>
    </div>
  );
}

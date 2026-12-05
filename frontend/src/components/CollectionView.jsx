import { useEffect, useState } from "react";
import { api } from "../api.js";
import ChatBox from "./ChatBox.jsx";
import CommentThread from "./CommentThread.jsx";
import Summary from "./Summary.jsx";

export default function CollectionView({ collectionId, isOwner, onBack }) {
  const [collection, setCollection] = useState(null);
  const [shared, setShared] = useState([]);
  const [myPapers, setMyPapers] = useState([]);
  const [toShare, setToShare] = useState("");
  const [scope, setScope] = useState(""); // "" = whole collection, else a shared paper id
  const [error, setError] = useState("");

  async function load() {
    try {
      const [c, s, mine] = await Promise.all([
        api.getCollection(collectionId),
        api.listSharedPapers(collectionId),
        api.listPapers(),
      ]);
      setCollection(c);
      setShared(s);
      setMyPapers(mine);
    } catch (err) {
      setError(err.message);
    }
  }

  useEffect(() => {
    load();
  }, [collectionId]);

  const sharedIds = new Set(shared.map((p) => p.paper_id));
  const shareable = myPapers.filter((p) => p.status === "ready" && !sharedIds.has(p.id));
  const myIds = new Set(myPapers.map((p) => p.id));

  async function act(fn) {
    setError("");
    try {
      await fn();
      await load();
    } catch (err) {
      setError(err.message);
    }
  }

  if (!collection) return <div className="card">{error ? <p className="error">{error}</p> : "Loading…"}</div>;

  return (
    <div className="column">
      <button className="link-button back" onClick={onBack}>← {collection.group_name}</button>
      <div className="card">
        <div className="row-between">
          <h2>{collection.name}</h2>
          <button className="link-button"
                  onClick={() => {
                    const name = prompt("Rename collection:", collection.name);
                    if (name && name.trim() && name !== collection.name) act(() => api.renameCollection(collectionId, name.trim()));
                  }}>
            Rename
          </button>
        </div>
        <p className="muted small">
          Created by {collection.created_by}
          {collection.updated_by &&
            ` · last edited by ${collection.updated_by}, ${new Date(collection.updated_at).toLocaleString()}`}
        </p>
        {error && <p className="error">{error}</p>}
        {shared.length === 0 && <p className="muted">No papers shared yet.</p>}
        <ul className="paper-list">
          {shared.map((p) => (
            <li key={p.paper_id} className="paper-item">
              <div className="paper-item-header">
                <strong>{p.title || "Untitled"}</strong>
                <span className="muted small">shared by {p.owner}</span>
                <button className="link-button push-right"
                        onClick={() => act(() => api.openSharedFile(collectionId, p.paper_id))}>
                  Open PDF
                </button>
                <button className="link-button" onClick={() => setScope(String(p.paper_id))}>
                  Ask about this paper
                </button>
                {(myIds.has(p.paper_id) || isOwner) && (
                  <button className="link-button danger"
                          onClick={() => act(() => api.unsharePaper(collectionId, p.paper_id))}>
                    Unshare
                  </button>
                )}
              </div>
              {p.summary && <Summary text={p.summary} />}
            </li>
          ))}
        </ul>
        <form
          className="inline-form"
          onSubmit={(e) => {
            e.preventDefault();
            act(async () => {
              await api.sharePaper(collectionId, Number(toShare));
              setToShare("");
            });
          }}
        >
          <select value={toShare} onChange={(e) => setToShare(e.target.value)} required>
            <option value="">
              {shareable.length ? "Share one of your papers…" : "No ready papers of yours left to share"}
            </option>
            {shareable.map((p) => (
              <option key={p.id} value={p.id}>{p.title || p.filename}</option>
            ))}
          </select>
          <button type="submit" disabled={!toShare}>Share</button>
        </form>
        <p className="muted small">
          Sharing gives group members read access to the paper's title, summary and PDF while it's in this
          collection. You stay the owner, and your other papers stay private.
        </p>
      </div>

      <ChatBox
        key={collectionId}
        title="Ask the AI about these papers"
        hint="Searches only the papers shared in this collection. Your questions here are private to you; to ask the group, use Discussion & Q&A below."
        ask={(q, ids) => api.askCollection(collectionId, q, ids)}
        loadHistory={() => api.collectionHistory(collectionId)}
        openSource={(s) => api.openSharedFile(collectionId, s.paper_id, s.page_no)}
        scopeOptions={shared.filter((p) => p.status === "ready").map((p) => ({ id: p.paper_id, title: p.title }))}
        scope={scope}
        onScopeChange={setScope}
        everythingLabel="All papers in this collection"
        placeholder="Ask the AI about the papers shared here…"
      />

      <CommentThread collectionId={collectionId} papers={shared} isOwner={isOwner} />
    </div>
  );
}

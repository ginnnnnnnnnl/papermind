import { useEffect, useState } from "react";
import { api } from "../api.js";
import CollectionView from "./CollectionView.jsx";
import Author from "./Author.jsx";

export default function GroupView({ groupId, me, onLeft }) {
  const [group, setGroup] = useState(null);
  const [members, setMembers] = useState([]);
  const [collections, setCollections] = useState([]);
  const [openCollection, setOpenCollection] = useState(null);
  const [queue, setQueue] = useState([]);
  const [newMember, setNewMember] = useState("");
  const [preview, setPreview] = useState(null); // person found by email/username, not yet added
  const [newCollection, setNewCollection] = useState("");
  const [error, setError] = useState("");

  const isOwner = group?.my_role === "owner";
  const myId = members.find((m) => m.username === me)?.user_id;

  async function load() {
    try {
      const [g, ms, cs] = await Promise.all([
        api.getGroup(groupId),
        api.listMembers(groupId),
        api.listCollections(groupId),
      ]);
      setGroup(g);
      setMembers(ms);
      setCollections(cs);
      if (g.my_role === "owner") setQueue(await api.moderationQueue(groupId));
    } catch (err) {
      setError(err.message);
    }
  }

  useEffect(() => {
    load();
  }, [groupId]);

  const run = (fn) => async (...args) => {
    setError("");
    try {
      await fn(...args);
      await load();
    } catch (err) {
      setError(err.message);
    }
  };

  // Invite in two steps (PS3, U1/P2): find the person, check their profile,
  // then add them -- like adding a collaborator on GitHub.
  async function findMember(e) {
    e.preventDefault();
    setError("");
    setPreview(null);
    try {
      setPreview(await api.lookupMember(groupId, newMember.trim()));
    } catch (err) {
      setError(err.message);
    }
  }
  const confirmAdd = run(async () => {
    await api.addMember(groupId, { user_id: preview.user_id });
    setPreview(null);
    setNewMember("");
  });
  const removeMember = run(async (m) => {
    if (!confirm(`Remove ${m.username}? Their shared papers will be removed from this group's collections.`)) return;
    await api.removeMember(groupId, m.user_id);
  });
  const createCollection = run(async (e) => {
    e.preventDefault();
    await api.createCollection(groupId, newCollection.trim(), "");
    setNewCollection("");
  });
  const resolve = run(async (c, action) => {
    if (action === "hide") await api.hideComment(c.id, prompt("Reason (optional):") || "");
    else await api.dismissReports(c.id);
  });

  async function leave() {
    if (!confirm("Leave this group? Your papers will be unshared from its collections.")) return;
    try {
      await api.removeMember(groupId, myId);
      onLeft();
    } catch (err) {
      setError(err.message);
    }
  }

  async function deleteGroup() {
    if (!confirm(`Delete "${group.name}" and all its collections and comments? This can't be undone.`)) return;
    try {
      await api.deleteGroup(groupId);
      onLeft();
    } catch (err) {
      setError(err.message);
    }
  }

  if (!group) return <div className="card">{error ? <p className="error">{error}</p> : "Loading…"}</div>;

  if (openCollection) {
    return (
      <CollectionView
        collectionId={openCollection}
        isOwner={isOwner}
        onBack={() => {
          setOpenCollection(null);
          load();
        }}
      />
    );
  }

  return (
    <div className="column">
      <div className="card">
        <div className="row-between">
          <h2>{group.name}</h2>
          <div>
            {isOwner ? (
              <button className="link-button danger" onClick={deleteGroup}>Delete group</button>
            ) : (
              <button className="link-button danger" onClick={leave}>Leave group</button>
            )}
          </div>
        </div>
        {error && <p className="error">{error}</p>}

        <h3>Collections</h3>
        {collections.length === 0 && <p className="muted">No collections yet.</p>}
        <ul className="paper-list">
          {collections.map((c) => (
            <li key={c.id} className="paper-item clickable" onClick={() => setOpenCollection(c.id)}>
              <div className="paper-item-header">
                <strong>{c.name}</strong>
                <span className="badge">{c.paper_count} paper{c.paper_count === 1 ? "" : "s"}</span>
                <span className="muted small push-right">by {c.created_by}</span>
              </div>
            </li>
          ))}
        </ul>
        <form onSubmit={createCollection} className="inline-form">
          <input value={newCollection} onChange={(e) => setNewCollection(e.target.value)}
                 placeholder="New collection, e.g. 'Lit review: RAG evaluation'" required />
          <button type="submit" disabled={!newCollection.trim()}>Add</button>
        </form>
      </div>

      {isOwner && queue.length > 0 && (
        <div className="card warn">
          <h2>Moderation queue ({queue.length})</h2>
          {queue.map((c) => (
            <div key={c.id} className="comment">
              <div className="comment-meta">
                <strong>{c.author}</strong> in <em>{c.collection.name}</em>
              </div>
              <p className="comment-body">{c.body}</p>
              <ul className="small muted">
                {c.reports.map((r, i) => (
                  <li key={i}>reported by {r.reporter}{r.reason ? `: "${r.reason}"` : ""}</li>
                ))}
              </ul>
              <button className="link-button danger" onClick={() => resolve(c, "hide")}>Hide comment</button>
              <button className="link-button" onClick={() => resolve(c, "dismiss")}>Dismiss reports</button>
            </div>
          ))}
        </div>
      )}

      <div className="card">
        <h2>Members</h2>
        <ul className="member-list">
          {members.map((m) => (
            <li key={m.user_id} className="member">
              <span className="avatar" aria-hidden="true">{(m.profile?.display_name || m.username)[0].toUpperCase()}</span>
              <div className="member-text">
                <div>
                  <Author name={m.username} profile={m.profile} />{" "}
                  <span className="muted small">@{m.username}</span>{" "}
                  <span className="badge">{m.role}</span>
                </div>
                {(m.profile?.affiliation || m.profile?.bio) && (
                  <div className="muted small">
                    {[m.profile.affiliation, m.profile.bio].filter(Boolean).join(" · ")}
                  </div>
                )}
              </div>
              {isOwner && m.role !== "owner" && (
                <button className="link-button danger push-right" onClick={() => removeMember(m)}>Remove</button>
              )}
            </li>
          ))}
        </ul>
        {isOwner && (
          <>
            <form onSubmit={findMember} className="inline-form">
              <input value={newMember}
                     onChange={(e) => { setNewMember(e.target.value); setPreview(null); }}
                     placeholder="Invite by email or username" required />
              <button type="submit" disabled={!newMember.trim()}>Find</button>
            </form>
            {preview && (
              <div className="preview-card" aria-live="polite">
                <span className="avatar large" aria-hidden="true">{preview.display_name[0].toUpperCase()}</span>
                <div className="member-text">
                  <strong>{preview.display_name}</strong> <span className="muted small">@{preview.username}</span>
                  {preview.affiliation && <div className="small">{preview.affiliation}</div>}
                  <div className="muted small">{preview.bio || "No bio yet."}</div>
                </div>
                <div className="preview-actions">
                  {preview.already_member ? (
                    <span className="muted small">Already a member</span>
                  ) : (
                    <button type="button" onClick={confirmAdd}>Add to group</button>
                  )}
                  <button type="button" className="link-button" onClick={() => setPreview(null)}>Cancel</button>
                </div>
              </div>
            )}
          </>
        )}
      </div>
    </div>
  );
}

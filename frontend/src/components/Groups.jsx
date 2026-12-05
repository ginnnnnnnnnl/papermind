import { useEffect, useState } from "react";
import { api } from "../api.js";
import GroupView from "./GroupView.jsx";

/** Left: my groups + create. Right: the selected group. */
export default function Groups({ me }) {
  const [groups, setGroups] = useState([]);
  const [selected, setSelected] = useState(null);
  const [name, setName] = useState("");
  const [error, setError] = useState("");

  async function load(selectId) {
    try {
      const gs = await api.listGroups();
      setGroups(gs);
      const keep = gs.find((g) => g.id === (selectId ?? selected));
      setSelected(keep ? keep.id : gs[0]?.id ?? null);
    } catch (err) {
      setError(err.message);
    }
  }

  useEffect(() => {
    load();
  }, []);

  async function handleCreate(e) {
    e.preventDefault();
    try {
      const g = await api.createGroup(name.trim(), "");
      setName("");
      load(g.id);
    } catch (err) {
      setError(err.message);
    }
  }

  return (
    <main className="groups-layout">
      <aside className="card">
        <h2>Your groups</h2>
        {error && <p className="error">{error}</p>}
        {groups.length === 0 && <p className="muted">You're not in any group yet.</p>}
        <ul className="nav-list">
          {groups.map((g) => (
            <li key={g.id}>
              <button
                className={g.id === selected ? "nav-item active" : "nav-item"}
                onClick={() => setSelected(g.id)}
              >
                {g.name}
                <span className="muted small">
                  {g.member_count} member{g.member_count === 1 ? "" : "s"} · {g.my_role}
                </span>
              </button>
            </li>
          ))}
        </ul>
        <form onSubmit={handleCreate} className="inline-form">
          <input value={name} onChange={(e) => setName(e.target.value)} placeholder="New group name" required />
          <button type="submit" disabled={!name.trim()}>Create</button>
        </form>
      </aside>
      <section>
        {selected ? (
          <GroupView key={selected} groupId={selected} me={me} onLeft={() => load(null)} />
        ) : (
          <div className="card muted">Create a group to share collections with your lab.</div>
        )}
      </section>
    </main>
  );
}

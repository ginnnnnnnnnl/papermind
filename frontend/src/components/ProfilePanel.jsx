import { useEffect, useState } from "react";
import { api } from "../api.js";

const LIMITS = { display_name: 80, affiliation: 120, bio: 300 };

// Your public profile (PS3, U3/P2: "who are the people in my group?").
// Group members see display name, affiliation and bio -- never your email.
export default function ProfilePanel({ onClose }) {
  const [form, setForm] = useState(null);
  const [status, setStatus] = useState("");
  const [error, setError] = useState("");

  useEffect(() => {
    api.me().then(setForm).catch((err) => setError(err.message));
  }, []);

  const set = (field) => (e) => setForm({ ...form, [field]: e.target.value });

  async function save(e) {
    e.preventDefault();
    setError("");
    setStatus("");
    try {
      const { email, display_name, affiliation, bio } = form;
      setForm(await api.updateMe({ email, display_name, affiliation, bio }));
      setStatus("Saved.");
    } catch (err) {
      setError(err.message);
    }
  }

  return (
    <div className="overlay" role="dialog" aria-modal="true" aria-label="Your profile"
         onClick={(e) => e.target === e.currentTarget && onClose()}>
      <div className="card dialog">
        <div className="row-between">
          <h2>Your profile</h2>
          <button className="link-button" onClick={onClose} aria-label="Close">Close</button>
        </div>
        {!form && !error && <p className="muted">Loading…</p>}
        {form && (
          <form onSubmit={save}>
            <p className="muted small">Signed in as <strong>{form.username}</strong></p>
            <label>
              Display name
              <input value={form.display_name} maxLength={LIMITS.display_name} onChange={set("display_name")}
                     placeholder="How group members see you" />
            </label>
            <label>
              Affiliation
              <input value={form.affiliation} maxLength={LIMITS.affiliation} onChange={set("affiliation")}
                     placeholder="e.g. AIT, Computer Science" />
            </label>
            <label>
              About you <span className="muted small">({form.bio.length}/{LIMITS.bio})</span>
              <textarea rows={3} value={form.bio} maxLength={LIMITS.bio} onChange={set("bio")}
                        placeholder="Your research topic, so group members know who you are" />
            </label>
            <label>
              Email <span className="muted small">(private: lets group owners find you to invite you)</span>
              <input type="email" value={form.email} onChange={set("email")} placeholder="you@university.edu" />
            </label>
            {error && <p className="error">{error}</p>}
            {status && <p className="ok small">{status}</p>}
            <button type="submit">Save profile</button>
          </form>
        )}
        {error && !form && <p className="error">{error}</p>}
      </div>
    </div>
  );
}

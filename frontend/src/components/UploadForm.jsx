import { useState } from "react";
import { api } from "../api.js";

export default function UploadForm({ onUploaded }) {
  const [title, setTitle] = useState("");
  const [file, setFile] = useState(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  async function handleSubmit(e) {
    e.preventDefault();
    if (!file) return;
    if (file.size > 20 * 1024 * 1024) {
      setError("File too large (max 20 MB).");
      return;
    }
    setBusy(true);
    setError("");
    try {
      const paper = await api.uploadPaper(title || file.name, file);
      setTitle("");
      setFile(null);
      e.target.reset();
      onUploaded(paper);
    } catch (err) {
      setError(err.message);
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="card">
      <h2>Upload a paper</h2>
      <form onSubmit={handleSubmit}>
        <label>
          Title (optional)
          <input value={title} onChange={(e) => setTitle(e.target.value)} placeholder="Defaults to file name" />
        </label>
        <label>
          PDF file
          <input type="file" accept="application/pdf" onChange={(e) => setFile(e.target.files[0])} required />
        </label>
        {error && <p className="error">{error}</p>}
        <button type="submit" disabled={busy || !file}>
          {busy ? "Uploading..." : "Upload"}
        </button>
      </form>
      {/* PS3 (all four participants): be clear about privacy, sharing and deletion. */}
      <details className="data-note">
        <summary>How your papers are used</summary>
        <ul>
          <li><strong>Private by default.</strong> Only you can see a paper until you share it into a group collection.</li>
          <li><strong>Sharing is per paper.</strong> Group members see that paper's title, summary and PDF, never your other papers or your questions.</li>
          <li><strong>Search runs on our server.</strong> To answer a question, only the 5 most relevant passages (and short summaries) are sent to Google's Gemini model.</li>
          <li><strong>Don't upload confidential drafts</strong> or files with identifiable participant data unless you have permission.</li>
          <li><strong>Delete means delete.</strong> Deleting a paper removes its file, text and summary.</li>
        </ul>
      </details>
    </div>
  );
}

import { useState } from "react";
import Markdown from "./Markdown.jsx";

// A paper's AI summary: short preview with "Show full summary" (PS3, P4 could
// not find where to read the rest of a shortened summary).
export default function Summary({ text }) {
  const [open, setOpen] = useState(false);
  const long = text.length > 220;
  return (
    <div className="summary-box">
      <div className={open || !long ? "summary-full" : "summary-clamped"}>
        <Markdown text={text} />
      </div>
      {long && (
        <button type="button" className="link-button small" onClick={() => setOpen((v) => !v)}>
          {open ? "Show less" : "Show full summary"}
        </button>
      )}
      <span className="muted small ai-label">AI summary: check details in the PDF.</span>
    </div>
  );
}

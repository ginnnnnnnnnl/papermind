// Renders the small Markdown subset Gemini uses (paragraphs, "- " and "1. "
// lists, **bold**, *italic*, `code`, "#" headings) as React elements.
//
// SAFETY: this never uses dangerouslySetInnerHTML. Every piece of text becomes
// a React text node, which React escapes, so an answer built from a malicious
// PDF can't inject HTML or scripts.
//
// Citations like [1], [2, 3] or [S1] become buttons when `onCite` is given:
// clicking [2] calls onCite(2), which opens the PDF at that source's page.

// Source of the inline pattern. A NEW RegExp is made for every call, because
// inline() recurses (bold text can contain citations) and a shared /g regex
// would have its position reset by the inner call -- an endless loop.
const INLINE_SRC = String.raw`(\*\*[^*\n]+\*\*|\*[^*\s][^*\n]*\*|(?<![A-Za-z0-9])_[^_\s][^_\n]*_(?![A-Za-z0-9])|` + "`[^`\\n]+`" +
  String.raw`|\[(?:S?\d+)(?:\s*,\s*S?\d+)*\])`;

function Citation({ text, onCite, sourceLabel }) {
  const refs = text.slice(1, -1).split(",").map((r) => r.trim());
  return (
    <span className="cite">
      [
      {refs.map((r, i) => {
        const n = Number(r);
        const clickable = onCite && Number.isInteger(n) && sourceLabel?.(n);
        return (
          <span key={i}>
            {i > 0 && ", "}
            {clickable ? (
              <button type="button" className="cite-link" title={`Open ${sourceLabel(n)}`} onClick={() => onCite(n)}>
                {r}
              </button>
            ) : (
              <span title={r.startsWith("S") ? "From the paper's summary" : undefined}>{r}</span>
            )}
          </span>
        );
      })}
      ]
    </span>
  );
}

function inline(text, opts, keyPrefix) {
  const out = [];
  let last = 0;
  let m;
  const re = new RegExp(INLINE_SRC, "g");
  while ((m = re.exec(text))) {
    if (m.index > last) out.push(text.slice(last, m.index));
    const t = m[0];
    const key = `${keyPrefix}-${m.index}`;
    if (t.startsWith("**")) out.push(<strong key={key}>{inline(t.slice(2, -2), opts, key)}</strong>);
    else if (t.startsWith("`")) out.push(<code key={key}>{t.slice(1, -1)}</code>);
    else if (t.startsWith("[")) out.push(<Citation key={key} text={t} {...opts} />);
    else out.push(<em key={key}>{t.slice(1, -1)}</em>);
    last = m.index + t.length;
  }
  if (last < text.length) out.push(text.slice(last));
  return out;
}

// Gemini sometimes puts a list on one line: "include: * **A:** x * **B:** y".
// Split such inline bullets onto their own lines before parsing.
function normalise(text) {
  return (text || "")
    .replace(/\r\n/g, "\n")
    .replace(/([.:;!?)])\s+\*\s+(?=\*\*|[A-Z])/g, "$1\n* ");
}

export default function Markdown({ text, onCite, sourceLabel, className = "" }) {
  const opts = { onCite, sourceLabel };
  const lines = normalise(text).split("\n");
  const blocks = [];
  let para = [];
  let list = null; // {ordered, items: []}

  const flushPara = () => {
    if (para.length) blocks.push({ type: "p", text: para.join(" ") });
    para = [];
  };
  const flushList = () => {
    if (list) blocks.push({ type: "list", ...list });
    list = null;
  };

  for (const raw of lines) {
    const line = raw.trim();
    const bullet = line.match(/^[-*•]\s+(.*)$/);
    const numbered = line.match(/^\d+[.)]\s+(.*)$/);
    const heading = line.match(/^#{1,4}\s+(.*)$/);
    if (!line) {
      flushPara();
      flushList();
    } else if (bullet || numbered) {
      flushPara();
      const ordered = !!numbered;
      if (!list || list.ordered !== ordered) {
        flushList();
        list = { ordered, items: [] };
      }
      list.items.push((bullet || numbered)[1]);
    } else if (heading) {
      flushPara();
      flushList();
      blocks.push({ type: "h", text: heading[1] });
    } else {
      flushList();
      para.push(line);
    }
  }
  flushPara();
  flushList();

  return (
    <div className={`md ${className}`}>
      {blocks.map((b, i) => {
        if (b.type === "h") return <p key={i} className="md-h"><strong>{inline(b.text, opts, i)}</strong></p>;
        if (b.type === "p") return <p key={i}>{inline(b.text, opts, i)}</p>;
        const Tag = b.ordered ? "ol" : "ul";
        return (
          <Tag key={i}>
            {b.items.map((item, j) => <li key={j}>{inline(item, opts, `${i}-${j}`)}</li>)}
          </Tag>
        );
      })}
    </div>
  );
}

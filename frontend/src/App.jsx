import { useEffect, useState } from "react";
import { api } from "./api.js";
import Login from "./components/Login.jsx";
import UploadForm from "./components/UploadForm.jsx";
import PaperList from "./components/PaperList.jsx";
import ChatBox from "./components/ChatBox.jsx";
import Groups from "./components/Groups.jsx";
import ProfilePanel from "./components/ProfilePanel.jsx";

export default function App() {
  const [loggedIn, setLoggedIn] = useState(api.isAuthenticated());
  const [username, setUsername] = useState(api.username());
  const [tab, setTab] = useState("library"); // "library" | "groups"
  const [refreshSignal, setRefreshSignal] = useState(0);
  const [notice, setNotice] = useState("");
  const [papers, setPapers] = useState([]); // for the chat's "Ask about" list
  const [scope, setScope] = useState(""); // "" = all my papers, else a paper id
  const [showProfile, setShowProfile] = useState(false);
  const readyPapers = papers.filter((p) => p.status === "ready");

  // api.js fires this when the login can't be renewed (e.g. duplicated tab).
  useEffect(() => {
    const onExpired = () => {
      setLoggedIn(false);
      setNotice(
        "Your session expired. This happens if you duplicate a tab or stay logged in for more than 7 days. Please log in again."
      );
    };
    window.addEventListener("pm:session-expired", onExpired);
    return () => window.removeEventListener("pm:session-expired", onExpired);
  }, []);

  function handleLoggedIn(name) {
    setUsername(name);
    setNotice("");
    setLoggedIn(true);
  }

  function handleLogout() {
    api.logout();
    setLoggedIn(false);
  }

  if (!loggedIn) {
    return (
      <div className="app-shell centered">
        <h1>PaperMind</h1>
        {notice && <p className="error notice">{notice}</p>}
        <Login onLoggedIn={handleLoggedIn} />
      </div>
    );
  }

  return (
    <div className="app-shell">
      <header className="app-header">
        <h1>PaperMind</h1>
        <nav className="tabs">
          <button className={tab === "library" ? "tab active" : "tab"} onClick={() => setTab("library")}>
            My library
          </button>
          <button className={tab === "groups" ? "tab active" : "tab"} onClick={() => setTab("groups")}>
            Research groups
          </button>
        </nav>
        <div>
          {username && <span className="muted">Signed in as {username}</span>}
          <button className="link-button" onClick={() => setShowProfile(true)}>
            Profile
          </button>
          <button className="link-button" onClick={handleLogout}>
            Log out
          </button>
        </div>
      </header>

      {/* Both tabs stay mounted and are only hidden, so switching tabs never
          throws away a chat or an answer that is still loading. */}
      <main className="app-main" hidden={tab !== "library"}>
        <section className="column">
          <UploadForm onUploaded={() => setRefreshSignal((n) => n + 1)} />
          <PaperList
            refreshSignal={refreshSignal}
            onPapersChange={setPapers}
            onAsk={(p) => setScope(String(p.id))}
          />
        </section>
        <section className="column">
          <ChatBox
            title="Ask your library"
            hint="Ask about one paper or all of them. Only your own papers are searched, and every answer cites the pages it used."
            ask={(q, ids) => api.askQuestion(q, ids)}
            loadHistory={() => api.libraryHistory()}
            openSource={(s) => api.openPaperFile(s.paper_id, s.page_no)}
            scopeOptions={readyPapers}
            scope={scope}
            onScopeChange={setScope}
          />
        </section>
      </main>
      {showProfile && <ProfilePanel onClose={() => setShowProfile(false)} />}
      <div hidden={tab !== "groups"}>
        <Groups me={username} />
      </div>
    </div>
  );
}

import React, { useEffect, useState } from "react";
import { createRoot } from "react-dom/client";
import TransferQa from "./TransferQa";
import "./styles.css";
import { api } from "./api";

function Workspace() {
  const [canReview, setCanReview] = useState(false);
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [version, setVersion] = useState(0);
  useEffect(() => {
    api<{ can_review: boolean }>("/api/v1/auth/me")
      .then(user => setCanReview(user.can_review)).catch(() => setCanReview(false));
  }, [version]);
  return <main style={{ padding: "24px", maxWidth: 1400, margin: "auto" }}>
    <p role="status"><strong>Transfer QA · Development workspace</strong> · Actual call records. Generated summaries and grades do not change saved decisions.</p>
    {!canReview && <form className="transfer-search" onSubmit={async event => {
      event.preventDefault(); setBusy(true); setError("");
      try {
        await api("/api/v1/auth/login", { method: "POST", body: JSON.stringify({ username, password }) });
        setPassword(""); setVersion(value => value + 1);
      } catch (reason) { setError(reason instanceof Error ? reason.message : "Sign in failed."); }
      finally { setBusy(false); }
    }}>
      <label>QA username<input autoComplete="username" value={username} onChange={event => setUsername(event.target.value)} required /></label>
      <label>QA password<input type="password" autoComplete="current-password" value={password} onChange={event => setPassword(event.target.value)} required /></label>
      <button disabled={busy}>{busy ? "Signing in…" : "Sign in"}</button>
    </form>}
    {error && <p role="alert">{error}</p>}
    <TransferQa canReview={canReview} key={version} showReport={false} />
  </main>;
}

createRoot(document.getElementById("root")!).render(<React.StrictMode>
  <Workspace />
</React.StrictMode>);

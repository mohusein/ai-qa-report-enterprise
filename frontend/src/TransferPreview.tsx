import React, { useEffect, useState } from "react";
import { createRoot } from "react-dom/client";
import TransferQa from "./TransferQa";
import PageTooltips from "./PageTooltips";
import "./styles.css";
import { api } from "./api";

function Workspace() {
  const [canReview, setCanReview] = useState(false);
  useEffect(() => {
    api<{ can_review: boolean }>("/api/v1/auth/me")
      .then(user => setCanReview(user.can_review)).catch(() => setCanReview(false));
  }, []);
  return <main style={{ padding: "24px", maxWidth: 1400, margin: "auto" }}>
    <p role="status"><strong>Transfer QA · Development workspace</strong> · Actual call records. Generated summaries and grades do not change saved decisions.</p>
    <TransferQa canReview={canReview} showReport={false} />
  </main>;
}

createRoot(document.getElementById("root")!).render(<React.StrictMode>
  <PageTooltips />
  <Workspace />
</React.StrictMode>);

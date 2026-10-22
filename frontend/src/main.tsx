import React from "react";
import ReactDOM from "react-dom/client";
import App from "./App";
import PageTooltips from "./PageTooltips";
import "./styles.css";
import "./review.css";
import "./oct14-historical.css";
import "./oct14-compatibility.css";

ReactDOM.createRoot(document.getElementById("root")!).render(
  <React.StrictMode><PageTooltips /><App /></React.StrictMode>,
);

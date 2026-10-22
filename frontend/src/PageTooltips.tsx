import { useEffect } from "react";
import { installTooltips } from "./tooltipController";
import "./pageTooltips.css";

export default function PageTooltips() {
  useEffect(() => installTooltips(), []);
  return null;
}

import { tooltipText } from "./tooltipHelp";

const selector = "[data-help],button,input,select,textarea,a[href],summary,[role='tab']";
let sequence = 0;

export function tooltipPosition(anchor: DOMRect, width: number, height: number, viewportWidth: number, viewportHeight: number) {
  const margin = 12;
  const left = Math.max(margin, Math.min(anchor.left + anchor.width / 2 - width / 2, viewportWidth - width - margin));
  const below = anchor.bottom + 8;
  const top = below + height <= viewportHeight - margin ? below : Math.max(margin, Math.min(anchor.top - height - 8, viewportHeight - height - margin));
  return { left, top };
}

/** One delegated layer also covers controls loaded after navigation or a fetch. */
export function installTooltips(doc: Document = document) {
  const view = doc.defaultView!;
  const popup = doc.createElement("div");
  popup.id = `page-help-${++sequence}`;
  popup.className = "page-help-tooltip";
  popup.setAttribute("role", "tooltip");
  popup.hidden = true;
  doc.body.appendChild(popup);
  let owner: HTMLElement | null = null;
  let title: string | null = null;
  let dismissed = false;
  let ownerText = "";
  let timer: number | undefined;

  const cancelTimer = () => { if (timer !== undefined) view.clearTimeout(timer); timer = undefined; };
  const hide = () => {
    popup.hidden = true;
    if (owner) {
      const descriptions = (owner.getAttribute("aria-describedby") || "").split(/\s+/).filter(id => id && id !== popup.id);
      if (descriptions.length) owner.setAttribute("aria-describedby", descriptions.join(" "));
      else owner.removeAttribute("aria-describedby");
    }
  };
  const end = () => {
    cancelTimer(); hide();
    if (owner && title !== null) owner.setAttribute("title", title);
    owner = null; title = null; ownerText = ""; dismissed = false;
  };
  const dismiss = () => { cancelTimer(); hide(); dismissed = true; };
  const show = (target: HTMLElement, immediate: boolean) => {
    if (target === owner) {
      cancelTimer();
      if (dismissed || !popup.hidden) return;
    }
    const text = target === owner ? ownerText : tooltipText(target);
    if (!text) { end(); return; }
    if (target !== owner) {
      end(); owner = target; ownerText = text;
      title = target.getAttribute("title");
      if (title !== null) target.removeAttribute("title");
    }
    cancelTimer();
    const reveal = () => {
      timer = undefined;
      if (owner !== target || dismissed || !target.isConnected) return;
      popup.textContent = text;
      popup.hidden = false;
      const size = popup.getBoundingClientRect();
      const position = tooltipPosition(target.getBoundingClientRect(), size.width, size.height, view.innerWidth, view.innerHeight);
      popup.style.left = `${position.left}px`; popup.style.top = `${position.top}px`;
      const descriptions = (target.getAttribute("aria-describedby") || "").split(/\s+/).filter(Boolean);
      if (!descriptions.includes(popup.id)) descriptions.push(popup.id);
      target.setAttribute("aria-describedby", descriptions.join(" "));
    };
    if (immediate) reveal(); else timer = view.setTimeout(reveal, 350);
  };
  const control = (target: EventTarget | null) => target instanceof view.Element ? target.closest<HTMLElement>(selector) : null;
  const pointerOver = (event: Event) => {
    const target = event.target as HTMLElement;
    if (popup.contains(target)) { cancelTimer(); return; }
    const next = control(target);
    if (next) show(next, false);
  };
  const pointerOut = (event: Event) => {
    const next = (event as PointerEvent).relatedTarget as Node | null;
    if (next && (owner?.contains(next) || popup.contains(next))) return;
    cancelTimer(); timer = view.setTimeout(end, 150);
  };
  const focusIn = (event: Event) => { const next = control(event.target); if (next) show(next, true); else end(); };
  const focusOut = (event: Event) => {
    if (owner?.contains((event as FocusEvent).relatedTarget as Node | null)) return;
    end();
  };
  const keyDown = (event: Event) => { if ((event as KeyboardEvent).key === "Escape") dismiss(); };
  const click = () => dismiss();
  const scroll = (event: Event) => { if (!popup.contains(event.target as Node)) dismiss(); };
  doc.addEventListener("pointerover", pointerOver);
  doc.addEventListener("pointerout", pointerOut);
  doc.addEventListener("focusin", focusIn);
  doc.addEventListener("focusout", focusOut);
  doc.addEventListener("keydown", keyDown);
  doc.addEventListener("click", click, true);
  doc.addEventListener("scroll", scroll, true);
  view.addEventListener("resize", dismiss);
  const observer = new view.MutationObserver(() => { if (owner && !owner.isConnected) end(); });
  observer.observe(doc.body, { childList: true, subtree: true });
  return () => {
    end(); observer.disconnect(); popup.remove();
    doc.removeEventListener("pointerover", pointerOver);
    doc.removeEventListener("pointerout", pointerOut);
    doc.removeEventListener("focusin", focusIn);
    doc.removeEventListener("focusout", focusOut);
    doc.removeEventListener("keydown", keyDown);
    doc.removeEventListener("click", click, true);
    doc.removeEventListener("scroll", scroll, true);
    view.removeEventListener("resize", dismiss);
  };
}

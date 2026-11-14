// Drawer and dialog primitives: focus moves in on open, Escape closes, focus returns to the opener on close,
// and Tab stays inside while open.

import { type ReactNode, type RefObject, useEffect, useRef } from "react";

function useModal(
  onClose: () => void,
  initialFocus: RefObject<HTMLElement | null>,
  container: RefObject<HTMLElement | null>,
) {
  const closeRef = useRef(onClose);
  useEffect(() => {
    closeRef.current = onClose;
  }, [onClose]);
  useEffect(() => {
    const opener = document.activeElement as HTMLElement | null;
    initialFocus.current?.focus();
    function onKey(event: KeyboardEvent) {
      if (event.key === "Escape") {
        event.preventDefault();
        closeRef.current();
        return;
      }
      if (event.key !== "Tab" || !container.current) return;
      const focusable = container.current.querySelectorAll<HTMLElement>(
        'button:not([disabled]), [href], input:not([disabled]), select, textarea, [tabindex]:not([tabindex="-1"])',
      );
      const first = focusable[0];
      const last = focusable[focusable.length - 1];
      if (!first || !last) return;
      if (event.shiftKey && document.activeElement === first) {
        event.preventDefault();
        last.focus();
      } else if (!event.shiftKey && document.activeElement === last) {
        event.preventDefault();
        first.focus();
      }
    }
    document.addEventListener("keydown", onKey);
    return () => {
      document.removeEventListener("keydown", onKey);
      opener?.focus();
    };
  }, [initialFocus, container]);
}

export function Drawer({
  title,
  closeLabel,
  onClose,
  children,
}: {
  title: string;
  closeLabel: string;
  onClose: () => void;
  children: ReactNode;
}) {
  const closeRef = useRef<HTMLButtonElement>(null);
  const panelRef = useRef<HTMLElement>(null);
  useModal(onClose, closeRef, panelRef);
  return (
    <>
      <div className="scrim" onClick={onClose} aria-hidden="true" />
      <aside className="drawer" role="dialog" aria-modal="true" aria-labelledby="drawer-title" ref={panelRef}>
        <div className="drawer-head">
          <h2 id="drawer-title" className="h3" style={{ fontSize: "var(--step-2)" }}>
            {title}
          </h2>
          <button type="button" className="btn secondary" onClick={onClose} ref={closeRef}>
            {closeLabel}
          </button>
        </div>
        <div className="drawer-body">{children}</div>
      </aside>
    </>
  );
}

export function Dialog({
  title,
  onClose,
  children,
  actions,
}: {
  title: string;
  onClose: () => void;
  children: ReactNode;
  actions: (initialFocus: RefObject<HTMLButtonElement | null>) => ReactNode;
}) {
  const focusRef = useRef<HTMLButtonElement>(null);
  const cardRef = useRef<HTMLDivElement>(null);
  useModal(onClose, focusRef, cardRef);
  return (
    <>
      <div className="scrim" onClick={onClose} aria-hidden="true" />
      <div className="dialog">
        <div className="dialog-card" role="alertdialog" aria-modal="true" aria-labelledby="dialog-title" ref={cardRef}>
          <h2 id="dialog-title">{title}</h2>
          {children}
          <div className="dialog-actions">{actions(focusRef)}</div>
        </div>
      </div>
    </>
  );
}

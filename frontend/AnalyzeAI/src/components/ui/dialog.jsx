import React, { useEffect, useId, useRef } from "react";
import Button from "./button";

/**
 * Asks before something that cannot be undone. The native <dialog> keeps focus
 * inside, closes on Escape and returns focus to the control that opened it.
 */
export default function ConfirmDialog({ open, title, children, confirmLabel, onConfirm, onClose }) {
  const ref = useRef(null);
  const titleId = useId();

  useEffect(() => {
    const dialog = ref.current;
    if (open && !dialog.open) dialog.showModal();
    if (!open && dialog.open) dialog.close();
  }, [open]);

  return (
    <dialog
      ref={ref}
      aria-labelledby={titleId}
      onClose={onClose}
      onClick={(e) => e.target === ref.current && onClose()}
      className="m-auto w-[min(28rem,calc(100vw-2rem))] rounded-panel border border-line-strong bg-surface p-0 text-ink backdrop:bg-black/60"
    >
      <div className="p-6">
        <h2 id={titleId} className="text-lg font-semibold">{title}</h2>
        <div className="mt-2 text-sm text-ink-secondary [overflow-wrap:anywhere]">{children}</div>
        <div className="mt-6 flex justify-end gap-3">
          <Button variant="secondary" onClick={onClose}>Cancel</Button>
          <Button variant="danger" onClick={() => { onConfirm(); onClose(); }}>{confirmLabel}</Button>
        </div>
      </div>
    </dialog>
  );
}

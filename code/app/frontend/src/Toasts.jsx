import React, { useCallback, useEffect, useRef, useState } from 'react';
import { Check, Info, X } from 'lucide-react';
import { Link } from 'react-router-dom';
import './toasts.css';

const DISPLAY_MS = 5500;
const MAX_TOASTS = 3;

export function useToasts() {
  const [toasts, setToasts] = useState([]);
  const [announcement, setAnnouncement] = useState(null);
  const sequence = useRef(0);

  const notify = useCallback((title, options = {}) => {
    const toast = { id: ++sequence.current, title, ...options };
    setToasts((current) => [...current.slice(-(MAX_TOASTS - 1)), toast]);
    setAnnouncement(toast);
  }, []);

  const dismiss = useCallback((id) => {
    setToasts((current) => current.filter((toast) => toast.id !== id));
  }, []);

  return { notify, dismiss, toasts, announcement };
}

function Toast({ toast, dismiss }) {
  const [hovered, setHovered] = useState(false);
  const [focused, setFocused] = useState(false);

  useEffect(() => {
    if (hovered || focused) return;
    const timer = setTimeout(() => dismiss(toast.id), DISPLAY_MS);
    return () => clearTimeout(timer);
  }, [hovered, focused, dismiss, toast.id]);

  return <li className="shop-toast"
    onMouseEnter={() => setHovered(true)} onMouseLeave={() => setHovered(false)}
    onFocus={() => setFocused(true)} onBlur={(event) => {
      if (!event.currentTarget.contains(event.relatedTarget)) setFocused(false);
    }}>
    <span className="shop-toast-mark" aria-hidden="true">
      {toast.informational ? <Info size={17} /> : <Check size={18} />}
    </span>
    <div className="shop-toast-content">
      <strong>{toast.title}</strong>
      {toast.detail && <p>{toast.detail}</p>}
      {toast.action && <Link className="shop-toast-link" to={toast.action.to} onClick={() => dismiss(toast.id)}>
        {toast.action.label}
      </Link>}
    </div>
    <button className="icon-button shop-toast-close" type="button"
      aria-label={`Dismiss notification: ${toast.title}`} onClick={() => dismiss(toast.id)}>
      <X size={17} />
    </button>
  </li>;
}

export function Toasts({ toasts, announcement, dismiss }) {
  return <>
    <div className="shop-toast-announcement" role="status" aria-live="polite" aria-atomic="true">
      {announcement && <span key={announcement.id}>{announcement.title}{announcement.detail ? `. ${announcement.detail}` : ''}</span>}
    </div>
    {toasts.length > 0 && <ol className="shop-toast-stack" aria-label="Shopping notifications">
      {toasts.map((toast) => <Toast key={toast.id} toast={toast} dismiss={dismiss} />)}
    </ol>}
  </>;
}

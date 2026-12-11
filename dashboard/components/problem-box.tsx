"use client";

/*  "Report a problem" — a small button at the bottom-right of every signed-in page (2026-12-12, his ask). It opens a
 *  panel: what kind (Problem · Suggestion · Other), what happened, and up to three screenshots (add, drop or paste).
 *  The page it was opened on goes with it. A user with no name on their account is asked once; it is saved to their
 *  profile. The draft survives closing the panel, a reload, and a session that ended: it is kept in this browser
 *  (localStorage) until it is sent, and after signing in again the box reopens with it. lib/reports.ts; the API is
 *  jobhunter/accounts/report_routes.py. */

import Link from "next/link";
import { usePathname } from "next/navigation";
import { useCallback, useEffect, useRef, useState } from "react";
import { Check, ImagePlus, MessageSquareWarning, X } from "lucide-react";
import { ApiError, useApi } from "@/lib/api";
import { loginHref, useMe } from "@/lib/auth";
import { KINDS, MAX_IMAGES, sendReport, shrink, type Profile, type ReportKind } from "@/lib/reports";
import { Button, Input, Textarea } from "@/components/ui/primitives";
import { cn } from "@/lib/utils";

const DRAFT = "zonuly:report-draft";
const RESUME = "zonuly:report-resume";
type Draft = { kind: ReportKind; message: string; name: string; images: string[] };

function readDraft(): Draft | null {
  if (typeof window === "undefined") return null;
  try {
    const d = JSON.parse(window.localStorage.getItem(DRAFT) ?? "null") as Draft | null;
    return d && typeof d.message === "string" ? d : null;
  } catch {
    return null;
  }
}

function keepDraft(d: Draft) {
  try {
    if (!d.message.trim() && !d.images.length) window.localStorage.removeItem(DRAFT);
    else window.localStorage.setItem(DRAFT, JSON.stringify(d));
  } catch {
    try {                                          // over the browser's quota: keep the words at least
      window.localStorage.setItem(DRAFT, JSON.stringify({ ...d, images: [] }));
    } catch {
      /* nothing more to do */
    }
  }
}

export function ProblemBox() {
  const { data: me } = useMe();
  const pathname = usePathname();
  const [draft] = useState(readDraft);
  const [open, setOpen] = useState(false);
  const [kind, setKind] = useState<ReportKind>(draft?.kind ?? "problem");
  const [message, setMessage] = useState(draft?.message ?? "");
  const [name, setName] = useState(draft?.name ?? "");
  const [images, setImages] = useState<string[]>(draft?.images ?? []);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [expired, setExpired] = useState(false);
  const [sent, setSent] = useState(false);
  const fileInput = useRef<HTMLInputElement>(null);
  const panel = useRef<HTMLDivElement>(null);

  // the draft is kept in this browser until it is sent
  useEffect(() => {
    if (typeof window !== "undefined") keepDraft({ kind, message, name, images });
  }, [kind, message, name, images]);

  // back from signing in again after a session ended mid-report: reopen with the draft
  useEffect(() => {
    if (!me?.user || typeof window === "undefined" || !window.localStorage.getItem(RESUME)) return;
    window.localStorage.removeItem(RESUME);
    const t = window.setTimeout(() => setOpen(true), 0);
    return () => window.clearTimeout(t);
  }, [me?.user]);

  const signedIn = Boolean(me?.user);
  const canReport = signedIn || me?.auth_required === false;      // a laptop with no sign-in: the one local user
  const { data: profile } = useApi<Profile>(open && signedIn ? "/api/auth/profile" : null);
  const needsName = signedIn && profile !== null && profile !== undefined && !profile.name;

  const add = useCallback(async (files: Iterable<Blob>) => {
    setError(null);
    const list = Array.from(files).filter((f) => f.type.startsWith("image/"));
    if (!list.length) return;
    const room = MAX_IMAGES - images.length;
    if (room <= 0) {
      setError(`At most ${MAX_IMAGES} screenshots.`);
      return;
    }
    try {
      const shrunk = await Promise.all(list.slice(0, room).map(shrink));
      setImages((prev) => [...prev, ...shrunk].slice(0, MAX_IMAGES));
      if (list.length > room) setError(`Only the first ${room} added: at most ${MAX_IMAGES} screenshots.`);
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    }
  }, [images.length]);

  // paste a screenshot straight from the clipboard while the panel is open
  useEffect(() => {
    if (!open) return;
    const onPaste = (e: ClipboardEvent) => {
      const files = Array.from(e.clipboardData?.files ?? []).filter((f) => f.type.startsWith("image/"));
      if (files.length) {
        e.preventDefault();
        void add(files);
      }
    };
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") setOpen(false);
    };
    window.addEventListener("paste", onPaste);
    window.addEventListener("keydown", onKey);
    return () => {
      window.removeEventListener("paste", onPaste);
      window.removeEventListener("keydown", onKey);
    };
  }, [open, add]);

  if (!canReport) return null;

  async function submit() {
    setError(null);
    if (message.trim().length < 3) {
      setError("Tell us in a few words what happened.");
      return;
    }
    if (needsName && !name.trim()) {
      setError("Add your name, so we know who to reply to.");
      return;
    }
    setBusy(true);
    try {
      await sendReport({
        kind, message: message.trim(), images,
        page: pathname + (typeof window !== "undefined" ? window.location.search : ""),
        ...(needsName ? { name: name.trim() } : {}),
      });
      setSent(true);
      setMessage("");
      setImages([]);
      setKind("problem");
    } catch (e) {
      if (e instanceof ApiError && e.status === 401) {
        window.localStorage.setItem(RESUME, "1");
        setExpired(true);
      } else {
        setError(e instanceof Error ? e.message : String(e));
      }
    } finally {
      setBusy(false);
    }
  }

  const placeholder = KINDS.find((k) => k.value === kind)?.placeholder;

  return (
    <div className="fixed bottom-4 right-4 z-40 flex flex-col items-end gap-2 print:hidden">
      {open ? (
        <div
          ref={panel}
          role="dialog"
          aria-label="Report a problem"
          className="w-[min(360px,calc(100vw-2rem))] rounded-sm border border-line-strong bg-surface shadow-lg"
          onDragOver={(e) => e.preventDefault()}
          onDrop={(e) => {
            e.preventDefault();
            void add(e.dataTransfer.files);
          }}
        >
          <div className="flex items-center justify-between border-b border-line px-4 py-2.5">
            <div className="text-[13px] font-medium text-ink">Report a problem</div>
            <button type="button" aria-label="Close" onClick={() => setOpen(false)} className="text-ink-3 hover:text-ink">
              <X size={15} />
            </button>
          </div>

          {sent ? (
            <div className="space-y-3 px-4 py-5 text-[13px] leading-relaxed text-ink-2">
              <div className="flex items-center gap-2 font-medium text-ink">
                <Check size={15} /> Thanks, we&rsquo;ve got it.
              </div>
              <p>We&rsquo;ll look at it soon and email you when it&rsquo;s resolved. You can follow it under{" "}
                <Link href="/profile" className="underline underline-offset-2" onClick={() => setOpen(false)}>Profile</Link>.
              </p>
              <Button size="sm" variant="quiet" onClick={() => setSent(false)}>Report something else</Button>
            </div>
          ) : (
            <div className="space-y-3 px-4 py-3.5">
              <div className="flex gap-1.5" role="radiogroup" aria-label="Kind">
                {KINDS.map((k) => (
                  <button
                    key={k.value}
                    type="button"
                    role="radio"
                    aria-checked={kind === k.value}
                    onClick={() => setKind(k.value)}
                    className={cn(
                      "rounded-full border px-2.5 py-1 text-[12px] transition-colors",
                      kind === k.value ? "border-ink bg-ink text-on-ink" : "border-line text-ink-2 hover:border-line-strong",
                    )}
                  >
                    {k.label}
                  </button>
                ))}
              </div>

              {needsName ? (
                <Input value={name} onChange={(e) => setName(e.target.value)} placeholder="Your name" maxLength={80}
                  className="h-8 text-[13px]" />
              ) : null}

              <Textarea
                autoFocus
                rows={4}
                maxLength={2000}
                value={message}
                onChange={(e) => setMessage(e.target.value)}
                placeholder={placeholder}
                className="text-[13px]"
              />

              <div className="flex flex-wrap items-center gap-2">
                {images.map((src, i) => (
                  <div key={i} className="group relative h-14 w-20 overflow-hidden rounded-sm border border-line">
                    {/* eslint-disable-next-line @next/next/no-img-element -- a local data URL, not a remote image */}
                    <img src={src} alt={`Screenshot ${i + 1}`} className="h-full w-full object-cover" />
                    <button
                      type="button"
                      aria-label={`Remove screenshot ${i + 1}`}
                      onClick={() => setImages((prev) => prev.filter((_, j) => j !== i))}
                      className="absolute right-0.5 top-0.5 rounded-sm bg-surface/90 p-0.5 text-ink-2 hover:text-ink"
                    >
                      <X size={11} />
                    </button>
                  </div>
                ))}
                {images.length < MAX_IMAGES ? (
                  <button
                    type="button"
                    onClick={() => fileInput.current?.click()}
                    className="flex h-14 items-center gap-1.5 rounded-sm border border-dashed border-line-strong px-3 text-[12px] text-ink-2 hover:text-ink"
                  >
                    <ImagePlus size={14} /> Screenshot
                  </button>
                ) : null}
                <input
                  ref={fileInput}
                  type="file"
                  accept="image/png,image/jpeg,image/webp,image/gif"
                  multiple
                  hidden
                  onChange={(e) => {
                    if (e.target.files) void add(e.target.files);
                    e.target.value = "";
                  }}
                />
              </div>
              <div className="text-[11px] text-ink-3">You can also paste a screenshot (⌘V / Ctrl+V) or drop it here.</div>

              {error ? <div role="alert" className="text-[12px] text-ink">{error}</div> : null}
              {expired ? (
                <div role="alert" className="text-[12px] leading-relaxed text-ink">
                  Your sign-in has expired. Your report is saved here —{" "}
                  <a href={loginHref()} className="underline underline-offset-2">sign in again</a> and it will be waiting.
                </div>
              ) : null}

              <div className="flex items-center justify-between gap-2 pt-1">
                <span className="text-[11px] text-ink-3">We&rsquo;ll email you when it&rsquo;s resolved.</span>
                <Button size="sm" variant="primary" disabled={busy} onClick={() => void submit()}>
                  {busy ? "Sending…" : "Send"}
                </Button>
              </div>
            </div>
          )}
        </div>
      ) : null}

      <button
        type="button"
        onClick={() => {
          setOpen((v) => !v);
          setError(null);
        }}
        aria-expanded={open}
        className="flex items-center gap-1.5 rounded-full border border-line-strong bg-surface px-3 py-2 text-[12px] text-ink-2 shadow-sm transition-colors hover:text-ink"
      >
        <MessageSquareWarning size={14} /> Report a problem
      </button>
    </div>
  );
}

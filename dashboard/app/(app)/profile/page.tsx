"use client";

/*  Profile (2026-12-12, with the problem box): a round picture the user can add (click it) and their name — no email
 *  address on the page, his ask — then their own reports with where each stands: Received → We're working on it →
 *  Resolved. */

import { useRef, useState } from "react";
import { Camera } from "lucide-react";
import { useApi } from "@/lib/api";
import { useMe } from "@/lib/auth";
import { imageUrl, saveAvatar, saveName, shrink, type Profile, type Report } from "@/lib/reports";
import { Avatar } from "@/components/avatar";
import { relTime } from "@/lib/utils";
import { PageHead } from "@/components/shell";
import { Badge, Button, Empty, ErrorNote, Input, Loading, Panel, PanelHead } from "@/components/ui/primitives";

export default function ProfilePage() {
  const { data: me } = useMe();
  const signedIn = Boolean(me?.user);
  const profile = useApi<Profile>(signedIn ? "/api/auth/profile" : null);
  const mine = useApi<{ reports: Report[] }>(me ? "/api/reports/mine" : null);

  return (
    <div className="max-w-3xl">
      <PageHead title="Profile" description="Your picture and name, and the problems you've reported." />
      {signedIn ? <Account profile={profile.data} error={profile.error} reload={profile.reload} /> : (
        <Panel className="mb-5 px-4 py-4 text-sm text-ink-3">No sign-in on this machine: there is no account to show.</Panel>
      )}
      <Panel>
        <PanelHead title="My reports" />
        {mine.error ? <ErrorNote message={mine.error} onRetry={() => void mine.reload()} />
          : mine.loading && !mine.data ? <Loading rows={3} />
          : !mine.data?.reports.length ? (
            <Empty title="No reports yet" hint="Use Report a problem in the menu, or the button at the bottom-right of any page." />
          ) : (
            <ul className="divide-y divide-line">
              {mine.data.reports.map((r) => <MyReport key={r.id} r={r} />)}
            </ul>
          )}
      </Panel>
    </div>
  );
}

function Account({ profile, error, reload }: { profile: Profile | null; error: string | null; reload: () => Promise<void> }) {
  if (error) return <Panel className="mb-5"><ErrorNote message={error} onRetry={() => void reload()} /></Panel>;
  if (!profile) return <Panel className="mb-5"><Loading rows={3} /></Panel>;
  return <AccountForm key={profile.email} profile={profile} />;
}

function AccountForm({ profile }: { profile: Profile }) {
  const [name, setName] = useState(profile.name ?? "");
  const [savedName, setSavedName] = useState(profile.name ?? "");
  const [shown, setShown] = useState<Profile>(profile);
  const [saving, setSaving] = useState(false);
  const [uploading, setUploading] = useState(false);
  const [note, setNote] = useState<string | null>(null);
  const picker = useRef<HTMLInputElement>(null);

  async function save() {
    setSaving(true);
    setNote(null);
    try {
      const p = await saveName(name);
      setSavedName(p.name ?? "");
      setName(p.name ?? "");
      setShown(p);
      setNote("Saved.");
    } catch (e) {
      setNote(e instanceof Error ? e.message : String(e));
    } finally {
      setSaving(false);
    }
  }

  async function pick(file: File | undefined) {
    if (!file) return;
    setUploading(true);
    setNote(null);
    try {
      const p = await saveAvatar(await shrink(file, 256));
      setShown(p);
      setNote("Picture saved.");
    } catch (e) {
      setNote(e instanceof Error ? e.message : String(e));
    } finally {
      setUploading(false);
    }
  }

  return (
    <Panel className="mb-5">
      <div className="flex flex-wrap items-center gap-5 px-5 py-5">
        <button
          type="button"
          onClick={() => picker.current?.click()}
          disabled={uploading}
          className="group relative rounded-full"
          aria-label={shown.avatar ? "Change your picture" : "Add a picture"}
          title={shown.avatar ? "Change your picture" : "Add a picture"}
        >
          <Avatar profile={shown} size={72} />
          <span className="absolute -bottom-0.5 -right-0.5 flex h-6 w-6 items-center justify-center rounded-full border border-line-strong bg-surface text-ink-2 group-hover:text-ink">
            <Camera size={12} />
          </span>
        </button>
        <input ref={picker} type="file" accept="image/png,image/jpeg,image/webp,image/gif" hidden
          onChange={(e) => {
            void pick(e.target.files?.[0]);
            e.target.value = "";
          }} />
        <div className="flex min-w-0 flex-1 flex-wrap items-center gap-2">
          <Input value={name} onChange={(e) => setName(e.target.value)} maxLength={80} placeholder="Your name"
            className="max-w-xs" aria-label="Your name" />
          <Button size="md" variant="quiet" disabled={saving || !name.trim() || name.trim() === savedName}
            onClick={() => void save()}>{saving ? "Saving…" : "Save"}</Button>
          {uploading ? <span className="text-[12px] text-ink-3">Saving picture…</span>
            : note ? <span className="text-[12px] text-ink-3">{note}</span> : null}
        </div>
      </div>
    </Panel>
  );
}

function MyReport({ r }: { r: Report }) {
  return (
    <li className="space-y-2 px-4 py-3.5">
      <div className="flex flex-wrap items-center gap-2 text-[12px] text-ink-3">
        <Badge>{r.kind_label}</Badge>
        <Badge className={r.status === "resolved" ? "border-ink text-ink" : undefined}>{r.status_text}</Badge>
        <span>{relTime(r.created_at)}</span>
        {r.page ? <span className="font-mono">{r.page}</span> : null}
      </div>
      <p className="whitespace-pre-wrap text-sm text-ink">{r.message}</p>
      {r.images ? (
        <div className="flex gap-2">
          {Array.from({ length: r.images }, (_, i) => (
            <a key={i} href={imageUrl(r.id, i)} target="_blank" rel="noreferrer"
              className="block h-14 w-20 overflow-hidden rounded-sm border border-line">
              {/* eslint-disable-next-line @next/next/no-img-element -- a private screenshot behind sign-in */}
              <img src={imageUrl(r.id, i)} alt={`Screenshot ${i + 1}`} className="h-full w-full object-cover" />
            </a>
          ))}
        </div>
      ) : null}
      {r.status === "resolved" && r.note ? (
        <p className="border-l-2 border-line-strong pl-3 text-[13px] text-ink-2">{r.note}</p>
      ) : null}
    </li>
  );
}

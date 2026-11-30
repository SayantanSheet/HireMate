"use client";
import { FileUp, FolderGit2, GraduationCap, Save, Sparkles, Upload, X } from "lucide-react";
import { useRef, useState, type DragEvent, type KeyboardEvent, type RefObject } from "react";
import { api, ApiError } from "@/lib/api";
import type { Profile, ProfileOut } from "@/lib/types";
import { useApi } from "@/lib/useApi";
import { timeAgo } from "@/components/status";
import {
  Badge, Button, Card, cx, ErrorBox, Field, Input, PageBody, PageHeader, Skeleton, SkeletonText, Spinner, Textarea, useToast,
} from "@/components/ui";

async function loadProfile(): Promise<ProfileOut | null> {
  try {
    return await api.getProfile();
  } catch (e) {
    if (e instanceof ApiError && e.status === 404) return null; // no resume yet = empty state
    throw e;
  }
}

export default function ResumePage() {
  const { data, setData, error, loading, reload } = useApi(loadProfile);
  const [uploading, setUploading] = useState(false);
  const [uploadError, setUploadError] = useState<string | null>(null);
  const fileInput = useRef<HTMLInputElement>(null);
  const toast = useToast();

  async function onUpload(file: File | undefined) {
    if (!file) return;
    setUploading(true);
    setUploadError(null);
    try {
      setData(await api.uploadResume(file));
      toast.success("Resume read", "Check the profile below and correct anything if needed.");
    } catch (e) {
      const msg = e instanceof Error ? e.message : String(e);
      setUploadError(msg);
      toast.error("Could not read the resume", msg);
    } finally {
      setUploading(false);
      if (fileInput.current) fileInput.current.value = "";   // allow choosing the same file again
    }
  }

  return (
    <>
      <PageHeader title="Resume"
        subtitle="The AI extracts only what your PDF says, and code removes anything it cannot find in it."
        actions={data && (
          <Button variant="secondary" loading={uploading} onClick={() => fileInput.current?.click()}>
            {!uploading && <Upload aria-hidden />}Upload new PDF
          </Button>
        )} />
      <PageBody className="pb-24">
        <UploadZone inputRef={fileInput} uploading={uploading} compact={!!data} onFile={(f) => void onUpload(f)} />
        {uploadError && <ErrorBox title="Upload failed" message={uploadError} />}
        {loading ? <ProfileSkeleton /> : error ? <ErrorBox message={error} onRetry={reload} />
          : !data ? null
          : <ProfileEditor key={data.updated_at ?? "p"} profile={data} onSaved={setData} />}
      </PageBody>
    </>
  );
}

function UploadZone({ inputRef, uploading, compact, onFile }: {
  inputRef: RefObject<HTMLInputElement | null>; uploading: boolean; compact: boolean; onFile: (f: File | undefined) => void;
}) {
  const [over, setOver] = useState(false);
  function onDrop(e: DragEvent<HTMLLabelElement>) {
    e.preventDefault();
    setOver(false);
    if (!uploading) onFile(e.dataTransfer.files?.[0]);
  }
  return (
    <label
      onDragOver={(e) => { e.preventDefault(); setOver(true); }} onDragLeave={() => setOver(false)} onDrop={onDrop}
      className={cx("flex cursor-pointer flex-col items-center justify-center gap-2 rounded-xl border-2 border-dashed text-center transition-colors",
        "focus-within:outline-2 focus-within:outline-offset-2 focus-within:outline-ring",
        over ? "border-accent bg-accent-soft" : "border-border bg-surface hover:border-accent/60",
        compact ? "px-6 py-5 sm:flex-row sm:gap-4 sm:text-left" : "px-6 py-12",
        uploading && "pointer-events-none opacity-70")}>
      <input ref={inputRef} type="file" accept="application/pdf" className="sr-only" disabled={uploading}
        onChange={(e) => onFile(e.target.files?.[0])} />
      <span className={cx("inline-flex shrink-0 items-center justify-center rounded-full bg-accent-soft text-accent-soft-fg", compact ? "h-10 w-10" : "h-12 w-12")}>
        {uploading ? <Spinner /> : <FileUp className="h-5 w-5" aria-hidden />}
      </span>
      <span className="min-w-0">
        <span className="block text-section text-fg">
          {uploading ? "Reading your resume... (10-20 seconds)" : compact ? "Replace your resume" : "Drop your resume here, or click to choose a file"}
        </span>
        <span className="mt-0.5 block text-caption text-fg-subtle">PDF only · max 5 MB · a text PDF (scanned images can&apos;t be read)</span>
      </span>
    </label>
  );
}

function ProfileEditor({ profile, onSaved }: { profile: ProfileOut; onSaved: (p: ProfileOut) => void }) {
  const initial: Profile = {
    name: profile.name, skills: profile.skills, experience: profile.experience,
    education: profile.education, projects: profile.projects,
  };
  const [p, setP] = useState<Profile>(initial);
  const [skills, setSkills] = useState<string[]>(profile.skills);
  const [newSkill, setNewSkill] = useState("");
  const [saving, setSaving] = useState(false);
  const [saveError, setSaveError] = useState<string | null>(null);
  const toast = useToast();

  const dirty = JSON.stringify({ ...p, skills }) !== JSON.stringify(initial);

  async function save() {
    setSaving(true);
    setSaveError(null);
    try {
      onSaved(await api.saveProfile({ ...p, skills: skills.map((s) => s.trim()).filter(Boolean) }));
      toast.success("Profile saved");
    } catch (e) {
      const msg = e instanceof Error ? e.message : String(e);
      setSaveError(msg);
      toast.error("Could not save", msg);
    } finally {
      setSaving(false);
    }
  }

  function discard() {
    setP(initial);
    setSkills(profile.skills);
    setNewSkill("");
  }

  function addSkill() {
    const parts = newSkill.split(",").map((s) => s.trim()).filter(Boolean);
    if (parts.length) setSkills((cur) => [...cur, ...parts.filter((x) => !cur.some((c) => c.toLowerCase() === x.toLowerCase()))]);
    setNewSkill("");
  }
  function onSkillKey(e: KeyboardEvent<HTMLInputElement>) {
    if (e.key === "Enter" || e.key === ",") { e.preventDefault(); addSkill(); }
    if (e.key === "Backspace" && !newSkill && skills.length) setSkills((cur) => cur.slice(0, -1));
  }
  const setExp = (i: number, patch: Partial<Profile["experience"][number]>) =>
    setP({ ...p, experience: p.experience.map((y, j) => (j === i ? { ...y, ...patch } : y)) });

  return (
    <>
      <div className="grid grid-cols-1 gap-6 lg:grid-cols-3">
        <div className="min-w-0 space-y-6 lg:col-span-2">
          <Card title="Basics" description={profile.updated_at ? `Last updated ${timeAgo(profile.updated_at)}` : undefined}>
            <Field label="Full name" htmlFor="name">
              <Input id="name" value={p.name ?? ""} onChange={(e) => setP({ ...p, name: e.target.value || null })} />
            </Field>
          </Card>

          <Card title="Skills" description="Only skills written in your resume. Press Enter or comma to add one.">
            <div className="flex flex-wrap gap-2 rounded-lg border border-border-input bg-surface p-2 focus-within:border-accent">
              {skills.map((s) => (
                <span key={s} className="inline-flex items-center gap-1 rounded-md bg-accent-soft py-1 pl-2.5 pr-1 text-body font-medium text-accent-soft-fg">
                  {s}
                  <button type="button" aria-label={`Remove ${s}`} onClick={() => setSkills(skills.filter((x) => x !== s))}
                    className="rounded p-0.5 hover:bg-accent/15"><X className="h-3.5 w-3.5" aria-hidden /></button>
                </span>
              ))}
              <input aria-label="Add a skill" value={newSkill} placeholder={skills.length ? "Add skill" : "e.g. Python"}
                onChange={(e) => setNewSkill(e.target.value)} onKeyDown={onSkillKey} onBlur={addSkill}
                className="min-w-28 flex-1 bg-transparent px-1.5 py-1 text-body text-fg outline-none placeholder:text-fg-subtle" />
            </div>
          </Card>

          <Card title="Experience" description="Edit any detail the parser got wrong. One achievement per line.">
            {p.experience.length === 0 ? <p className="text-body text-fg-muted">No experience found in your resume.</p> : (
              <ol className="relative space-y-6 border-l border-border pl-6">
                {p.experience.map((x, i) => (
                  <li key={i} className="relative">
                    <span className="absolute -left-[33px] top-1 inline-flex h-4 w-4 items-center justify-center rounded-full border-2 border-surface bg-accent ring-1 ring-accent/40" aria-hidden />
                    <div className="grid grid-cols-1 gap-3 sm:grid-cols-3">
                      <Field label="Role" htmlFor={`role-${i}`}><Input id={`role-${i}`} value={x.role} onChange={(e) => setExp(i, { role: e.target.value })} /></Field>
                      <Field label="Company" htmlFor={`co-${i}`}><Input id={`co-${i}`} value={x.company} onChange={(e) => setExp(i, { company: e.target.value })} /></Field>
                      <Field label="Years" htmlFor={`yr-${i}`}><Input id={`yr-${i}`} value={x.years ?? ""} onChange={(e) => setExp(i, { years: e.target.value || null })} /></Field>
                    </div>
                    <div className="mt-3">
                      <Field label="Achievements" htmlFor={`ach-${i}`}>
                        <Textarea id={`ach-${i}`} rows={Math.max(3, x.achievements.length + 1)} value={x.achievements.join("\n")}
                          onChange={(e) => setExp(i, { achievements: e.target.value.split("\n").filter(Boolean) })} />
                      </Field>
                    </div>
                  </li>
                ))}
              </ol>
            )}
          </Card>
        </div>

        <div className="space-y-6">
          <Card title="Education">
            {p.education.length === 0 ? <p className="text-body text-fg-muted">None found.</p> : (
              <ul className="space-y-3">
                {p.education.map((e, i) => (
                  <li key={i} className="flex gap-3">
                    <span className="inline-flex h-9 w-9 shrink-0 items-center justify-center rounded-lg bg-surface-2 text-fg-muted"><GraduationCap className="h-4 w-4" aria-hidden /></span>
                    <div className="min-w-0">
                      <p className="text-body font-medium text-fg">{e.degree}</p>
                      <p className="text-caption text-fg-subtle">{e.institution}{e.year && <> · {e.year}</>}</p>
                    </div>
                  </li>
                ))}
              </ul>
            )}
          </Card>

          <Card title="Projects">
            {p.projects.length === 0 ? <p className="text-body text-fg-muted">None found.</p> : (
              <ul className="space-y-3">
                {p.projects.map((pr, i) => (
                  <li key={i} className="rounded-lg border border-border bg-surface-2 p-3">
                    <p className="flex items-center gap-2 text-body font-medium text-fg"><FolderGit2 className="h-4 w-4 text-fg-subtle" aria-hidden />{pr.name}</p>
                    {pr.description && <p className="mt-1 text-caption text-fg-muted">{pr.description}</p>}
                    {pr.technologies.length > 0 && (
                      <div className="mt-2 flex flex-wrap gap-1">{pr.technologies.map((t) => <Badge key={t} tone="accent">{t}</Badge>)}</div>
                    )}
                  </li>
                ))}
              </ul>
            )}
          </Card>

          <div className="flex gap-3 rounded-xl border border-border bg-surface-2 p-4 text-caption text-fg-muted">
            <Sparkles className="mt-0.5 h-4 w-4 shrink-0 text-accent" aria-hidden />
            <p>You are the source of truth. The Matcher and Writer use this profile, so fix anything that is wrong before generating letters.</p>
          </div>
        </div>
      </div>

      {/* sticky save bar: only when there are unsaved edits */}
      {dirty && (
        <div className="fixed inset-x-0 bottom-0 z-30 border-t border-border bg-surface/95 backdrop-blur lg:left-64">
          <div className="mx-auto flex max-w-6xl flex-wrap items-center justify-between gap-3 px-4 py-3 sm:px-6 lg:px-8" role="region" aria-label="Unsaved changes">
            <p className="flex items-center gap-2 text-body text-fg">
              <span className="h-2 w-2 rounded-full bg-warning" aria-hidden />
              {saveError ? <span className="text-danger">Save failed: {saveError}</span> : "You have unsaved changes"}
            </p>
            <div className="flex gap-2">
              <Button variant="ghost" onClick={discard} disabled={saving}>Discard</Button>
              <Button onClick={() => void save()} loading={saving}>{!saving && <Save aria-hidden />}Save changes</Button>
            </div>
          </div>
        </div>
      )}
    </>
  );
}

function ProfileSkeleton() {
  return (
    <div role="status" className="grid gap-6 lg:grid-cols-3">
      <span className="sr-only">Loading profile...</span>
      <div className="space-y-6 lg:col-span-2">
        {[2, 1, 4].map((n, i) => (
          <div key={i} className="rounded-xl border border-border bg-surface p-5 shadow-card"><Skeleton className="mb-4 h-4 w-32" /><SkeletonText lines={n} /></div>
        ))}
      </div>
      <div className="space-y-6">
        {[0, 1].map((i) => <div key={i} className="rounded-xl border border-border bg-surface p-5 shadow-card"><Skeleton className="mb-4 h-4 w-24" /><SkeletonText lines={3} /></div>)}
      </div>
    </div>
  );
}


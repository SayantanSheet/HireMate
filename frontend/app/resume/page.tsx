"use client";
import { useState } from "react";
import { api, ApiError } from "@/lib/api";
import type { Profile, ProfileOut } from "@/lib/types";
import { useApi } from "@/lib/useApi";
import { Button, Card, Empty, ErrorBox, inputClass, Loading, PageTitle, Pill } from "@/components/ui";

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

  async function onUpload(file: File | undefined) {
    if (!file) return;
    setUploading(true);
    setUploadError(null);
    try {
      setData(await api.uploadResume(file));
    } catch (e) {
      setUploadError(e instanceof Error ? e.message : String(e));
    } finally {
      setUploading(false);
    }
  }

  return (
    <div className="space-y-6">
      <PageTitle title="Resume" subtitle="Upload your PDF. The AI extracts only what is written - and code removes anything it cannot find in your resume." />
      <Card title="Upload resume (PDF, max 5 MB)">
        <label className="flex cursor-pointer flex-col items-center justify-center gap-2 rounded-lg border-2 border-dashed border-slate-300 p-6 text-sm text-slate-600 hover:border-brand-500">
          <input type="file" accept="application/pdf" className="hidden" disabled={uploading}
            onChange={(e) => void onUpload(e.target.files?.[0])} />
          {uploading ? "Reading your resume... (10-20 seconds)" : "Click to choose a PDF"}
        </label>
        {uploadError && <div className="mt-3"><ErrorBox message={uploadError} /></div>}
      </Card>
      {loading ? <Loading /> : error ? <ErrorBox message={error} onRetry={reload} />
        : !data ? <Empty title="No resume yet">Upload a PDF above to create your profile.</Empty>
        : <ProfileEditor key={data.updated_at ?? "p"} profile={data} onSaved={setData} />}
    </div>
  );
}

function ProfileEditor({ profile, onSaved }: { profile: ProfileOut; onSaved: (p: ProfileOut) => void }) {
  const [p, setP] = useState<Profile>({
    name: profile.name, skills: profile.skills, experience: profile.experience,
    education: profile.education, projects: profile.projects,
  });
  const [skillsText, setSkillsText] = useState(profile.skills.join(", "));
  const [saving, setSaving] = useState(false);
  const [msg, setMsg] = useState<{ ok: boolean; text: string } | null>(null);

  async function save() {
    setSaving(true);
    setMsg(null);
    try {
      const skills = skillsText.split(",").map((s) => s.trim()).filter(Boolean);
      onSaved(await api.saveProfile({ ...p, skills }));
      setMsg({ ok: true, text: "Saved." });
    } catch (e) {
      setMsg({ ok: false, text: e instanceof Error ? e.message : String(e) });
    } finally {
      setSaving(false);
    }
  }

  return (
    <Card title="Parsed profile (editable)" actions={<Button onClick={() => void save()} loading={saving}>Save changes</Button>}>
      {msg && <p className={`mb-3 text-sm ${msg.ok ? "text-emerald-700" : "text-rose-700"}`}>{msg.text}</p>}
      <div className="space-y-5">
        <Field label="Name">
          <input className={inputClass} value={p.name ?? ""} onChange={(e) => setP({ ...p, name: e.target.value || null })} />
        </Field>
        <Field label="Skills (comma-separated)">
          <textarea className={inputClass} rows={3} value={skillsText} onChange={(e) => setSkillsText(e.target.value)} />
        </Field>

        <Field label="Experience">
          <div className="space-y-3">
            {p.experience.map((x, i) => (
              <div key={i} className="grid gap-2 rounded-lg bg-slate-50 p-3 sm:grid-cols-3">
                <input className={inputClass} placeholder="Role" value={x.role}
                  onChange={(e) => setP({ ...p, experience: p.experience.map((y, j) => j === i ? { ...y, role: e.target.value } : y) })} />
                <input className={inputClass} placeholder="Company" value={x.company}
                  onChange={(e) => setP({ ...p, experience: p.experience.map((y, j) => j === i ? { ...y, company: e.target.value } : y) })} />
                <input className={inputClass} placeholder="Years" value={x.years ?? ""}
                  onChange={(e) => setP({ ...p, experience: p.experience.map((y, j) => j === i ? { ...y, years: e.target.value || null } : y) })} />
                <textarea className={`${inputClass} sm:col-span-3`} rows={3} placeholder="One achievement per line"
                  value={x.achievements.join("\n")}
                  onChange={(e) => setP({ ...p, experience: p.experience.map((y, j) => j === i ? { ...y, achievements: e.target.value.split("\n").filter(Boolean) } : y) })} />
              </div>
            ))}
            {p.experience.length === 0 && <p className="text-sm text-slate-500">No experience found.</p>}
          </div>
        </Field>

        <Field label="Education">
          <ul className="space-y-1 text-sm">
            {p.education.map((e, i) => <li key={i}>{e.degree} - {e.institution} {e.year && <Pill>{e.year}</Pill>}</li>)}
            {p.education.length === 0 && <li className="text-slate-500">None found.</li>}
          </ul>
        </Field>

        <Field label="Projects">
          <ul className="space-y-2 text-sm">
            {p.projects.map((pr, i) => (
              <li key={i}>
                <span className="font-medium">{pr.name}</span>{pr.description && <> - {pr.description}</>}
                <div className="mt-1 flex flex-wrap gap-1">{pr.technologies.map((t) => <Pill key={t} tone="blue">{t}</Pill>)}</div>
              </li>
            ))}
            {p.projects.length === 0 && <li className="text-slate-500">None found.</li>}
          </ul>
        </Field>
      </div>
    </Card>
  );
}

function Field({ label, children }: { label: string; children: React.ReactNode }) {
  return (
    <div>
      <p className="mb-1 text-xs font-semibold uppercase tracking-wide text-slate-500">{label}</p>
      {children}
    </div>
  );
}

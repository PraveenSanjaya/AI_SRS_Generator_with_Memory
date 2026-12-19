import { useState, type FormEvent } from "react";
import { Link } from "react-router-dom";

import { ErrorBanner, Section, TextInput } from "../components/ui";
import { api } from "../lib/api";
import { useAuth } from "../lib/auth";
import { useAction } from "../lib/hooks";

export default function Account() {
  const { user, refreshUser } = useAuth();
  const [name, setName] = useState(user?.name ?? "");
  const [currentPassword, setCurrentPassword] = useState("");
  const [newPassword, setNewPassword] = useState("");
  const [saved, setSaved] = useState<string | null>(null);
  const save = useAction();

  const submit = async (e: FormEvent) => {
    e.preventDefault();
    setSaved(null);
    const body: Record<string, string> = { name: name.trim() };
    if (newPassword) {
      if (user?.has_password) body.current_password = currentPassword;
      body.new_password = newPassword;
    }
    const r = await save.run(() => api.patch("/api/me", body));
    if (r) {
      setCurrentPassword("");
      setNewPassword("");
      await refreshUser();
      setSaved("Profile updated.");
    }
  };

  return (
    <div className="mx-auto max-w-xl space-y-6">
      <div>
        <Link to="/" className="text-xs font-medium text-brand-700 hover:underline">← Back to projects</Link>
        <h1 className="mt-1 text-2xl font-bold text-slate-900">Account Settings</h1>
        <p className="text-sm text-slate-600">Manage your display name and password for {user?.email}.</p>
      </div>

      <Section title="Profile & security">
        <form onSubmit={submit} className="card space-y-4">
          <TextInput label="Display name" value={name} onChange={setName} required />
          {user?.has_password && (
            <TextInput label="Current password (only needed if changing password)" type="password" value={currentPassword} onChange={setCurrentPassword} />
          )}
          <TextInput
            label={user?.has_password ? "New password (optional)" : "Set a password (optional, min 8 chars)"}
            type="password"
            value={newPassword}
            onChange={setNewPassword}
            placeholder="Leave blank to keep unchanged"
          />
          {save.error && <ErrorBanner message={save.error} />}
          {saved && <p role="status" className="rounded-lg border border-emerald-200 bg-emerald-50 p-2.5 text-sm text-emerald-800">{saved}</p>}
          <button className="btn-primary" type="submit" disabled={save.busy || !name.trim()}>
            {save.busy ? "Saving…" : "Save profile"}
          </button>
        </form>
      </Section>
    </div>
  );
}

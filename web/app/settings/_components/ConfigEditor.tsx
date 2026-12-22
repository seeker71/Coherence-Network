"use client";

import { useState } from "react";

export function ConfigEditor() {
  const [adminKey, setAdminKey] = useState("");
  const [loaded, setLoaded] = useState(false);
  const [editText, setEditText] = useState("");
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [saved, setSaved] = useState(false);

  const load = async () => {
    setError(null);
    const res = await fetch("/api/config", { headers: { "X-Admin-Key": adminKey }, cache: "no-store" });
    if (!res.ok) {
      setError(res.status === 401 ? "That admin key is not accepted." : `Load failed (${res.status})`);
      return;
    }
    setEditText(JSON.stringify(await res.json(), null, 2));
    setLoaded(true);
  };

  const handleSave = async () => {
    setSaving(true);
    setError(null);
    setSaved(false);
    try {
      const parsed = JSON.parse(editText);
      const res = await fetch("/api/config", {
        method: "PATCH",
        headers: { "Content-Type": "application/json", "X-Admin-Key": adminKey },
        body: JSON.stringify({ updates: parsed }),
      });
      if (!res.ok) {
        const data = await res.json().catch(() => ({}));
        throw new Error(data.detail || `Save failed (${res.status})`);
      }
      const updated = await res.json();
      setEditText(JSON.stringify(updated, null, 2));
      setSaved(true);
    } catch (e: unknown) {
      setError(e instanceof Error ? e.message : "Invalid JSON or save failed");
    } finally {
      setSaving(false);
    }
  };

  if (!loaded) {
    return (
      <form
        className="space-y-3"
        onSubmit={(e) => {
          e.preventDefault();
          load().catch(() => setError("The API could not be reached."));
        }}
      >
        <h2 className="text-lg font-light text-stone-300">Editable Config</h2>
        <label className="block text-sm text-stone-400">
          Admin key
          <input
            type="password"
            autoComplete="off"
            value={adminKey}
            onChange={(e) => setAdminKey(e.target.value)}
            className="mt-1 w-full p-3 bg-stone-900/50 border border-stone-800/40 rounded-xl text-stone-300 focus:outline-none focus:border-amber-500/30"
          />
        </label>
        <button
          type="submit"
          disabled={!adminKey}
          className="px-4 py-2 rounded-lg border border-stone-700 text-sm text-stone-300 disabled:opacity-40"
        >
          Load config
        </button>
        {error && <p className="text-sm text-red-300">{error}</p>}
      </form>
    );
  }

  return (
    <div className="space-y-4">
      <div className="flex items-center justify-between">
        <h2 className="text-lg font-light text-stone-300">Editable Config</h2>
        <span className="text-xs text-stone-600 font-mono">~/.coherence-network/config.json</span>
      </div>

      <textarea
        value={editText}
        onChange={(e) => { setEditText(e.target.value); setSaved(false); }}
        className="w-full h-[50vh] p-4 bg-stone-900/50 border border-stone-800/40 rounded-xl text-stone-300 font-mono text-sm leading-relaxed resize-y focus:outline-none focus:border-amber-500/30 transition-colors"
        spellCheck={false}
      />

      <div className="rounded-xl border border-stone-800/30 bg-stone-900/20 p-4 text-xs text-stone-600 space-y-1">
        <p>Edit JSON directly. Keys, tokens and passwords are neither shown nor changed here.</p>
        <p>Common keys: <code className="text-amber-400/60">web.api_base_url</code>, <code className="text-amber-400/60">contributor_id</code>, <code className="text-amber-400/60">live_updates.poll_ms</code></p>
      </div>

      {error && (
        <div className="rounded-xl border border-red-800/30 bg-red-900/10 p-3 text-sm text-red-300">
          {error}
        </div>
      )}

      {saved && (
        <div className="rounded-xl border border-emerald-800/30 bg-emerald-900/10 p-3 text-sm text-emerald-300">
          Config saved.
        </div>
      )}

      <div className="flex items-center gap-3">
        <button
          onClick={handleSave}
          disabled={saving}
          className="px-5 py-2.5 rounded-xl bg-amber-500/10 border border-amber-500/20 text-amber-300/90 hover:bg-amber-500/20 hover:border-amber-500/30 transition-all text-sm font-medium disabled:opacity-40"
        >
          {saving ? "Saving..." : "Save config"}
        </button>
        <button
          onClick={() => {
            setSaved(false);
            load().catch(() => setError("The API could not be reached."));
          }}
          className="px-5 py-2.5 rounded-xl border border-stone-800/40 text-stone-500 hover:text-stone-300 transition-all text-sm"
        >
          Reset
        </button>
      </div>
    </div>
  );
}

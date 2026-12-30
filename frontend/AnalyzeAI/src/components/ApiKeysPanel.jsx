import React, { useEffect, useState } from "react";
import { Eye, EyeOff, CheckCircle2 } from "lucide-react";
import { fetchApiKeysStatus, saveApiKeys, deleteApiKey } from "@/lib/api";
import { cn } from "@/lib/utils";

const PROVIDERS = [
  {
    field: "openai_api_key",
    provider: "openai",
    label: "OpenAI key",
    hint: "You can make one at platform.openai.com/api-keys.",
    placeholder: "sk-...",
  },
];

function ProviderRow({ config, status, onChanged }) {
  const [value, setValue] = useState("");
  const [showValue, setShowValue] = useState(false);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState("");
  // null → derive from server state; otherwise the user's explicit pick for this
  // row. Reset to null after every save/clear so it re-syncs with the reload.
  const [modeOverride, setModeOverride] = useState(null);
  const mode = modeOverride ?? (status?.configured ? "own" : "default");

  const handleChanged = () => {
    setModeOverride(null);
    onChanged();
  };

  const handleSave = async () => {
    if (!value.trim()) return;
    setSaving(true);
    setError("");
    try {
      await saveApiKeys({ [config.field]: value.trim() });
      setValue("");
      handleChanged();
    } catch (err) {
      setError(err.message || "Save failed");
    } finally {
      setSaving(false);
    }
  };

  const selectOwn = () => {
    setError("");
    setModeOverride("own");
  };

  const selectDefault = async () => {
    setError("");
    setValue("");
    setModeOverride("default");
    if (!status?.configured) return;
    // A saved key exists — switching to "shared default" means deleting it.
    setSaving(true);
    try {
      await deleteApiKey(config.provider);
      handleChanged();
    } catch (err) {
      setModeOverride("own");
      setError(err.message || "Couldn't switch back to the shared default");
    } finally {
      setSaving(false);
    }
  };

  return (
    <div className="rounded-panel border border-line bg-surface p-5">
      <div className="flex items-start justify-between gap-4 mb-1">
        <label className="block text-sm font-medium text-ink">
          {config.label}
        </label>
        {status?.configured && (
          <span className="inline-flex items-center gap-1.5 text-xs font-medium text-success whitespace-nowrap">
            <CheckCircle2 className="w-3.5 h-3.5" /> Saved ({status.masked})
          </span>
        )}
      </div>
      <p className="text-xs text-ink-muted mb-4">{config.hint}</p>

      <div
        role="radiogroup"
        aria-label={`${config.label} source`}
        className="mb-3 inline-flex overflow-hidden rounded-control border border-line text-sm font-medium"
      >
        {[
          { key: "default", label: "Shared default" },
          { key: "own", label: "My own key" },
        ].map((opt, i) => (
          <button
            key={opt.key}
            type="button"
            role="radio"
            aria-checked={mode === opt.key}
            disabled={saving}
            onClick={opt.key === "own" ? selectOwn : selectDefault}
            className={cn(
              "px-3 py-1.5 transition-colors disabled:opacity-50",
              i > 0 && "border-l border-line",
              mode === opt.key
                ? "bg-accent text-white"
                : "bg-surface text-ink-secondary hover:bg-raised"
            )}
          >
            {opt.label}
          </button>
        ))}
      </div>

      {mode === "default" ? (
        <p className="text-xs text-ink-muted">
          {saving
            ? "Switching to the shared default…"
            : "Using the app's shared key. Nothing is charged to you."}
        </p>
      ) : (
        <>
          <div className="flex flex-wrap items-center gap-2">
            <div className="relative flex-1 min-w-[220px]">
              <input
                type={showValue ? "text" : "password"}
                value={value}
                onChange={(e) => setValue(e.target.value)}
                autoComplete="off"
                spellCheck={false}
                placeholder={status?.configured ? "Enter a new key to replace it…" : config.placeholder}
                className="w-full pl-3 pr-10 py-2.5 bg-raised border border-line text-ink rounded-control text-sm font-mono focus:border-accent"
              />
              <button
                type="button"
                onClick={() => setShowValue((v) => !v)}
                aria-label={showValue ? "Hide key" : "Show key"}
                className="absolute right-2 top-1/2 -translate-y-1/2 text-ink-muted hover:text-ink"
                tabIndex={-1}
              >
                {showValue ? <EyeOff className="w-4 h-4" /> : <Eye className="w-4 h-4" />}
              </button>
            </div>

            <button
              type="button"
              onClick={handleSave}
              disabled={!value.trim() || saving}
              className="px-4 py-2.5 bg-accent hover:bg-accent-hover text-white text-sm font-medium rounded-control transition-all disabled:opacity-50 disabled:cursor-not-allowed"
            >
              {saving ? "Saving…" : status?.configured ? "Replace" : "Save"}
            </button>
          </div>

          {error && (
            <p className="mt-2 text-xs text-danger">{error}</p>
          )}
        </>
      )}
    </div>
  );
}

export default function ApiKeysPanel() {
  const [status, setStatus] = useState(null);
  const [loading, setLoading] = useState(true);
  const [loadError, setLoadError] = useState("");

  const load = async () => {
    setLoadError("");
    try {
      const res = await fetchApiKeysStatus();
      setStatus(res);
    } catch (err) {
      setLoadError(err.message || "Failed to load API key settings");
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    load();
  }, []);

  return (
    <section className="mt-12">
      <h2 className="text-xl font-semibold">Use your own OpenAI key</h2>
      <p className="mb-6 mt-2 max-w-[70ch] text-sm text-ink-secondary">
        Only needed if analyses or answers stop working because the shared key has run out. A saved key
        is encrypted, used for all your analyses and never shown again. To test it, open AI status at the
        top of the page.
      </p>

      {loading ? (
        <div className="text-sm text-ink-muted">Loading…</div>
      ) : loadError ? (
        <div className="text-sm text-danger">{loadError}</div>
      ) : (
        <div className="space-y-4">
          {PROVIDERS.map((config) => (
            <ProviderRow
              key={config.provider}
              config={config}
              status={status?.[config.provider]}
              onChanged={load}
            />
          ))}
        </div>
      )}
    </section>
  );
}

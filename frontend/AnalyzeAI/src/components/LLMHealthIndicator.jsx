import React, { useEffect, useState } from "react";
import { RotateCw } from "lucide-react";
import { apiUrl, testLlmConnections, fetchApiKeysStatus } from "@/lib/api";
import { useAuth } from "@/contexts/AuthContext";

const LABELS = {
  healthy: "Working",
  not_configured: "Not set up",
  unreachable: "Not responding",
  invalid_key: "Key not accepted",
  unauthorized: "Key not accepted",
  auth_failed: "Sign-in failed",
  extension_missing: "Not set up",
  quota_exceeded: "Out of credit",
  model_unavailable: "Model not available",
  unknown: "Not checked yet",
};
const label = (status) => LABELS[status] || String(status).replaceAll("_", " ");

const OPENAI_HELP = {
  not_configured: "Set OPENAI_API_KEY on the server.",
  unreachable: "OpenAI did not answer. Try again in a few minutes.",
  invalid_key: "Check the key in your profile.",
  unauthorized: "Check the key in your profile.",
  model_unavailable: "This key cannot use the chosen model. Check OPENAI_MODEL on the server.",
  quota_exceeded: "You can save your own key in your profile.",
};
const DATABASE_HELP = {
  not_configured: "Set DATABASE_URL on the server to ask questions about a file.",
  extension_missing: "Run CREATE EXTENSION vector; on the database.",
  unreachable: "Check DATABASE_URL on the server.",
  auth_failed: "Check DATABASE_URL on the server.",
};

function tone(status) {
  if (status === "healthy") return { dot: "bg-success", text: "text-success" };
  if (status === "unknown" || status === "not_configured") return { dot: "bg-ink-faint", text: "text-ink-muted" };
  if (status === "unreachable" || status === "model_unavailable") return { dot: "bg-danger", text: "text-danger" };
  return { dot: "bg-warning", text: "text-warning" };
}

/**
 * LLM connectivity status (OpenAI for tagging, narrative, chat and embeddings)
 * plus the RAG database (Postgres+pgvector) that dataset-chat depends on.
 *
 * The coloured dots come from the passive /api/health poll, which always
 * reflects the app's SHARED keys. "Test connections" instead tests whichever
 * key is actually in effect for the signed-in user — their saved key per
 * provider, or the shared default where they haven't saved one. Keys are
 * managed in the profile page, never typed here.
 */
export default function LLMHealthIndicator() {
  const { user } = useAuth();
  const [llmStatus, setLlmStatus] = useState({ openai: "unknown" });
  const [ragStatus, setRagStatus] = useState({ database: "unknown" });
  const [isTesting, setIsTesting] = useState(false);
  const [showTooltip, setShowTooltip] = useState(false);
  const [lastTestTime, setLastTestTime] = useState(null);
  const [testedOwnKeys, setTestedOwnKeys] = useState(false);
  const [savedProviders, setSavedProviders] = useState({});

  const checkHealth = async () => {
    try {
      const response = await fetch(apiUrl("/api/health"));
      if (response.ok) {
        const data = await response.json();
        setLlmStatus(data.llm || { openai: "unknown" });
        setRagStatus(data.rag || { database: "unknown" });
      }
    } catch (error) {
      console.error("Failed to fetch health status:", error);
    }
  };

  const testConnections = async () => {
    setIsTesting(true);
    try {
      const data = await testLlmConnections(); // tests saved keys when signed in
      setLlmStatus(data.llm || llmStatus);
      setRagStatus(data.rag || ragStatus);
      setTestedOwnKeys(Boolean(user) && Object.values(savedProviders).some(Boolean));
      setLastTestTime(new Date().toLocaleTimeString());
    } catch (error) {
      console.error("Failed to test LLM connections:", error);
    } finally {
      setIsTesting(false);
    }
  };

  useEffect(() => {
    checkHealth();
    // Each backend check is a real, quota-metered call per provider, so poll
    // slowly (2 min); use "Test Connections" for an immediate check.
    const interval = setInterval(checkHealth, 120000);
    return () => clearInterval(interval);
  }, []);

  useEffect(() => {
    let cancelled = false;
    if (!user) {
      setSavedProviders({});
      return;
    }
    fetchApiKeysStatus()
      .then((data) => {
        if (cancelled) return;
        setSavedProviders({
          openai: !!data?.openai?.configured,
        });
      })
      .catch(() => !cancelled && setSavedProviders({}));
    return () => { cancelled = true; };
  }, [user]);

  const openaiStatus = llmStatus.openai || "unknown";
  const dbStatus = ragStatus.database || "unknown";
  const usingOwnKey = testedOwnKeys && savedProviders.openai;
  const services = [
    { name: "Analysis and answers", detail: usingOwnKey ? "OpenAI, your key" : "OpenAI, shared key", status: openaiStatus, help: OPENAI_HELP[openaiStatus] },
    { name: "Questions about your file", detail: "Database", status: dbStatus, help: DATABASE_HELP[dbStatus] },
  ];

  return (
    <div className="relative" onKeyDown={(e) => e.key === "Escape" && setShowTooltip(false)}>
      <button
        type="button"
        onClick={() => setShowTooltip(!showTooltip)}
        aria-expanded={showTooltip}
        className="flex h-10 items-center gap-2 rounded-control px-3 text-sm text-ink-secondary transition-colors hover:bg-raised hover:text-ink"
      >
        AI status
        <span className="flex gap-1" aria-hidden="true">
          {services.map((service) => <span key={service.name} className={`h-2 w-2 rounded-full ${tone(service.status).dot}`} />)}
        </span>
        <span className="sr-only">{services.map((s) => `${s.name}: ${label(s.status)}`).join(". ")}</span>
      </button>

      {showTooltip && (
        <div className="fixed inset-x-4 top-[4.5rem] z-50 rounded-panel border border-line-strong bg-surface p-4 text-sm shadow-lg shadow-black/20 sm:absolute sm:inset-x-auto sm:right-0 sm:top-full sm:mt-2 sm:w-80">
          <ul className="divide-y divide-line">
            {services.map((service) => (
              <li key={service.name} className="py-3 first:pt-0">
                <div className="flex items-baseline justify-between gap-3">
                  <span className="font-medium text-ink">{service.name}</span>
                  <span className={`shrink-0 font-medium ${tone(service.status).text}`}>{label(service.status)}</span>
                </div>
                <p className="text-ink-muted">{service.detail}</p>
                {service.help && <p className="mt-1 text-ink-secondary">{service.help}</p>}
              </li>
            ))}
          </ul>
          <button
            type="button"
            onClick={testConnections}
            disabled={isTesting}
            className="mt-1 flex h-10 w-full items-center justify-center gap-2 rounded-control border border-line-strong font-medium text-ink transition-colors hover:bg-raised disabled:opacity-60"
          >
            <RotateCw size={15} aria-hidden="true" className={isTesting ? "animate-spin" : ""} />
            {isTesting ? "Testing…" : "Test connections"}
          </button>
          {lastTestTime && <p className="mt-2 text-ink-muted">Last tested at {lastTestTime}</p>}
        </div>
      )}
    </div>
  );
}

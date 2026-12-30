import React from "react";
import { ChevronDown } from "lucide-react";
import { Field, inputClass } from "@/components/ui/field";
import { cn } from "@/lib/utils";

const PROFILES = [
  { value: "strict", label: "Strict", help: "Flags smaller differences between your columns, and any tax rate above 30%." },
  { value: "balanced", label: "Balanced", help: "Suits most shops. Flags any tax rate above 40%." },
  { value: "lenient", label: "Lenient", help: "Allows larger differences, for files with rounding or rough entries. Flags any tax rate above 60%." },
];

/** Optional settings. Closed by default: a normal sales file needs none of them. */
export default function RunSettings({ config, onChange }) {
  const set = (key, value) => onChange((prev) => ({ ...prev, [key]: value }));
  const active = PROFILES.find((p) => p.value === config.preprocessingProfile) || PROFILES[1];

  return (
    <details className="group rounded-panel border border-line bg-surface">
      <summary className="flex list-none items-center justify-between gap-4 rounded-panel px-5 py-4 [&::-webkit-details-marker]:hidden">
        <span>
          <span className="block text-sm font-medium text-ink">Checking settings</span>
          <span className="block text-sm text-ink-muted">{active.label}. Most files need no changes here.</span>
        </span>
        <ChevronDown size={18} aria-hidden="true" className="shrink-0 text-ink-muted transition-transform duration-200 group-open:rotate-180" />
      </summary>

      <div className="flex flex-col gap-6 border-t border-line p-5">
        <fieldset>
          <legend className="text-sm font-medium text-ink">How strictly to check your file</legend>
          <div className="mt-3 grid gap-3 md:grid-cols-3">
            {PROFILES.map((profile) => (
              <label
                key={profile.value}
                className={cn(
                  "flex cursor-pointer items-start gap-3 rounded-control border p-3 transition-colors duration-150",
                  profile === active ? "border-accent bg-accent-subtle" : "border-line hover:border-line-strong"
                )}
              >
                <input
                  type="radio"
                  name="preprocessing-profile"
                  value={profile.value}
                  checked={profile === active}
                  onChange={() => set("preprocessingProfile", profile.value)}
                  className="mt-1 accent-(--accent)"
                />
                <span>
                  <span className="block text-sm font-medium text-ink">{profile.label}</span>
                  <span className="mt-0.5 block text-sm text-ink-muted">{profile.help}</span>
                </span>
              </label>
            ))}
          </div>
        </fieldset>

        <div className="grid gap-6 md:grid-cols-2">
          <Field label="Flag amounts above" htmlFor="rs-currency" help="Amounts larger than this are marked for you to check.">
            <input
              id="rs-currency" type="number" min="0" placeholder="Set by the choice above"
              value={config.currencyMaxAbsValue}
              onChange={(e) => set("currencyMaxAbsValue", e.target.value)}
              className={inputClass()}
            />
          </Field>
          <Field label="Allowed difference" htmlFor="rs-tol" help="How far apart columns such as profit and sales minus cost may be.">
            <input
              id="rs-tol" type="number" min="0" step="0.1" placeholder="Set by the choice above"
              value={config.reconciliationAbsTol}
              onChange={(e) => set("reconciliationAbsTol", e.target.value)}
              className={inputClass()}
            />
          </Field>
        </div>
      </div>
    </details>
  );
}

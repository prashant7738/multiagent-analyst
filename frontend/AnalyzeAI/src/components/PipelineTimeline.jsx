import React from "react";
import { Check, X } from "lucide-react";
import { cn } from "@/lib/utils";

const PENDING = "pending";
const RUNNING = "running";
const DONE = "done";
const ERROR = "error";

const WORDS = { [PENDING]: "Waiting", [RUNNING]: "Working", [DONE]: "Done", [ERROR]: "Failed" };

/** The steps of a report, written up line by line like a bill. The line being worked on is on the pink copy. */
export default function PipelineTimeline({ agents, elapsedTotal }) {
  const finished = agents.filter((agent) => agent.status === DONE).length;
  return (
    <div className="border-[1.5px] border-rule bg-surface">
      <ol aria-label="Steps">
        {agents.map((agent, i) => {
          const { status } = agent;
          return (
            <li key={agent.id} className={cn("grid grid-cols-[3rem_1fr_auto] border-line transition-colors duration-200 [&+li]:border-t", status === RUNNING && "bg-copy")}>
              <span aria-hidden="true" className="tnum border-r border-line py-3.5 text-center text-lg font-bold text-accent-ink">{i + 1}</span>
              <div className="min-w-0 px-4 py-3.5">
                <h2 className={cn("text-lg font-semibold", status === PENDING && "text-ink-muted")}>{agent.name}</h2>
                <p className="text-ink-muted">{agent.plain}</p>
                {agent.summary && <p className={cn("tnum mt-0.5 font-medium", status === ERROR ? "text-danger" : "text-accent-ink")}>{agent.summary}</p>}
              </div>
              <span className="tnum flex items-start gap-2 px-4 py-4 text-ink-muted">
                {status === RUNNING && <span className="working font-medium text-ink">Working</span>}
                {status === DONE && <>{agent.duration != null && `${agent.duration}s`}<Check size={20} strokeWidth={2.5} aria-hidden="true" className="text-success" /></>}
                {status === ERROR && <X size={20} strokeWidth={2.5} aria-hidden="true" className="text-danger" />}
                {status !== RUNNING && <span className="sr-only">{WORDS[status]}</span>}
              </span>
            </li>
          );
        })}
      </ol>
      <p className="tnum flex justify-between border-t-[1.5px] border-rule px-4 py-3 font-bold">
        <span>{finished} of {agents.length} steps done</span><span>{elapsedTotal}s</span>
      </p>
    </div>
  );
}

export { PENDING, RUNNING, DONE, ERROR };

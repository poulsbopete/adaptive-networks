"use client";

import type { FaultChannel } from "@/lib/channels";

type Phase = "idle" | "injecting" | "waiting" | "running" | "hitl" | "done" | "error";

interface FlowProps {
  fault: FaultChannel | null;
  phase: Phase;
  workflowStep?: string;
}

interface NodeDef {
  id: string;
  col: 0 | 1 | 2;
  y: number;
  h: number;
  label: string;
  sub?: string;
  tone?: "break" | "detect" | "fix" | "hitl" | "neutral";
}

interface LinkDef {
  from: string;
  to: string;
  minPhase: Phase;
  skipIfLow?: boolean;
}

const PHASE_RANK: Record<Phase, number> = {
  idle: 0,
  injecting: 1,
  waiting: 2,
  running: 3,
  hitl: 4,
  done: 5,
  error: 0,
};

const NODES: NodeDef[] = [
  { id: "fault", col: 0, y: 24, h: 52, label: "Network fault", tone: "break" },
  { id: "logs", col: 0, y: 96, h: 40, label: "OTel logs", sub: "OTLP /v1/logs", tone: "break" },
  { id: "metrics", col: 0, y: 152, h: 40, label: "OTel metrics", sub: "OTLP /v1/metrics", tone: "break" },
  { id: "stream", col: 0, y: 208, h: 44, label: "Elastic ingest", sub: "logs + metrics streams", tone: "neutral" },
  { id: "prom", col: 1, y: 24, h: 40, label: "Prometheus", sub: "otel-demo services", tone: "neutral" },
  { id: "alert", col: 1, y: 84, h: 44, label: "Alert rule", sub: "~60s · OTel logs", tone: "detect" },
  { id: "workflow", col: 1, y: 150, h: 44, label: "Workflow", sub: "Incident response", tone: "detect" },
  { id: "rca", col: 1, y: 216, h: 44, label: "Agent RCA", sub: "logs + Prom metrics", tone: "detect" },
  { id: "case", col: 1, y: 282, h: 44, label: "Case", sub: "Hybrid correlation", tone: "detect" },
  { id: "hitl", col: 2, y: 32, h: 44, label: "Human approval", sub: "waitForInput", tone: "hitl" },
  { id: "remediate", col: 2, y: 108, h: 44, label: "Remediation", tone: "fix" },
  { id: "queue", col: 2, y: 178, h: 44, label: "Action queue", sub: "remediation index", tone: "fix" },
  { id: "poller", col: 2, y: 248, h: 44, label: "Poller", sub: "Clears fault channel", tone: "fix" },
  { id: "resolved", col: 2, y: 318, h: 44, label: "Resolved", sub: "Case closed", tone: "fix" },
];

const LINKS: LinkDef[] = [
  { from: "fault", to: "logs", minPhase: "injecting" },
  { from: "fault", to: "metrics", minPhase: "injecting" },
  { from: "logs", to: "stream", minPhase: "injecting" },
  { from: "metrics", to: "stream", minPhase: "injecting" },
  { from: "prom", to: "rca", minPhase: "running" },
  { from: "stream", to: "alert", minPhase: "waiting" },
  { from: "alert", to: "workflow", minPhase: "running" },
  { from: "workflow", to: "rca", minPhase: "running" },
  { from: "rca", to: "case", minPhase: "running" },
  { from: "case", to: "hitl", minPhase: "hitl", skipIfLow: true },
  { from: "case", to: "remediate", minPhase: "running" },
  { from: "hitl", to: "remediate", minPhase: "hitl", skipIfLow: true },
  { from: "remediate", to: "queue", minPhase: "running" },
  { from: "queue", to: "poller", minPhase: "running" },
  { from: "poller", to: "resolved", minPhase: "done" },
];

function colX(col: 0 | 1 | 2) {
  return [8, 148, 288][col];
}

function nodeBox(node: NodeDef) {
  return { x: colX(node.col), y: node.y, w: 96, h: node.h };
}

function linkPath(from: NodeDef, to: NodeDef) {
  const a = nodeBox(from);
  const b = nodeBox(to);
  const x1 = a.x + a.w;
  const y1 = a.y + a.h / 2;
  const x2 = b.x;
  const y2 = b.y + b.h / 2;
  const mx = (x1 + x2) / 2;
  return `M ${x1} ${y1} C ${mx} ${y1}, ${mx} ${y2}, ${x2} ${y2}`;
}

function phaseAtLeast(phase: Phase, min: Phase) {
  if (phase === "error") return false;
  if (phase === "hitl" && min === "running") return true;
  if (phase === "done") return true;
  return PHASE_RANK[phase] >= PHASE_RANK[min];
}

function nodeActive(nodeId: string, phase: Phase, fault: FaultChannel | null, workflowStep?: string) {
  if (phase === "idle" && nodeId === "fault") return !!fault;
  if (nodeId === "fault") return phase !== "idle" || !!fault;

  const stepMap: Record<string, string[]> = {
    enrich_context: ["workflow", "rca"],
    count_errors: ["workflow", "rca"],
    hybrid_correlation: ["prom", "rca", "case"],
    run_rca: ["rca", "prom"],
    create_case: ["case"],
    hitl_approval: ["hitl"],
    auto_remediate: ["remediate"],
    remediate: ["remediate", "queue"],
    audit_log: ["resolved"],
  };

  if (workflowStep && stepMap[workflowStep]?.includes(nodeId)) return true;

  const minByNode: Record<string, Phase> = {
    logs: "injecting",
    metrics: "injecting",
    stream: "injecting",
    prom: "running",
    alert: "waiting",
    workflow: "running",
    rca: "running",
    case: "running",
    hitl: "hitl",
    remediate: "running",
    queue: "running",
    poller: "running",
    resolved: "done",
  };

  return phaseAtLeast(phase, minByNode[nodeId] ?? "idle");
}

export function IncidentFlowChart({ fault, phase, workflowStep }: FlowProps) {
  const isHigh = fault?.severity === "high";
  const visibleLinks = LINKS.filter((l) => !l.skipIfLow || isHigh);

  const nodes = NODES.map((n) => {
    if (n.id === "fault" && fault) {
      return {
        ...n,
        label: `CH${String(fault.channel).padStart(2, "0")} ${fault.name}`,
        sub: fault.errorType,
      };
    }
    if (n.id === "remediate" && fault) {
      return { ...n, sub: fault.remediationAction };
    }
    return n;
  });

  const nodeById = Object.fromEntries(nodes.map((n) => [n.id, n]));

  return (
    <div className="flow-chart">
      <div className="flow-chart-head">
        <h2>Incident flow</h2>
        <p>Break → detection → remediation</p>
      </div>
      <svg viewBox="0 0 400 400" className="flow-svg" role="img" aria-label="Sankey-style incident flow from fault to resolution">
        <defs>
          <linearGradient id="flow-break" x1="0%" y1="0%" x2="100%" y2="0%">
            <stop offset="0%" stopColor="#f87171" stopOpacity="0.55" />
            <stop offset="100%" stopColor="#fb923c" stopOpacity="0.35" />
          </linearGradient>
          <linearGradient id="flow-detect" x1="0%" y1="0%" x2="100%" y2="0%">
            <stop offset="0%" stopColor="#00bfb3" stopOpacity="0.5" />
            <stop offset="100%" stopColor="#38bdf8" stopOpacity="0.35" />
          </linearGradient>
          <linearGradient id="flow-fix" x1="0%" y1="0%" x2="100%" y2="0%">
            <stop offset="0%" stopColor="#34d399" stopOpacity="0.5" />
            <stop offset="100%" stopColor="#6ee7b7" stopOpacity="0.4" />
          </linearGradient>
          <linearGradient id="flow-hitl" x1="0%" y1="0%" x2="100%" y2="0%">
            <stop offset="0%" stopColor="#fbbf24" stopOpacity="0.55" />
            <stop offset="100%" stopColor="#f59e0b" stopOpacity="0.35" />
          </linearGradient>
        </defs>

        {visibleLinks.map((link) => {
          const from = nodeById[link.from];
          const to = nodeById[link.to];
          if (!from || !to) return null;
          const active = phaseAtLeast(phase, link.minPhase) && phase !== "error";
          const strokeColor = !active
            ? "rgba(148,163,184,0.12)"
            : to.tone === "fix" || to.id === "resolved"
              ? "rgba(52,211,153,0.45)"
              : to.tone === "hitl" || from.id === "hitl"
                ? "rgba(251,191,36,0.5)"
                : from.tone === "break" || to.tone === "break"
                  ? "rgba(248,113,113,0.5)"
                  : "rgba(0,191,179,0.45)";
          return (
            <path
              key={`${link.from}-${link.to}`}
              d={linkPath(from, to)}
              className={`flow-link ${active ? "active" : ""}`}
              fill="none"
              stroke={strokeColor}
              strokeWidth={active ? 14 : 9}
              strokeLinecap="butt"
            />
          );
        })}

        {nodes.map((node) => {
          if (node.id === "hitl" && !isHigh) {
            if (phase === "idle" || !fault) return null;
            const box = nodeBox(node);
            return (
              <g key={node.id} className="flow-node tone-neutral" opacity={0.35}>
                <rect x={box.x} y={box.y} width={box.w} height={box.h} rx="8" className="flow-node-bg" strokeDasharray="4 3" />
                <text x={box.x + box.w / 2} y={box.y + 26} textAnchor="middle" className="flow-node-label">
                  HITL skipped
                </text>
              </g>
            );
          }
          const box = nodeBox(node);
          const active = nodeActive(node.id, phase, fault, workflowStep);
          return (
            <g key={node.id} className={`flow-node ${active ? "active" : ""} tone-${node.tone ?? "neutral"}`}>
              <rect x={box.x} y={box.y} width={box.w} height={box.h} rx="8" className="flow-node-bg" />
              <text x={box.x + box.w / 2} y={box.y + (node.sub ? 18 : 24)} textAnchor="middle" className="flow-node-label">
                {node.label.length > 18 ? `${node.label.slice(0, 16)}…` : node.label}
              </text>
              {node.sub && (
                <text x={box.x + box.w / 2} y={box.y + 34} textAnchor="middle" className="flow-node-sub">
                  {node.sub.length > 22 ? `${node.sub.slice(0, 20)}…` : node.sub}
                </text>
              )}
            </g>
          );
        })}

        <text x={52} y={12} className="flow-col-label">Break</text>
        <text x={192} y={12} className="flow-col-label">Detect</text>
        <text x={332} y={12} className="flow-col-label">Remediate</text>
      </svg>

      <style jsx>{`
        .flow-chart {
          background: rgba(0, 0, 0, 0.22);
          border: 1px solid var(--border);
          border-radius: 16px;
          padding: 1rem 1rem 0.75rem;
          height: fit-content;
        }
        .flow-chart-head h2 {
          margin: 0;
          font-size: 0.95rem;
          color: var(--accent);
        }
        .flow-chart-head p {
          margin: 0.25rem 0 0.5rem;
          font-size: 0.78rem;
          color: var(--muted);
        }
        .flow-svg {
          width: 100%;
          height: auto;
          display: block;
        }
        .flow-svg :global(.flow-col-label) {
          fill: var(--muted);
          font-size: 9px;
          font-weight: 600;
          letter-spacing: 0.06em;
          text-transform: uppercase;
        }
        .flow-svg :global(.flow-node-bg) {
          fill: rgba(15, 23, 42, 0.92);
          stroke: rgba(148, 163, 184, 0.2);
          stroke-width: 1;
        }
        .flow-svg :global(.flow-node.active .flow-node-bg) {
          stroke-width: 1.5;
        }
        .flow-svg :global(.flow-node.tone-break.active .flow-node-bg) {
          stroke: rgba(248, 113, 113, 0.55);
          fill: rgba(248, 113, 113, 0.1);
        }
        .flow-svg :global(.flow-node.tone-detect.active .flow-node-bg) {
          stroke: rgba(0, 191, 179, 0.55);
          fill: rgba(0, 191, 179, 0.08);
        }
        .flow-svg :global(.flow-node.tone-hitl.active .flow-node-bg) {
          stroke: rgba(251, 191, 36, 0.55);
          fill: rgba(251, 191, 36, 0.1);
        }
        .flow-svg :global(.flow-node.tone-fix.active .flow-node-bg) {
          stroke: rgba(52, 211, 153, 0.55);
          fill: rgba(52, 211, 153, 0.08);
        }
        .flow-svg :global(.flow-node-label) {
          fill: #e2e8f0;
          font-size: 9px;
          font-weight: 600;
        }
        .flow-svg :global(.flow-node-sub) {
          fill: #94a3b8;
          font-size: 7.5px;
        }
        .flow-svg :global(.flow-link.active) {
          filter: drop-shadow(0 0 6px rgba(0, 191, 179, 0.25));
        }
      `}</style>
    </div>
  );
}

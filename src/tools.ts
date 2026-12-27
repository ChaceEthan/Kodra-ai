import {
  CheckCircle2,
  Code2,
  Cpu,
  CreditCard,
  FileCode,
  KeyRound,
  Sparkles,
  Terminal,
  type LucideIcon,
} from "lucide-react";

/** Which billing section to scroll to on the Billing & API page. */
export type BillingSection = "app" | "api";

export interface ToolDef {
  id: string;
  label: string;
  hint: string;
  icon: LucideIcon;
  /** Internal/admin tooling: hidden unless Developer mode is on. */
  developerOnly?: boolean;
}

/**
 * Non-chat features. Internal tools are reachable only from
 * Settings > Developer (admin); never from the composer + menu.
 * GitHub Fix is not a tool page: it lives in the chat (repo chip attached
 * above the composer via the + menu / sidebar entry).
 */
export const TOOLS: ToolDef[] = [
  { id: "generation", label: "Code Completion", hint: "KodraGPT completes code", icon: Code2, developerOnly: true },
  { id: "billing", label: "Billing", hint: "Kodra app subscription", icon: CreditCard },
  { id: "api", label: "API", hint: "API billing, keys, quota", icon: KeyRound },
  { id: "overview", label: "Model Architecture", hint: "Layers, params, config", icon: Cpu, developerOnly: true },
  { id: "explorer", label: "Codebase Explorer", hint: "Browse project files", icon: FileCode, developerOnly: true },
  { id: "training", label: "Training & Loss", hint: "Training dashboard", icon: Code2, developerOnly: true },
  { id: "tokenizer", label: "Tokenizer Workbench", hint: "See BPE tokens", icon: Terminal, developerOnly: true },
  { id: "attention", label: "Causal Attention", hint: "Attention visualizer", icon: Sparkles, developerOnly: true },
  { id: "tests", label: "Unit Test Suite", hint: "Run backend tests", icon: CheckCircle2, developerOnly: true },
];

/** Tools a normal user sees; developer tools only in Developer mode. */
export function visibleTools(developerMode: boolean): ToolDef[] {
  return developerMode ? TOOLS : TOOLS.filter((t) => !t.developerOnly);
}

export function isDeveloperTool(id: string): boolean {
  return TOOLS.some((t) => t.id === id && t.developerOnly);
}

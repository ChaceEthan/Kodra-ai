import {
  CheckCircle2,
  Code2,
  Cpu,
  FileCode,
  GitPullRequest,
  KeyRound,
  Sparkles,
  Terminal,
  type LucideIcon,
} from "lucide-react";

export interface ToolDef {
  id: string;
  label: string;
  hint: string;
  icon: LucideIcon;
}

/** Every non-chat feature lives here, reachable from the sidebar / + menu. */
export const TOOLS: ToolDef[] = [
  { id: "github-fix", label: "GitHub Fix", hint: "Fix a repo, open a PR", icon: GitPullRequest },
  { id: "generation", label: "Code Completion", hint: "KodraGPT completes code", icon: Code2 },
  { id: "api", label: "API", hint: "Keys, quota, docs", icon: KeyRound },
  { id: "overview", label: "Model Architecture", hint: "Layers, params, config", icon: Cpu },
  { id: "explorer", label: "Codebase Explorer", hint: "Browse project files", icon: FileCode },
  { id: "training", label: "Training & Loss", hint: "Training dashboard", icon: Code2 },
  { id: "tokenizer", label: "Tokenizer Workbench", hint: "See BPE tokens", icon: Terminal },
  { id: "attention", label: "Causal Attention", hint: "Attention visualizer", icon: Sparkles },
  { id: "tests", label: "Unit Test Suite", hint: "Run backend tests", icon: CheckCircle2 },
];

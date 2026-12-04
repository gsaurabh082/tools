export interface SRInput {
  jiraKey?: string;
  title?: string;
  description?: string;
  customerImpact?: string;
  stepsToReproduce?: string;
  expectedBehavior?: string;
  actualBehavior?: string;
  logsOrStackTrace?: string;
  prdDocument?: string;
  codeSnippets?: string;
  dbSchema?: string;
  environment?: 'production' | 'staging' | 'test' | 'pre-production' | 'unknown';
  additionalContext?: string;
}

export interface AnalyzeRequest {
  sr: SRInput;
}

export interface AnalyzeResponse {
  analysisId: string;
  timestamp: string;
  jiraKey?: string;
  report: AnalysisReport;
  rawMarkdown: string;
  /** Tool calls the agent made (audit trail). Empty for non-agentic providers. */
  trace: ToolTraceEntry[];
  citations: CitationCheck;
  meta: { model: string; agentic: boolean; iterations: number; budgetExhausted: boolean; durationMs: number };
}

export interface ToolTraceEntry {
  step: number;
  name: string;
  input: Record<string, unknown>;
  resultPreview: string;
  isError: boolean;
}

export interface CitationCheck {
  total: number;
  verified: number;
  /** Citations whose file or line does not exist in the workspace. */
  invalid: string[];
}

export interface AnalysisReport {
  summary: string;
  projectInventory: string;
  srUnderstanding: string;
  prdMapping: string;
  impactedModules: string;
  reproductionPlan: string;
  rootCauseAnalysis: string;
  fixOptions: string;
  recommendedFix: string;
  implementationPlan: string;
  testPlan: string;
  openQuestions: string;
  finalRecommendation: string;
}

export interface LLMProviderConfig {
  type: 'anthropic' | 'ollama' | 'claude-cli';
  /** Uses the locally installed Claude Code CLI (existing login, no API key). */
  claudeCli?: { model?: string };
  anthropic?: {
    apiKey: string;
    model: string;
  };
  ollama?: {
    baseUrl: string;
    model: string;
  };
}

export interface JiraConfig {
  baseUrl: string;
  username: string;
  apiToken: string;
  /** 'bearer' for PAT (Jira DC/Server); 'basic' for username+password */
  authType: 'bearer' | 'basic';
}

export interface AppSettings {
  llm: LLMProviderConfig;
  jira: JiraConfig;
  /** Absolute path to the DoseWatch reference codebase (read-only). */
  workspacePath: string;
}

export interface JiraComment {
  id: string;
  author: string;
  created: string;
  body: string;
}

export interface JiraLinkedIssue {
  linkType: string;
  key: string;
  summary: string;
  status: string;
  issueType: string;
}

export interface JiraIssue {
  key: string;
  summary: string;
  description: string;
  issueType: string;
  priority: string;
  status: string;
  resolution?: string;
  resolutionDate?: string;
  reporter: string;
  assignee?: string;
  created: string;
  updated: string;
  labels: string[];
  components: string[];
  fixVersions: string[];
  affectsVersions: string[];
  subTasks: { key: string; summary: string; status: string }[];
  attachments: string[];
  linkedIssues: JiraLinkedIssue[];
  comments: JiraComment[];
  /** Custom fields with their real display names as keys */
  namedCustomFields: Record<string, string>;
}

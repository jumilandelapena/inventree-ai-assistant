/**
 * Calls to the plugin's own API (/plugin/inventree-ai/...).
 *
 * InvenTree's API client gives up after five seconds, so a model call is never
 * awaited directly. A job is started, then polled until it is finished.
 */
import type { AxiosInstance } from 'axios';

const BASE = '/plugin/inventree-ai/';

/** How often a running job is polled, and for how long. */
const POLL_FAST_MS = 300;
const POLL_FAST_ROUNDS = 6;
const POLL_MS = 1000;
const POLL_LIMIT_MS = 6 * 60 * 1000;

/** A file can take longer to send than the five seconds of other calls. */
const UPLOAD_TIMEOUT_MS = 2 * 60 * 1000;

export type FeatureInfo = {
  key: string;
  title: string;
  description: string;
  /** Label of the button that starts the feature. */
  action: string;
  /** How the result is shown. */
  view: 'proposal' | 'matches' | 'page' | 'advice';
  can_run: boolean;
  enabled?: boolean;
  model_type?: string;
  /**
   * What the person gives first: nothing, a file attached to the record, an
   * upload, or pasted text (with `accept`: or an attached file instead).
   */
  input?: '' | 'attachment' | 'upload' | 'text';
  /** File types offered in the file picker, such as ".pdf". */
  accept?: string;
  /** For pasted text: what to paste, shown in the empty field. */
  hint?: string;
};

/** One line of a suggestion: what is there now and what is suggested. */
export type ProposalRow = {
  key: string;
  label: string;
  /** `null` when there is no "now" to compare with (a new link, a column). */
  current: string | null;
  proposed: string;
  editable: boolean;
  limit: number | null;
  note: string;
  optional: boolean;
};

/** A person's decision on a suggestion: edited values and rows to leave out. */
export type Decision = {
  values: Record<string, string>;
  skip: string[];
};

/** A part in the result of the duplicate or alternatives check. */
export type Match = {
  part_id: number;
  name: string;
  description: string;
  category: string;
  active: boolean;
  similarity: number;
  verdict: string;
  reasoning: string;
  linked: boolean;
  proposal: number | null;
  in_stock?: number;
};

/** A part found by the search. */
export type SearchHit = {
  part_id: number;
  name: string;
  description: string;
  category: string;
  active: boolean;
  reason: string;
  score: number;
  in_stock: number;
};

/** A part that carries a number read from a label. */
export type ExactHit = {
  part_id: number;
  name: string;
  description: string;
  category: string;
  active: boolean;
  reason: string;
  in_stock: number;
};

/** What was read from a photo of a label. */
export type LabelRead = {
  shows: string;
  part_numbers: string[];
  manufacturer: string;
  quantity: string;
  notes: string;
  confidence: string;
};

/** Values for the form of a new part, taken from a label. */
export type NewPart = {
  name: string;
  description: string;
  keywords: string;
};

/** A file that was uploaded for a feature. */
export type Upload = {
  pk: number;
  kind: string;
  name: string;
  size: number;
};

/** A file attached to a record in InvenTree. */
export type AttachedFile = {
  pk: number;
  name: string;
  size: number;
};

/** A column of the table that answers a question. */
export type AnswerColumn = {
  key: string;
  label: string;
  kind: 'text' | 'path' | 'number' | 'bool' | 'date' | 'choice';
};

/** One record of that table: its id and one cell per column. */
export type AnswerRow = { pk: number; cells: (string | boolean | null)[] };

/** One group of a report and its number. */
export type ReportRow = { label: string; value: number };

/** What every answer to a question holds, whether a list or a report. */
type Answer = {
  question: string;
  /** False when the question could not be turned into something to run. */
  answerable: boolean;
  interpretation: string;
  reasoning: string;
  confidence: string;
  message?: string;
  /** The search or report that ran, in one sentence. */
  ran?: string;
  /** The same as plain data: the checked form. */
  form?: Record<string, unknown>;
  entity?: string;
};

/** A list of records that answers a question. */
export type ListAnswer = Answer & {
  /** InvenTree's name for the kind of record, for links: "part", "stockitem". */
  model?: string;
  columns?: AnswerColumn[];
  rows?: AnswerRow[];
  total?: number;
  shown?: number;
};

/** A figure or a breakdown that answers a question. */
export type ReportAnswer = Answer & {
  title?: string;
  measure?: string;
  group?: string;
  chart?: 'bar' | 'line' | 'share' | 'table';
  /** How many records were counted. */
  records?: number;
  rows?: ReportRow[];
  /** How many groups there are, of which `rows` may hold only the first. */
  groups?: number;
  /** The number over all records, when the groups add up to it. */
  total?: number;
  caution?: string;
  /** For a time line: the size of its steps, such as "month". */
  steps?: string;
  /** For a time line: true when older steps exist that are not shown. */
  cut?: boolean;
};

/** How much a finding of an advice feature matters. */
export type Level = 'high' | 'medium' | 'low';

/** A record a finding points at: InvenTree's name for its kind, and its id. */
export type RecordLink = { model: string; pk: number };

/** One line below a finding, such as a part a build order waits for. */
export type AdviceItem = {
  label: string;
  link: RecordLink | null;
  level: Level;
  text: string;
};

/** One finding of an advice feature. */
export type Finding = {
  key: string;
  level: Level;
  title: string;
  link: RecordLink | null;
  /** The numbers, stated by the software. */
  reason: string;
  /** What they mean, in the model's words. Empty when it was left out. */
  note: string;
  /** Label and value pairs, in the order they are shown. */
  figures: [string, string][];
  /** A group to filter by, such as the supplier. */
  tag: string;
  items: AdviceItem[];
};

/** The result of an advice feature: findings the software worked out. */
export type Advice = {
  headline: string;
  summary: string;
  findings: Finding[];
  /** How many findings there are, of which `findings` may hold only the first. */
  found: number;
  listed: number;
  checked: number;
  /** How the numbers were worked out. */
  basis: string[];
  /** What this person may not view and was therefore not counted. */
  left_out: string[];
  /** Sentences of the model that the number check threw away. */
  dropped: number;
  /** Suggested purchase orders, as ids of suggestions. */
  proposals?: number[];
  can_order?: boolean;
  /** For one record: how serious it is as a whole. */
  level?: Level;
  /** Facts about the whole, such as a quote's number and date. */
  figures?: [string, string][];
};

/** A label or report template that was drafted from a request. */
export type TemplateDraft = {
  /** False when no draft came back, or it broke a rule and was thrown away. */
  drafted: boolean;
  kind: 'label' | 'report';
  record_type: string;
  request: string;
  confidence: string;
  /** Why there is no draft. */
  message?: string;
  /** The rules the draft broke. */
  problems?: string[];
  template?: string;
  explanation?: string;
  /** Likely mistakes that came with the draft. */
  warnings?: string[];
  /** The names it reads from InvenTree, such as "part.name". */
  reads?: string[];
  lines?: number;
  /** True when the draft is the template that was in the editor. */
  same?: boolean;
};

export type ProposalStatus =
  | 'pending'
  | 'approved'
  | 'rejected'
  | 'superseded'
  | 'failed';

export type Proposal = {
  pk: number;
  feature: string;
  kind: string;
  title: string;
  summary: string;
  confidence: string;
  model_type: string;
  model_id: number;
  rows: ProposalRow[];
  /** What approving did, such as the import it prepared. */
  applied?: {
    import_session?: number;
    lines?: number;
    /** An order that approving created, and its reference. */
    purchase_order?: number;
    sales_order?: number;
    reference?: string;
    /** Supplier parts and new parts that approving created. */
    supplier_parts?: number[];
    parts?: number[];
    /** How many lines of a return order got an outcome. */
    decided?: number;
    /** How many lines of a purchase order were received, and the stock made. */
    received?: number;
    stock_items?: number[];
  } | null;
  status: ProposalStatus;
  error: string;
  created: string;
  created_by: string | null;
  decided: string | null;
  decided_by: string | null;
  can_decide: boolean;
};

export type Job = {
  pk: number;
  feature: string;
  status: 'queued' | 'running' | 'done' | 'error';
  result:
    | ({
        proposal?: number | null;
        message?: string;
        reasoning?: string;
        confidence?: string;
        summary?: string;
        matches?: Match[];
        ruled_out?: number;
        query?: string;
        interpretation?: string;
        results?: SearchHit[];
        considered?: number;
        read?: LabelRead;
        exact?: ExactHit[];
        new_part?: NewPart | null;
        can_create?: boolean;
        document?: { name: string; pages: number; title: string };
        lines?: number;
        skipped_lines?: number;
      } & Partial<Advice>)
    | null;
  error_code: string;
  error: string;
  backend: string;
  llm_model: string;
  proposals: Proposal[];
};

/** One thing the assistant looked up, or prepared, to answer a message. */
export type ChatStep = {
  tool: string;
  /** What it did, in words: "Read part 605". */
  label: string;
  ok: boolean;
  /** What came back, in one sentence. */
  summary: string;
};

/** A message of a conversation, with its suggestions as they stand now. */
export type ChatMessage = {
  pk: number;
  role: 'user' | 'assistant';
  text: string;
  steps: ChatStep[];
  proposals: Proposal[];
  /** Why an answer ended early: "steps", "budget", "refused", "cut" or "error". */
  stopped: string;
  backend: string;
  created: string | null;
};

/** A conversation in the list. */
export type ChatSummary = {
  pk: number;
  title: string;
  updated: string;
  messages: number;
};

/** A conversation with its messages. */
export type ChatSession = {
  pk: number;
  title: string;
  updated: string;
  messages: ChatMessage[];
  /** True when it is long enough: a new one has to be started. */
  full: boolean;
};

export type Status = {
  enabled: boolean;
  version: string;
  backend: 'mock' | 'anthropic';
  model: string;
  features: FeatureInfo[];
  pending_proposals?: number;
  budget_reached?: boolean;
};

export type UsageRow = {
  feature: string;
  /** The feature's name as people see it. */
  title: string;
  backend: string;
  llm_model: string;
  calls: number;
  /** Calls that did not end in a usable answer. */
  failed: number;
  input_tokens: number;
  output_tokens: number;
  cache_write_tokens: number;
  cache_read_tokens: number;
  cost_usd: string | number | null;
};

export type UsageDay = {
  /** YYYY-MM-DD */
  day: string;
  calls: number;
  cost_usd: string | number;
};

export type UsageOutcome = { outcome: string; label: string; calls: number };

export type Usage = {
  /** First day of the month shown, YYYY-MM-DD. */
  month: string;
  /** The same month as YYYY-MM. */
  month_key: string;
  is_current: boolean;
  /** The months that can be shown, newest first, as YYYY-MM. */
  months: string[];
  totals: {
    calls: number;
    failed: number;
    /** Calls of a model that has no price in the price table. */
    unpriced: number;
    input_tokens: number;
    output_tokens: number;
    cache_write_tokens: number;
    cache_read_tokens: number;
    /** The part of all input that came from the prompt cache, 0 to 1. */
    cached_share: number | null;
    cost_usd: string | number;
  };
  by_feature: UsageRow[];
  by_day: UsageDay[];
  outcomes: UsageOutcome[];
  /** Always the budget of the current month. */
  budget: {
    cap_usd: string | number;
    spent_usd: string | number;
    reached: boolean;
  };
};

/** A readable message from a failed API call. */
export function errorMessage(error: any): string {
  const data = error?.response?.data;
  if (typeof data?.detail === 'string') {
    return data.detail;
  }
  if (data && typeof data === 'object') {
    const parts = Object.entries(data).map(([field, value]) => {
      const text = Array.isArray(value) ? value.join(' ') : String(value);
      return field === 'non_field_errors' ? text : `${field}: ${text}`;
    });
    if (parts.length > 0) {
      return parts.join(' ');
    }
  }
  if (error?.code === 'ECONNABORTED') {
    return 'The server took too long to answer. Is the background worker running?';
  }
  return error?.message ?? 'Something went wrong.';
}

/** The result of an advice feature, when a job's result is one. */
export function asAdvice(result: Job['result']): Advice | null {
  if (!result || !Array.isArray(result.findings)) {
    return null;
  }
  return result as Advice;
}

export async function getStatus(api: AxiosInstance): Promise<Status> {
  return (await api.get(`${BASE}status/`)).data;
}

/** Usage of one month (YYYY-MM). Nothing means the current month. */
export async function getUsage(
  api: AxiosInstance,
  month?: string
): Promise<Usage> {
  const params = month ? { month } : undefined;
  return (await api.get(`${BASE}usage/`, { params })).data;
}

export async function startJob(
  api: AxiosInstance,
  feature: string,
  modelId: number | null,
  params: Record<string, unknown> = {}
): Promise<Job> {
  return (
    await api.post(`${BASE}jobs/`, { feature, model_id: modelId, params })
  ).data;
}

/** Send a file for a feature that reads one. The answer holds the id a job is started with. */
export async function uploadFile(
  api: AxiosInstance,
  feature: string,
  file: File
): Promise<Upload> {
  const form = new FormData();
  form.append('feature', feature);
  form.append('file', file);
  return (
    await api.post(`${BASE}uploads/`, form, {
      headers: { 'Content-Type': 'multipart/form-data' },
      timeout: UPLOAD_TIMEOUT_MS
    })
  ).data;
}

/** Files attached to a record whose name ends in the given extension (".pdf"). */
export async function listAttachedFiles(
  api: AxiosInstance,
  modelType: string,
  modelId: number,
  extension: string
): Promise<AttachedFile[]> {
  const data = (
    await api.get('/api/attachment/', {
      params: { model_type: modelType, model_id: modelId }
    })
  ).data;
  const rows: any[] = Array.isArray(data) ? data : (data?.results ?? []);
  const wanted = extension.toLowerCase();
  return rows
    .map((row) => ({
      pk: Number(row.pk),
      // Links to web pages have no file: they are never fetched.
      name: String(row.filename || row.attachment || '')
        .split('/')
        .pop() as string,
      size: Number(row.file_size ?? 0)
    }))
    .filter((row) => row.name.toLowerCase().endsWith(wanted));
}

function isFinished(job: Job): boolean {
  return job.status === 'done' || job.status === 'error';
}

/**
 * Poll a job until it is done or has failed.
 * `isCancelled` lets the caller stop polling when its component goes away.
 */
export async function waitForJob(
  api: AxiosInstance,
  job: Job,
  isCancelled: () => boolean
): Promise<Job> {
  const started = Date.now();
  let current = job;
  let rounds = 0;
  while (!isFinished(current)) {
    if (isCancelled()) {
      return current;
    }
    if (Date.now() - started > POLL_LIMIT_MS) {
      throw new Error('The job is taking too long. Please try again later.');
    }
    // Most jobs are done within a second or two: look often at first.
    const wait = rounds < POLL_FAST_ROUNDS ? POLL_FAST_MS : POLL_MS;
    rounds += 1;
    await new Promise((resolve) => setTimeout(resolve, wait));
    current = (await api.get(`${BASE}jobs/${job.pk}/`)).data;
  }
  return current;
}

/**
 * The conversation a finished chat job wrote into. The job holds ids only:
 * what was said is read from the conversation, and is stored nowhere else.
 */
export function chatOfJob(job: Job): number | null {
  const result = job.result as unknown as { session?: number } | null;
  return job.status === 'done' && result?.session ? result.session : null;
}

/** The conversations of the person who is signed in, the latest first. */
export async function listChats(api: AxiosInstance): Promise<ChatSummary[]> {
  return (await api.get(`${BASE}chat/`)).data;
}

export async function getChat(
  api: AxiosInstance,
  id: number
): Promise<ChatSession> {
  return (await api.get(`${BASE}chat/${id}/`)).data;
}

export async function deleteChat(api: AxiosInstance, id: number) {
  await api.delete(`${BASE}chat/${id}/`);
}

export async function listProposals(
  api: AxiosInstance,
  modelType: string,
  modelId: number | null,
  status?: ProposalStatus
): Promise<Proposal[]> {
  const params: Record<string, string | number> = { model_type: modelType };
  if (modelId !== null) {
    params.model_id = modelId;
  }
  if (status) {
    params.status = status;
  }
  return (await api.get(`${BASE}proposals/`, { params })).data;
}

export async function approveProposal(
  api: AxiosInstance,
  id: number,
  decision: Decision
): Promise<Proposal> {
  return (await api.post(`${BASE}proposals/${id}/approve/`, decision)).data;
}

export async function rejectProposal(
  api: AxiosInstance,
  id: number
): Promise<Proposal> {
  return (await api.post(`${BASE}proposals/${id}/reject/`, {})).data;
}

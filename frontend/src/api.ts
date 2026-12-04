/**
 * Calls to the plugin's own API (/plugin/inventree-ai/...).
 *
 * InvenTree's API client gives up after five seconds, so a model call is never
 * awaited directly. A job is started, then polled until it is finished.
 */
import type { AxiosInstance } from 'axios';

const BASE = '/plugin/inventree-ai/';

/** How often a running job is polled, and for how long. */
const POLL_MS = 1000;
const POLL_LIMIT_MS = 6 * 60 * 1000;

export type FeatureInfo = {
  key: string;
  title: string;
  description: string;
  can_run: boolean;
  enabled?: boolean;
  model_type?: string;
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
  payload: Record<string, string>;
  current: Record<string, string>;
  applied: Record<string, string> | null;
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
  result: {
    proposal: number | null;
    message?: string;
    reasoning?: string;
    confidence?: string;
  } | null;
  error_code: string;
  error: string;
  backend: string;
  llm_model: string;
  proposals: Proposal[];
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
  backend: string;
  llm_model: string;
  calls: number;
  input_tokens: number;
  output_tokens: number;
  cache_read_tokens: number;
  cost_usd: string | number | null;
};

export type Usage = {
  month: string;
  totals: {
    calls: number;
    input_tokens: number;
    output_tokens: number;
    cache_write_tokens: number;
    cache_read_tokens: number;
    cost_usd: string | number;
  };
  by_feature: UsageRow[];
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

export async function getStatus(api: AxiosInstance): Promise<Status> {
  return (await api.get(`${BASE}status/`)).data;
}

export async function getUsage(api: AxiosInstance): Promise<Usage> {
  return (await api.get(`${BASE}usage/`)).data;
}

export async function startJob(
  api: AxiosInstance,
  feature: string,
  modelId: number
): Promise<Job> {
  return (await api.post(`${BASE}jobs/`, { feature, model_id: modelId })).data;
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
  while (!isFinished(current)) {
    if (isCancelled()) {
      return current;
    }
    if (Date.now() - started > POLL_LIMIT_MS) {
      throw new Error('The job is taking too long. Please try again later.');
    }
    await new Promise((resolve) => setTimeout(resolve, POLL_MS));
    current = (await api.get(`${BASE}jobs/${job.pk}/`)).data;
  }
  return current;
}

export async function listProposals(
  api: AxiosInstance,
  modelType: string,
  modelId: number,
  status?: ProposalStatus
): Promise<Proposal[]> {
  const params: Record<string, string | number> = {
    model_type: modelType,
    model_id: modelId
  };
  if (status) {
    params.status = status;
  }
  return (await api.get(`${BASE}proposals/`, { params })).data;
}

export async function approveProposal(
  api: AxiosInstance,
  id: number,
  payload: Record<string, string>
): Promise<Proposal> {
  return (await api.post(`${BASE}proposals/${id}/approve/`, { payload })).data;
}

export async function rejectProposal(
  api: AxiosInstance,
  id: number
): Promise<Proposal> {
  return (await api.post(`${BASE}proposals/${id}/reject/`, {})).data;
}

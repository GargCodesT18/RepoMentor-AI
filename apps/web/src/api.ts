import type { Answer, Guide, Graph, Impact, Investigation, Job, Metadata, SourceAddress, SourceExcerpt, Target } from './contracts';

type Details = string | { msg: string }[];

export function errorMessage(detail: Details | undefined, status: number) {
  return typeof detail === 'string' ? detail : detail?.[0]?.msg ?? `Request failed (HTTP ${status}).`;
}

async function request<T>(path: string, body?: unknown, signal?: AbortSignal): Promise<T> {
  const response = await fetch(`/api${path}`, {
    signal,
    ...(body !== undefined && {
      method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body),
    }),
  });
  if (!response.ok) {
    const content = await response.json().catch(() => null) as { detail?: Details } | null;
    throw new Error(errorMessage(content?.detail, response.status));
  }
  return await response.json() as T;
}

const snapshot = (id: string) => `/snapshots/${encodeURIComponent(id)}`;
export const api = {
  submit: (url: string, revision?: string) => request<Job>('/jobs', {url, revision}),
  jobs: () => request<Job[]>('/jobs'),
  job: (id: string, signal?: AbortSignal) => request<Job>(`/jobs/${id}`, undefined, signal),
  cancel: (id: string) => request<Job>(`/jobs/${id}/cancel`, {}),
  guide: (id: string) => request<Guide>(`${snapshot(id)}/guide`),
  metadata: (id: string) => request<Metadata>(`${snapshot(id)}?summary=true`),
  targets: (id: string, q: string, signal?: AbortSignal) => request<Target[]>(`${snapshot(id)}/targets?${new URLSearchParams({q})}`, undefined, signal),
  graph: (id: string, filters: Record<string, string>, signal?: AbortSignal) => request<Graph>(`${snapshot(id)}/graph?${new URLSearchParams(filters)}`, undefined, signal),
  source: (id: string, address: SourceAddress, start: number, end: number, signal?: AbortSignal) => {
    const query = new URLSearchParams({path: address.path, start: String(start), end: String(end)});
    if (address.cell) query.set('cell', String(address.cell));
    return request<SourceExcerpt>(`${snapshot(id)}/source?${query}`, undefined, signal);
  },
  impact: (id: string, body: {target?: string; patch?: string; line?: number; hops: number}) => request<Impact>(`${snapshot(id)}/impact`, body),
  investigate: (id: string, body: {symptom: string; suspected: string[]}) => request<Investigation>(`${snapshot(id)}/investigate`, body),
  explain: (id: string, body: {question: string; hosted_consent: boolean; semantic: boolean}) => request<Answer>(`${snapshot(id)}/explain`, body),
  report: (id: string, format: 'json' | 'html') => `/api${snapshot(id)}/export?format=${format}`,
};

export function downloadJson(name: string, data: unknown) {
  const url = URL.createObjectURL(new Blob([JSON.stringify(data, null, 2)], {type: 'application/json'}));
  const link = document.createElement('a');
  link.href = url;
  link.download = name;
  link.click();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}

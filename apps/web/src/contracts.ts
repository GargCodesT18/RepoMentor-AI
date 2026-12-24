export interface Snapshot { repository_id: string; snapshot_id: string; revision: string | null }
export interface ReadingPoint { path: string; line: number; reason: string }
export interface Guide {
  snapshot_id: string; summary: string; technologies: string[];
  entries: ReadingPoint[]; reading_order: ReadingPoint[]; files: string[];
}
export interface Job {
  id: string; url: string; revision: string | null;
  status: 'queued' | 'running' | 'completed' | 'failed' | 'cancelled';
  stage: string; progress: number; created_at: string; updated_at: string;
  error: string | null; cancel_requested: boolean; cached: boolean;
}
export interface Entity { id: string; name: string; path: string; kind: string }
export interface Evidence {
  readable?: boolean;
  id: string; path: string; start_line: number | null; end_line: number | null;
  cell: number | null; kind: string; detail: string;
}
export interface SourceAddress { path: string; line?: number; end?: number; cell?: number }
export interface SourceExcerpt { path: string; start: number; end: number; total: number; cell: number | null; lines: string[] }
export interface Target { entity: Entity; line: number | null }
export interface GraphNode {
  entity: Entity; location: { path: string; line: number; end_line: number };
  language: string; incoming: number; outgoing: number; risk: number; bottleneck: number; cycle: boolean;
}
export interface GraphEdge {
  source: string; target: string;
  evidence: { location: {path: string; line: number; end_line: number}; expression: string; kind: string; conditional: boolean }[];
}
export interface Graph {
  nodes: GraphNode[]; edges: GraphEdge[]; incident: GraphEdge[];
  total: number; total_edges: number; incident_total: number; matching_edges: number;
}
export interface ArchitectureFinding {
  path: string; score: number; factors: Record<string, number>; imports: number; reverse_dependencies: number;
  decision_points: number; cycle: string[]; betweenness: number; evidence: Evidence[];
}
export interface Evolution {
  commits_seen: number; commits_compared: number; shallow: boolean; skipped_cochange_commits: number;
  monthly_commits: Record<string, number>; limitations: string[];
  hotspots: {path: string; commits: number; recent_commits: number; decision_points: number; score: number; months: Record<string,number>; evidence: Evidence[]}[];
  co_changes: {left: string; right: string; commits: number; evidence: Evidence[]}[];
}
export interface Metadata {
  limitations?: string[];
  owner: string; name: string; url: string; snapshot: Snapshot;
  structure: { files: number; directories: number; languages: Record<string, number>; counted_text_lines: number; file_status: Record<string, number> };
  schema_version: string;
  metrics: { parsed_modules: number; parse_issues: number; symbols_by_kind: Record<string, number>; decision_points: number };
  analyzer_version: string | null;
  analysis_current: boolean;
  coverage: null | {
    by_language: Record<string, {supported: number; parsed: number; partial: number; failed: number; excluded: number}>;
    excluded_files: number; unresolved_dependencies: number; ambiguous_dependencies: number;
  };
  imports: number; module_edges: number; call_edges: number; cycles: number;
  architecture: { findings: ArchitectureFinding[]; limitations: string[] };
  evolution: Evolution; hosted_enabled: boolean; semantic_enabled: boolean;
}
export interface Trace {root: string; steps: {source: string; target: string; relation: string; evidence: Evidence[]}[]}
export interface ImpactItem {
  entity: Entity; priority: number; distance: number; confidence: string; reason: string;
  uncertain_relationships: number; evidence: Evidence[]; path: Trace;
}
export interface Impact {
  changed: Entity[]; affected: ImpactItem[]; tests: ImpactItem[];
  unmapped: string[]; truncated: boolean; limitations: string[];
}
export interface Investigation {
  observations: Evidence[]; findings: {entity: Entity; score: number; reason: string; evidence: Evidence[]; path: Trace}[];
  unmatched_frames: number; truncated: boolean; limitations: string[];
}
export interface Answer {
  summary?: string; trace?: string[];
  retrieval: {
    mode: 'lexical' | 'hybrid'; indexed_chunks: number; context_bytes: number; limitations: string[];
    hits: {chunk: {id: string; source: Evidence; text: string}; lexical: number; semantic: number; graph: number; graph_evidence: Evidence[]; score: number}[];
  };
  explanation: null | {
    mode: string; status: string; evidence: Evidence[];
    interpretation: null | {claims: {statement: string; citations: string[]}[]; uncertainty: string};
  };
}

// Typed client for the read-only API.

export interface SourceRun {
  source: string;
  identifier_searched: number;
  title_searched: number;
  title_eligible: number;
  evidence: number;
  complete: boolean;
  stopped_reason: string;
  running?: boolean;
}

export interface Status {
  records: number;
  records_source: "live" | "sample" | "none";
  harvested_at: string | null;
  reuse_sources: SourceRun[];
}

export interface ResourceReuse {
  handle: string;
  title: string;
  url: string;
  resource_type: string;
  languages: string[];
  works: number;
  high_works: number;
  medium_works: number;
  low_works: number;
}

export interface MentionWork {
  title: string;
  year: number | null;
  link: string;
}

export interface UnlinkedReason {
  reason: "collection" | "withdrawn" | "not_yet_checked" | "no_public_record";
  label: string;
  count: number;
  works: { title: string; year: number | null; link: string; cites: string[] }[];
}

export interface ReuseSummary {
  key_findings: string[];
  search_complete: boolean;
  low_confidence_matches: number;
  unlinked: { count: number; percent_of_mentions: number; linked_count: number; reasons: UnlinkedReason[] };
  total_resources: number;
  resources_with_evidence: number;
  percent_with_evidence: number;
  resources_with_high_confidence: number;
  distinct_works: number;
  evidence_items: number;
  repository_mentions: { count: number; in_title_or_abstract: number; works: MentionWork[] };
  sources: SourceRun[];
  top: ResourceReuse[];
  resources: ResourceReuse[];
}

export interface EvidenceMatch {
  source: string;
  matched_on: string;
  matched_text: string;
  evidence: string;
  note: string;
}

export interface CitingWork {
  work_id: string;
  title: string;
  year: number | null;
  link: string;
  confidence: "high" | "medium" | "low";
  matches: EvidenceMatch[];
}

export interface ReuseDetail {
  handle: string;
  title: string;
  url: string;
  works: CitingWork[];
}

export interface RuleFailure {
  rule_id: string;
  label: string;
  severity: "mandatory" | "recommended";
  fix: string;
  count: number;
  percent: number;
}

export interface MetadataHealth {
  records: number;
  average_score: number;
  mandatory_complete: number;
  mandatory_complete_percent: number;
  score_bands: Record<string, number>;
  failures: RuleFailure[];
  records_list: { handle: string; title: string; url: string; score: number; missing: string[] }[];
}

export interface Coverage {
  languages: { code: string; name: string; total: number }[];
  types: { name: string; label: string; total: number }[];
  matrix: Record<string, Record<string, number>>;
  no_official_language: number;
  gaps: {
    language: string;
    resource_type: string;
    count: number;
    best_language: string;
    best_count: number;
    shortfall: number;
  }[];
}

async function get<T>(path: string): Promise<T> {
  const response = await fetch(path);
  if (!response.ok) throw new Error(`${path} returned ${response.status}`);
  return (await response.json()) as T;
}

export const api = {
  status: () => get<Status>("/api/status"),
  reuse: () => get<ReuseSummary>("/api/reuse"),
  reuseFor: (handle: string) => get<ReuseDetail>(`/api/reuse/${handle}`),
  metadataHealth: () => get<MetadataHealth>("/api/metadata-health"),
  coverage: () => get<Coverage>("/api/coverage"),
  fixListUrl: "/api/metadata-health/fix-list.csv",
};

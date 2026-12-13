/** 动态本体扩展治理与国标日期审计 API 客户端 */
import http from "@/utils/http";

export interface OntologyEvidence {
  source_id: string;
  field: string;
  excerpt: string;
  doc_sha256: string;
}

export interface OntologyProposal {
  proposal_id: string;
  kind: "entity_type" | "relation_type" | "property_key";
  name: string;
  status: "pending" | "approved" | "rejected";
  rationale: string;
  evidence: OntologyEvidence[];
  first_seen: string;
  last_seen: string;
  occurrences: number;
  reviewer: string;
  reviewed_at: string;
}

export interface OntologyDictGroup {
  entity_types: string[];
  relation_types: string[];
  property_keys: string[];
}

export interface OntologyRegistryResponse {
  ok: boolean;
  fixed: OntologyDictGroup;
  approved: OntologyDictGroup;
  active: OntologyDictGroup;
}

export interface OntologyProposalListResponse {
  ok: boolean;
  counts: {
    total: number;
    pending: number;
    approved: number;
    rejected: number;
  };
  proposals: OntologyProposal[];
}

export interface StandardAuditItem {
  rule_id: string;
  rule_name: string;
  spec_ref?: string;
  topic?: string;
  as_of: string;
  usable: boolean;
  state: "current" | "not_yet_effective" | "repealed" | "gap";
  standard?: {
    code: string;
    title: string;
    effective: string;
    replaced_by?: string | null;
  } | null;
  clause_level: string;
  may_claim_compliance: boolean;
  message: string;
}

export interface StandardAuditResponse {
  ok: boolean;
  as_of: string;
  counts: {
    total: number;
    usable: number;
    blocked: number;
    gaps: number;
    clause_level_unverified: number;
  };
  results: StandardAuditItem[];
}

export async function getOntologyRegistry(): Promise<OntologyRegistryResponse> {
  const res = await http.get<OntologyRegistryResponse>("/knowledge-graph/ontology/registry");
  return res.data;
}

export async function listOntologyProposals(
  status: "all" | "pending" | "approved" | "rejected" = "all",
  kind = "",
): Promise<OntologyProposalListResponse> {
  const res = await http.get<OntologyProposalListResponse>("/knowledge-graph/ontology/proposals", {
    params: { status, kind },
  });
  return res.data;
}

export async function scanOntologyCandidate(
  candidate: Record<string, unknown>,
  sourceId: string,
  docSha256 = "",
): Promise<{ ok: boolean; detected: number; proposals: OntologyProposal[] }> {
  const res = await http.post("/knowledge-graph/ontology/proposals/scan", {
    candidate,
    source_id: sourceId,
    doc_sha256: docSha256,
  });
  return res.data;
}

export async function approveOntologyProposal(
  proposalId: string,
): Promise<{ ok: boolean; changed: boolean; proposal: OntologyProposal }> {
  const res = await http.post(`/knowledge-graph/ontology/proposals/${proposalId}/approve`);
  return res.data;
}

export async function rejectOntologyProposal(
  proposalId: string,
  reason: string,
): Promise<{ ok: boolean; changed: boolean; proposal: OntologyProposal }> {
  const res = await http.post(`/knowledge-graph/ontology/proposals/${proposalId}/reject`, {
    reason,
  });
  return res.data;
}

export async function auditNationalStandards(asOf?: string): Promise<StandardAuditResponse> {
  const res = await http.get<StandardAuditResponse>("/knowledge-graph/standards/audit", {
    params: asOf ? { as_of: asOf } : undefined,
  });
  return res.data;
}

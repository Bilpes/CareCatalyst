export const API_URL =
  process.env.NEXT_PUBLIC_API_URL ?? "http://localhost:8000";

export class ApiError extends Error {
  status: number;
  code: string;
  details?: unknown;

  constructor(status: number, code: string, message: string, details?: unknown) {
    super(message);
    this.status = status;
    this.code = code;
    this.details = details;
  }
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const response = await fetch(`${API_URL}${path}`, {
    credentials: "include",
    headers: init?.body instanceof FormData ? undefined : { "Content-Type": "application/json" },
    ...init,
  });
  if (response.status === 204) {
    return undefined as T;
  }
  const body = await response.json().catch(() => null);
  if (!response.ok) {
    const error = body?.error;
    throw new ApiError(
      response.status,
      error?.code ?? "http_error",
      error?.message ?? `Request failed (${response.status})`,
      error?.details,
    );
  }
  return body as T;
}

export interface User {
  id: string;
  email: string;
  full_name: string;
  roles: string[];
  permissions: string[];
}

export interface Opportunity {
  id: string;
  title: string;
  description: string | null;
  client_name: string | null;
  stage: string;
  confidentiality: string;
  owner_user_id: string | null;
  deadline: string | null;
  blocked_reason: string | null;
  blocked_next_action: string | null;
  version: number;
  created_at: string;
  updated_at: string;
}

export interface OpportunityDetail {
  opportunity: Opportunity;
  allowed_transitions: string[];
}

export interface Document {
  id: string;
  opportunity_id: string;
  original_filename: string;
  content_hash: string;
  size_bytes: number;
  mime_type: string | null;
  file_extension: string;
  classification: string;
  extraction_status: string;
  version: number;
  created_at: string;
}

export interface UploadResponse {
  document: Document;
  duplicate_detected: boolean;
  job_id: string | null;
  note: string;
}

export interface Approval {
  id: string;
  action_key: string;
  artefact_type: string;
  artefact_id: string;
  artefact_version: number;
  requested_by: string;
  status: string;
  decided_by: string | null;
  decision: string | null;
  comments: string | null;
  decided_at: string | null;
  created_at: string;
}

export interface AuditEvent {
  id: number;
  occurred_at: string;
  actor_type: string;
  actor_id: string | null;
  action: string;
  target_type: string | null;
  target_id: string | null;
  outcome: string;
  correlation_id: string | null;
  details: string | null;
}

export const api = {
  async login(email: string, password: string): Promise<User> {
    return request<User>("/api/auth/login", {
      method: "POST",
      body: JSON.stringify({ email, password }),
    });
  },
  async logout(): Promise<void> {
    await request("/api/auth/logout", { method: "POST" });
  },
  async me(): Promise<User> {
    return request<User>("/api/auth/me");
  },
  async listOpportunities(): Promise<Opportunity[]> {
    return request<Opportunity[]>("/api/opportunities");
  },
  async createOpportunity(payload: {
    title: string;
    description?: string;
    client_name?: string;
    deadline?: string;
    confidentiality?: string;
  }): Promise<Opportunity> {
    return request<Opportunity>("/api/opportunities", {
      method: "POST",
      body: JSON.stringify(payload),
    });
  },
  async getOpportunity(id: string): Promise<OpportunityDetail> {
    return request<OpportunityDetail>(`/api/opportunities/${id}`);
  },
  async updateOpportunity(
    id: string,
    payload: Partial<Pick<Opportunity, "title" | "description" | "deadline" | "confidentiality">>,
  ): Promise<Opportunity> {
    return request<Opportunity>(`/api/opportunities/${id}`, {
      method: "PATCH",
      body: JSON.stringify(payload),
    });
  },
  async transition(
    id: string,
    payload: { to_stage: string; reason?: string; owner?: string; next_action?: string; comments?: string },
  ): Promise<Opportunity> {
    return request<Opportunity>(`/api/opportunities/${id}/transitions`, {
      method: "POST",
      body: JSON.stringify(payload),
    });
  },
  async listDocuments(opportunityId: string): Promise<Document[]> {
    return request<Document[]>(`/api/opportunities/${opportunityId}/documents`);
  },
  async uploadDocument(
    opportunityId: string,
    file: File,
    classification?: string,
  ): Promise<UploadResponse> {
    const form = new FormData();
    form.append("file", file);
    if (classification) {
      form.append("classification", classification);
    }
    return request<UploadResponse>(
      `/api/opportunities/${opportunityId}/documents`,
      { method: "POST", body: form },
    );
  },
  downloadDocumentUrl(documentId: string): string {
    return `${API_URL}/api/documents/${documentId}/download`;
  },
  async listApprovals(status?: string): Promise<Approval[]> {
    const query = status ? `?status=${status}` : "";
    return request<Approval[]>(`/api/approvals${query}`);
  },
  async requestApproval(payload: {
    action_key: string;
    artefact_type: string;
    artefact_id: string;
  }): Promise<Approval> {
    return request<Approval>("/api/approvals", {
      method: "POST",
      body: JSON.stringify(payload),
    });
  },
  async decideApproval(
    id: string,
    decision: "approved" | "rejected",
    comments?: string,
  ): Promise<Approval> {
    return request<Approval>(`/api/approvals/${id}/decide`, {
      method: "POST",
      body: JSON.stringify({ decision, comments }),
    });
  },
  async listAudit(opportunityId: string): Promise<AuditEvent[]> {
    return request<AuditEvent[]>(`/api/opportunities/${opportunityId}/audit`);
  },
};

export function formatBytes(bytes: number): string {
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
}

export function formatDate(iso: string | null): string {
  if (!iso) return "—";
  return new Date(iso).toLocaleString("en-GB", {
    dateStyle: "medium",
    timeStyle: "short",
  });
}

"use client";

import { useCallback, useEffect, useState } from "react";
import { useParams, useRouter } from "next/navigation";
import Nav from "@/components/Nav";
import {
  api,
  formatBytes,
  formatDate,
  type Approval,
  type AuditEvent,
  type Document,
  type OpportunityDetail,
} from "@/lib/api";

export default function OpportunityPage() {
  const params = useParams<{ id: string }>();
  const router = useRouter();
  const [detail, setDetail] = useState<OpportunityDetail | null>(null);
  const [documents, setDocuments] = useState<Document[]>([]);
  const [audit, setAudit] = useState<AuditEvent[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [info, setInfo] = useState<string | null>(null);
  const [uploading, setUploading] = useState(false);

  const [targetStage, setTargetStage] = useState("");
  const [reason, setReason] = useState("");
  const [owner, setOwner] = useState("");
  const [nextAction, setNextAction] = useState("");

  const load = useCallback(async () => {
    try {
      const detail = await api.getOpportunity(params.id);
      setDetail(detail);
      setTargetStage(detail.allowed_transitions[0] ?? "");
      setDocuments(await api.listDocuments(params.id));
      api
        .listAudit(params.id)
        .then(setAudit)
        .catch(() => setAudit(null)); // permission-gated
    } catch (err) {
      if ((err as { status?: number }).status === 401) {
        router.replace("/login");
        return;
      }
      setError(err instanceof Error ? err.message : "Failed to load opportunity");
    }
  }, [params.id, router]);

  useEffect(() => {
    void load();
  }, [load]);

  async function transition() {
    if (!detail) return;
    setError(null);
    try {
      await api.transition(detail.opportunity.id, {
        to_stage: targetStage,
        reason: reason || undefined,
        owner: owner || undefined,
        next_action: nextAction || undefined,
      });
      setReason("");
      setOwner("");
      setNextAction("");
      await load();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Transition failed");
    }
  }

  async function requestSubmitApproval() {
    if (!detail) return;
    setError(null);
    try {
      const approval: Approval = await api.requestApproval({
        action_key: "opportunity.submit",
        artefact_type: "opportunity",
        artefact_id: detail.opportunity.id,
      });
      setInfo(
        `Approval requested (${approval.id.slice(0, 8)}…). An authorised approver must approve it on the Approvals page before this opportunity can move to Submitted.`,
      );
    } catch (err) {
      setError(err instanceof Error ? err.message : "Approval request failed");
    }
  }

  async function upload(event: React.ChangeEvent<HTMLInputElement>) {
    if (!event.target.files?.length || !detail) return;
    setUploading(true);
    setError(null);
    try {
      const result = await api.uploadDocument(
        detail.opportunity.id,
        event.target.files[0],
      );
      setInfo(
        result.duplicate_detected
          ? "Duplicate detected: identical content was already stored for this opportunity."
          : "Uploaded. Stored immutably and queued for ingestion.",
      );
      await load();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Upload failed");
    } finally {
      setUploading(false);
      event.target.value = "";
    }
  }

  if (!detail) {
    return (
      <>
        <Nav />
        <main className="container">
          {error ? <div className="error-banner">{error}</div> : <p className="muted">Loading…</p>}
        </main>
      </>
    );
  }

  const opportunity = detail.opportunity;
  const isBlockedView = targetStage === "Blocked";

  return (
    <>
      <Nav />
      <main className="container">
        {error && <div className="error-banner">{error}</div>}
        {info && <div className="info-banner">{info}</div>}

        <div className="card">
          <div className="detail-header">
            <div>
              <h2 style={{ margin: "0 0 6px" }}>{opportunity.title}</h2>
              <span className="badge stage">{opportunity.stage}</span>{" "}
              <span className="badge">{opportunity.confidentiality}</span>{" "}
              <span className="muted">version {opportunity.version}</span>
            </div>
            <div className="muted" style={{ textAlign: "right" }}>
              <div>{opportunity.client_name ?? "no account"}</div>
              <div>deadline {opportunity.deadline ?? "—"}</div>
              <div>updated {formatDate(opportunity.updated_at)}</div>
            </div>
          </div>

          {opportunity.description && (
            <p style={{ whiteSpace: "pre-wrap" }}>{opportunity.description}</p>
          )}

          {opportunity.stage === "Blocked" && opportunity.blocked_reason && (
            <div className="error-banner">
              Blocked: {opportunity.blocked_reason}. Next action:{" "}
              {opportunity.blocked_next_action ?? "—"}
            </div>
          )}

          <div className="form-row" style={{ marginTop: 14 }}>
            <div>
              <label htmlFor="stage">Move to stage</label>
              <select
                id="stage"
                value={targetStage}
                onChange={(e) => setTargetStage(e.target.value)}
              >
                {detail.allowed_transitions.map((stage) => (
                  <option key={stage} value={stage}>
                    {stage}
                  </option>
                ))}
              </select>
            </div>
            {isBlockedView && (
              <>
                <div>
                  <label htmlFor="reason">Reason (required for Blocked)</label>
                  <input id="reason" value={reason} onChange={(e) => setReason(e.target.value)} />
                </div>
                <div>
                  <label htmlFor="owner">Owner (required for Blocked)</label>
                  <input id="owner" value={owner} onChange={(e) => setOwner(e.target.value)} />
                </div>
                <div>
                  <label htmlFor="next">Next action (required for Blocked)</label>
                  <input id="next" value={nextAction} onChange={(e) => setNextAction(e.target.value)} />
                </div>
              </>
            )}
            <div style={{ flex: "0 0 auto" }}>
              <button onClick={transition} disabled={!targetStage}>
                Apply
              </button>
            </div>
            {opportunity.stage === "Ready" && (
              <div style={{ flex: "0 0 auto" }}>
                <button className="secondary" onClick={requestSubmitApproval}>
                  Request submit approval
                </button>
              </div>
            )}
          </div>
          <p className="muted">
            Moving to <strong>Submitted</strong> requires an approved
            &ldquo;opportunity.submit&rdquo; approval bound to version{" "}
            {opportunity.version}. Blocked states require a reason, owner and next
            action.
          </p>
        </div>

        <div className="grid-2">
          <div className="card">
            <h2>Documents</h2>
            <input type="file" onChange={upload} disabled={uploading} />
            <p className="muted" style={{ marginTop: 6 }}>
              Allowed: pdf, docx, xlsx, pptx, txt, md, csv — max 50 MB. Files are
              stored immutably with a content hash. Document parsing (text
              extraction, chunking, embeddings) arrives in Phase 2; uploads
              honestly show &ldquo;pending parsing&rdquo;.
            </p>
            {documents.length === 0 ? (
              <p className="muted">No documents uploaded yet.</p>
            ) : (
              <table>
                <thead>
                  <tr>
                    <th>File</th>
                    <th>Status</th>
                    <th>Size</th>
                    <th>Uploaded</th>
                  </tr>
                </thead>
                <tbody>
                  {documents.map((d) => (
                    <tr key={d.id}>
                      <td>
                        <a href={api.downloadDocumentUrl(d.id)}>{d.original_filename}</a>
                        <div className="muted">hash {d.content_hash.slice(0, 12)}…</div>
                      </td>
                      <td>
                        <span className="badge">{d.extraction_status}</span>
                      </td>
                      <td>{formatBytes(d.size_bytes)}</td>
                      <td className="muted">{formatDate(d.created_at)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            )}
          </div>

          <div className="card">
            <h2>Audit trail</h2>
            {audit === null ? (
              <p className="muted">
                Audit visibility requires the audit:read permission.
              </p>
            ) : (
              <ul className="timeline">
                {audit.slice(0, 15).map((event) => (
                  <li key={event.id}>
                    <strong>{event.action}</strong>{" "}
                    <span className={`badge ${event.outcome}`}>{event.outcome}</span>
                    <div className="muted">{formatDate(event.occurred_at)}</div>
                  </li>
                ))}
              </ul>
            )}
          </div>
        </div>
      </main>
    </>
  );
}

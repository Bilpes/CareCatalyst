"use client";

import { useCallback, useEffect, useState } from "react";
import { useRouter } from "next/navigation";
import Link from "next/link";
import Nav from "@/components/Nav";
import { api, formatDate, type Approval } from "@/lib/api";

export default function ApprovalsPage() {
  const router = useRouter();
  const [approvals, setApprovals] = useState<Approval[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [statusFilter, setStatusFilter] = useState("pending");

  const load = useCallback(async () => {
    try {
      setApprovals(await api.listApprovals(statusFilter || undefined));
      setError(null);
    } catch (err) {
      if ((err as { status?: number }).status === 401) {
        router.replace("/login");
        return;
      }
      setError(err instanceof Error ? err.message : "Failed to load approvals");
    }
  }, [router, statusFilter]);

  useEffect(() => {
    void load();
  }, [load]);

  async function decide(approval: Approval, decision: "approved" | "rejected") {
    try {
      await api.decideApproval(approval.id, decision);
      await load();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Decision failed");
    }
  }

  return (
    <>
      <Nav />
      <main className="container">
        {error && <div className="error-banner">{error}</div>}
        <div className="card">
          <div className="detail-header">
            <h2>Approvals</h2>
            <div style={{ minWidth: 200 }}>
              <label htmlFor="status">Status</label>
              <select
                id="status"
                value={statusFilter}
                onChange={(e) => setStatusFilter(e.target.value)}
              >
                <option value="pending">pending</option>
                <option value="approved">approved</option>
                <option value="rejected">rejected</option>
                <option value="cancelled">cancelled</option>
                <option value="">all</option>
              </select>
            </div>
          </div>

          {approvals === null ? (
            <p className="muted">Loading…</p>
          ) : approvals.length === 0 ? (
            <p className="muted">
              No approval requests with this status. On an opportunity page,
              &ldquo;Request submit approval&rdquo; creates one.
            </p>
          ) : (
            <table>
              <thead>
                <tr>
                  <th>Action</th>
                  <th>Artefact</th>
                  <th>Status</th>
                  <th>Requested</th>
                  <th>Decided</th>
                  <th></th>
                </tr>
              </thead>
              <tbody>
                {approvals.map((approval) => (
                  <tr key={approval.id}>
                    <td>{approval.action_key}</td>
                    <td>
                      {approval.artefact_type === "opportunity" ? (
                        <Link href={`/opportunities/${approval.artefact_id}`}>
                          opportunity v{approval.artefact_version}
                        </Link>
                      ) : (
                        `${approval.artefact_type} v${approval.artefact_version}`
                      )}
                    </td>
                    <td>
                      <span className={`badge ${approval.status}`}>
                        {approval.status}
                      </span>
                    </td>
                    <td className="muted">{formatDate(approval.created_at)}</td>
                    <td className="muted">{formatDate(approval.decided_at)}</td>
                    <td>
                      {approval.status === "pending" && (
                        <div className="actions-row">
                          <button onClick={() => decide(approval, "approved")}>
                            Approve
                          </button>
                          <button
                            className="danger"
                            onClick={() => decide(approval, "rejected")}
                          >
                            Reject
                          </button>
                        </div>
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
          <p className="muted" style={{ marginTop: 12 }}>
            Only approvers configured for the action may decide (fail-closed
            policy), and requesters can never approve their own request.
          </p>
        </div>
      </main>
    </>
  );
}

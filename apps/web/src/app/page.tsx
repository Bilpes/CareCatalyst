"use client";

import { useCallback, useEffect, useState } from "react";
import { useRouter } from "next/navigation";
import Link from "next/link";
import Nav from "@/components/Nav";
import { api, formatDate, type Opportunity } from "@/lib/api";

export default function DashboardPage() {
  const router = useRouter();
  const [opportunities, setOpportunities] = useState<Opportunity[] | null>(null);
  const [error, setError] = useState<string | null>(null);

  const [title, setTitle] = useState("");
  const [clientName, setClientName] = useState("");
  const [description, setDescription] = useState("");
  const [deadline, setDeadline] = useState("");
  const [confidentiality, setConfidentiality] = useState("internal");
  const [creating, setCreating] = useState(false);

  const load = useCallback(async () => {
    try {
      setOpportunities(await api.listOpportunities());
      setError(null);
    } catch (err) {
      if (err instanceof Error && "status" in err && (err as { status: number }).status === 401) {
        router.replace("/login");
        return;
      }
      setError(err instanceof Error ? err.message : "Failed to load opportunities");
    }
  }, [router]);

  useEffect(() => {
    void load();
  }, [load]);

  async function create(event: React.FormEvent) {
    event.preventDefault();
    setCreating(true);
    try {
      await api.createOpportunity({
        title,
        client_name: clientName || undefined,
        description: description || undefined,
        deadline: deadline || undefined,
        confidentiality,
      });
      setTitle("");
      setClientName("");
      setDescription("");
      setDeadline("");
      await load();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to create opportunity");
    } finally {
      setCreating(false);
    }
  }

  return (
    <>
      <Nav />
      <main className="container">
        {error && <div className="error-banner">{error}</div>}

        <div className="grid-2">
          <div className="card">
            <h2>New opportunity</h2>
            <form onSubmit={create}>
              <div style={{ marginBottom: 10 }}>
                <label htmlFor="title">Title</label>
                <input
                  id="title"
                  required
                  minLength={3}
                  value={title}
                  onChange={(e) => setTitle(e.target.value)}
                  placeholder="e.g. QA automation platform for retail client"
                />
              </div>
              <div style={{ marginBottom: 10 }}>
                <label htmlFor="client">Client / account</label>
                <input
                  id="client"
                  value={clientName}
                  onChange={(e) => setClientName(e.target.value)}
                  placeholder="Client name (optional)"
                />
              </div>
              <div style={{ marginBottom: 10 }}>
                <label htmlFor="description">Description</label>
                <textarea
                  id="description"
                  rows={3}
                  value={description}
                  onChange={(e) => setDescription(e.target.value)}
                  placeholder="Short context (optional)"
                />
              </div>
              <div className="form-row" style={{ marginBottom: 14 }}>
                <div>
                  <label htmlFor="deadline">Deadline</label>
                  <input
                    id="deadline"
                    type="date"
                    value={deadline}
                    onChange={(e) => setDeadline(e.target.value)}
                  />
                </div>
                <div>
                  <label htmlFor="confidentiality">Confidentiality</label>
                  <select
                    id="confidentiality"
                    value={confidentiality}
                    onChange={(e) => setConfidentiality(e.target.value)}
                  >
                    <option value="public">public</option>
                    <option value="internal">internal</option>
                    <option value="confidential">confidential</option>
                    <option value="restricted">restricted</option>
                  </select>
                </div>
              </div>
              <button type="submit" disabled={creating}>
                {creating ? "Creating…" : "Create opportunity"}
              </button>
            </form>
          </div>

          <div className="card">
            <h2>Opportunities</h2>
            {opportunities === null ? (
              <p className="muted">Loading…</p>
            ) : opportunities.length === 0 ? (
              <p className="muted">
                No opportunities yet. Create the first one to start the
                lifecycle (intake → analysis → approval → submit).
              </p>
            ) : (
              <table>
                <thead>
                  <tr>
                    <th>Title</th>
                    <th>Client</th>
                    <th>Stage</th>
                    <th>Deadline</th>
                    <th>Updated</th>
                  </tr>
                </thead>
                <tbody>
                  {opportunities.map((o) => (
                    <tr key={o.id}>
                      <td>
                        <Link href={`/opportunities/${o.id}`}>{o.title}</Link>
                      </td>
                      <td>{o.client_name ?? "—"}</td>
                      <td>
                        <span className="badge stage">{o.stage}</span>
                      </td>
                      <td>{o.deadline ?? "—"}</td>
                      <td className="muted">{formatDate(o.updated_at)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            )}
          </div>
        </div>
      </main>
    </>
  );
}

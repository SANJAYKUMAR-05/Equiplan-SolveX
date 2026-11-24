"use client";
import React, { useEffect, useState } from "react";
import { api } from "./client";

type MissingStudent = {
  id: string; institution: string; name: string;
  missing_days: string[]; already_queued: boolean;
};
type Coverage = {
  week_start: string; week_offset: number; dataset_revision: number; institution: string | null;
  total: number; complete: number; partial: number; missing: number;
  needs_response: number; already_queued: number; pending_queue: number;
  institutions: Record<string, { total: number; complete: number; partial: number; missing: number }>;
  students_needing_response: MissingStudent[];
  delivery_mode: "IN_APP_ONLY";
};
type Nudge = {
  id: string; week_start: string; missing_days: string[];
  resolved: boolean; delivery: "IN_APP"; created_at: string;
};
const asError = (e: unknown) => e instanceof Error ? e.message : String(e);

export function AvailabilityCoordination({ institution }: { institution: string }) {
  const [week, setWeek] = useState(0);
  const [state, setState] = useState<Coverage | null>(null);
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState(false);
  const [feedback, setFeedback] = useState("");
  const [refresh, setRefresh] = useState(0);
  useEffect(() => {
    let active = true;
    setLoading(true);
    setState(null);
    const query = new URLSearchParams({ week_offset: String(week) });
    if (institution) query.set("institution", institution);
    api<Coverage>("/office/availability/completeness?" + query.toString())
      .then(x => { if (active) setState(x); })
      .catch(e => { if (active) setFeedback(asError(e)); })
      .finally(() => { if (active) setLoading(false); });
    return () => { active = false; };
  }, [week, institution, refresh]);
  useEffect(() => { setFeedback(""); }, [week, institution]);
  const leaders = Object.entries(state?.institutions ?? {})
    .map(([name, item]) => ({ name, ...item, needs: item.partial + item.missing }))
    .sort((a, b) => b.needs - a.needs).slice(0, 8);
  async function queue() {
    if (!state || busy || !state.pending_queue) return;
    setBusy(true);
    try {
      const response = await api<{ queued: number; external_messages_sent: number }>(
        "/office/availability/nudges", "POST", {
          week_offset: state.week_offset, institution: state.institution,
          expected_dataset_revision: state.dataset_revision,
          expected_week_start: state.week_start,
        });
      setFeedback(`${response.queued} in-app reminders queued. ${response.external_messages_sent} external messages sent.`);
      setRefresh(i => i + 1);
    } catch (e) {
      setFeedback(asError(e));
      setRefresh(i => i + 1);
    } finally { setBusy(false); }
  }
  return <section className="card" aria-label="Weekend availability collection">
    <div className="card-head">
      <h2>Weekend response collection</h2>
      <p>Preview incomplete responses and queue one in-app reminder per student per week.</p>
    </div>
    <div className="form-grid">
      <label>Planning week
        <select aria-label="Planning week" value={week} onChange={e => setWeek(Number(e.target.value))}>
          {[0, 1, 2, 3].map(n => <option key={n} value={n}>Week {n + 1}</option>)}
        </select>
      </label>
      <div><strong>Delivery mode</strong><p className="muted">In-app demo only · No SMS, email or WhatsApp</p></div>
    </div>
    {loading && <p role="status">Loading submission status…</p>}
    {feedback && <p role="status" className="notice">{feedback}</p>}
    {state && <>
      <p className="muted">Week beginning {state.week_start} · {state.total} targeted students</p>
      <div className="metrics compact">
        <div className="metric"><span>Complete weekends</span><strong>{state.complete}</strong></div>
        <div className="metric"><span>Partial responses</span><strong>{state.partial}</strong></div>
        <div className="metric"><span>No weekend response</span><strong>{state.missing}</strong></div>
        <div className="metric"><span>Reminders already queued</span><strong>{state.already_queued}</strong></div>
      </div>
      <p className="muted">A student is complete only after Saturday and Sunday are answered. Explicitly unavailable counts as a response; unanswered days remain unknown.</p>
      <button disabled={busy || state.pending_queue === 0}
        onClick={() => void queue()}>
        {busy ? "Queuing…" : state.pending_queue
          ? `Queue ${state.pending_queue} in-app reminders`
          : "No new reminders to queue"}
      </button>
      {leaders.length > 0 && <details>
        <summary>Institutions with incomplete responses</summary>
        <div className="table-scroll"><table>
          <thead><tr><th>Institution</th><th>Students</th><th>Need response</th><th>Complete</th></tr></thead>
          <tbody>{leaders.map(x => <tr key={x.name}><td>{x.name}</td><td>{x.total}</td><td>{x.needs}</td><td>{x.complete}</td></tr>)}</tbody>
        </table></div>
      </details>}
    </>}
  </section>;
}

export function StudentAvailabilityNudges() {
  const [items, setItems] = useState<Nudge[]>([]);
  const [error, setError] = useState("");
  useEffect(() => {
    let active = true;
    api<Nudge[]>("/student/availability/nudges")
      .then(x => { if (active) setItems(x); })
      .catch(e => { if (active) setError(asError(e)); });
    return () => { active = false; };
  }, []);
  const open = items.filter(x => !x.resolved);
  return <>{error && <p className="notice" role="alert">{error}</p>}
    {open.length > 0 && <section className="card" aria-label="Availability reminders">
      <div className="card-head"><h2>Availability reminders</h2><p>Office team needs your response for upcoming weekends.</p></div>
      {open.map(x => <p key={x.id}>Week of <strong>{x.week_start}</strong>: Please answer <strong>{x.missing_days.join(" and ")}</strong> in the Availability section.</p>)}
    </section>}</>;
}

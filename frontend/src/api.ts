/**
 * ECOOPS API Hook — connects 3D frontend to Flask backend
 * Uses SSE (Server-Sent Events) for live analysis progress
 */

const API_BASE = import.meta.env.VITE_API_BASE || (import.meta.env.DEV ? 'http://localhost:5001' : '');

export interface AnalysisMetrics {
  total_wasted_minutes: number;
  total_minutes: number;
  total_runs: number;
  total_wasted_runs: number;
  waste_percentage: number;
  days_analyzed: number;
  commits_analyzed: number;
}

export interface AnalysisSavings {
  monthly: {
    minutes_saved: number;
    cost_saved: number;
    energy_saved_kwh: number;
    co2_avoided_kg: number;
    trees_equivalent: number;
  };
  annual: {
    hours_saved: number;
    cost_saved: number;
    co2_avoided_kg: number;
    trees_equivalent: number;
  };
}

export interface JobResult {
  name: string;
  stage: string;
  limited: boolean;
  reason: string | null;
  paths: string[];
  runs: number;
  skippable_runs: number;
  minutes: number;
  skippable_minutes: number;
}

export interface AnalysisResult {
  sample: boolean;
  jobs: JobResult[];
  project: string;
  commits_analyzed: number;
  jobs_optimized: number;
  metrics: AnalysisMetrics;
  savings: AnalysisSavings;
  waste_analysis: string;
  original_yaml: string;
  optimized_yaml: string;
  lint_valid: boolean | null; // null: GitLab could not check it
  mr_url: string | null;
  dry_run: boolean;
}

export interface StepEvent {
  step: number;
  title: string;
  description?: string;
  icon: string;
  status: 'running' | 'done';
  detail?: Record<string, unknown>;
}

/** Start an analysis. Without an access key, the server only runs the sample. */
export async function startAnalysis(
  run: { sample: true } | { projectId: string; dryRun: boolean; accessKey: string }
): Promise<string> {
  const live = !('sample' in run);
  const res = await fetch(`${API_BASE}/api/analyze`, {
    method: 'POST',
    headers: {
      'Content-Type': 'application/json',
      ...(live ? { 'X-Access-Key': run.accessKey } : {}),
    },
    body: JSON.stringify(live ? { project_id: run.projectId, dry_run: run.dryRun } : { sample: true }),
  });
  const data = await res.json();
  if (!res.ok) throw new Error(data.error || 'Analysis failed');
  return data.session_id;
}

/** Get a single-use voice token. The Gemini key never leaves the server. */
export async function fetchVoiceToken(accessKey: string): Promise<string> {
  const res = await fetch(`${API_BASE}/api/voice-token`, {
    method: 'POST',
    headers: { 'X-Access-Key': accessKey },
  });
  const data = await res.json();
  if (!res.ok) throw new Error(data.error || 'Voice is not available');
  return data.token;
}

/** Subscribe to SSE progress stream with auto-reconnect.
 *  Cloud Run's QUIC/HTTP3 can drop SSE streams — this retries up to 3 times.
 *  Returns a cleanup function. */
export function subscribeProgress(
  sessionId: string,
  callbacks: {
    onStep: (step: StepEvent) => void;
    onLog: (message: string) => void;
    onComplete: (result: AnalysisResult) => void;
    onError: (message: string) => void;
  }
): () => void {
  let es: EventSource | null = null;
  let retries = 0;
  const MAX_RETRIES = 3;
  let lastId = '-1';
  let done = false; // set when complete/error event received from server

  function connect() {
    es = new EventSource(`${API_BASE}/api/progress/${sessionId}?after=${lastId}`);

    es.addEventListener('step', (e) => {
      retries = 0; // successful data = reset retry counter
      lastId = e.lastEventId;
      callbacks.onStep(JSON.parse(e.data));
    });

    es.addEventListener('log', (e) => {
      retries = 0;
      lastId = e.lastEventId;
      const data = JSON.parse(e.data);
      callbacks.onLog(data.message);
    });

    es.addEventListener('complete', (e) => {
      done = true;
      callbacks.onComplete(JSON.parse(e.data));
      es?.close();
    });

    es.addEventListener('error', (e) => {
      if (e instanceof MessageEvent) {
        // Server sent an explicit error event
        done = true;
        const data = JSON.parse(e.data);
        callbacks.onError(data.message);
        es?.close();
        return;
      }
      // Connection dropped (QUIC / network) — try to reconnect
      es?.close();
      if (!done && retries < MAX_RETRIES) {
        retries++;
        const delay = Math.min(1000 * retries, 3000);
        console.warn(`[ECOOPS] SSE dropped, reconnecting (${retries}/${MAX_RETRIES}) in ${delay}ms…`);
        setTimeout(connect, delay);
      } else if (!done) {
        callbacks.onError('Connection lost');
      }
    });
  }

  connect();

  return () => { done = true; es?.close(); };
}

/** Fetch what the server can offer. */
export async function fetchConfig(): Promise<{
  project_id: string;
  live_enabled: boolean;
}> {
  const res = await fetch(`${API_BASE}/api/config`);
  return res.json();
}

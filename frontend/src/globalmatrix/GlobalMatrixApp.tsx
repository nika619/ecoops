/**
 * GlobalMatrixApp — the ECOOPS dashboard.
 * The globe is decoration. Every figure on the page comes from the analysis.
 */
import { useState, useCallback, useRef, useEffect } from 'react';
import ErrorBoundary from '../components/ErrorBoundary';
import VoiceMicButton from '../components/VoiceMicButton';
import ChatBox from '../components/ChatBox';
import type { ChatMessage } from '../components/ChatBox';
import { VoiceAgent } from '../voice/VoiceAgent';
import type { VoiceState } from '../voice/VoiceAgent';
import { startAnalysis, subscribeProgress, fetchConfig, fetchVoiceToken } from '../api';
import type { AnalysisResult, StepEvent } from '../api';
import '../telemetry/telemetry.css';

/* ── Points on the decorative globe ──────────────────── */
const POINTS: [number, number][] = [
  [38.95, -77.45], [50.11, 8.68], [35.68, 139.69], [45.52, -122.68], [-23.55, -46.63], [-33.87, 151.21],
];
const ORIGIN: [number, number] = [19.08, 72.88];

const label = {
  fontFamily: "'Space Grotesk', sans-serif", fontSize: '0.6rem', letterSpacing: '0.12em', color: 'rgba(220,226,248,0.6)',
} as const;
const mono = "'JetBrains Mono', monospace";

/* ── Cobe Globe Component ─────────────────────────────── */
/* FIX #1: Globe no longer destroys/recreates on deploy state change.
   It creates once, and uses globe.update() to add/remove arcs dynamically. */
function CobeGlobe({ isDeploying }: { isDeploying: boolean }) {
  const containerRef = useRef<HTMLDivElement>(null);
  const canvasRef = useRef<HTMLCanvasElement>(null);
  const phiRef = useRef(0);
  const globeRef = useRef<ReturnType<typeof import('cobe').default> | null>(null);
  const isDeployingRef = useRef(isDeploying);
  const [globeSize, setGlobeSize] = useState(400);

  // Keep a ref in sync so the rotation loop reads the latest value
  useEffect(() => { isDeployingRef.current = isDeploying; }, [isDeploying]);

  // Measure container and compute responsive globe size
  useEffect(() => {
    const container = containerRef.current;
    if (!container) return;

    const measure = () => {
      const { width, height } = container.getBoundingClientRect();
      // Use 85% of the smaller dimension, capped between 250 and 700
      const size = Math.max(250, Math.min(700, Math.floor(Math.min(width, height) * 0.85)));
      setGlobeSize(size);
    };

    measure();
    const ro = new ResizeObserver(measure);
    ro.observe(container);
    return () => ro.disconnect();
  }, []);

  // Update cobe dimensions when globeSize changes
  useEffect(() => {
    if (!globeRef.current) return;
    const dpr = Math.min(window.devicePixelRatio || 1, 2);
    globeRef.current.update({ width: globeSize * dpr, height: globeSize * dpr });
  }, [globeSize]);

  // Update arcs dynamically when deploy state changes (without destroying globe)
  useEffect(() => {
    if (!globeRef.current) return;
    const deployArcs = isDeploying ? POINTS.map(to => ({
      from: ORIGIN,
      to,
      color: [0.3, 0.53, 0.97] as [number, number, number],
    })) : [];

    globeRef.current.update({
      arcs: deployArcs,
      markers: [
        { location: ORIGIN, size: isDeploying ? 0.12 : 0.08 },
        ...POINTS.map(location => ({
          location,
          size: isDeploying ? 0.06 : 0.03,
        })),
      ],
    });
  }, [isDeploying]);

  // Create the globe exactly once
  useEffect(() => {
    let rafId: number;

    async function initGlobe() {
      const createGlobe = (await import('cobe')).default;
      if (!canvasRef.current) return;

      const dpr = Math.min(window.devicePixelRatio || 1, 2);
      globeRef.current = createGlobe(canvasRef.current, {
        devicePixelRatio: dpr,
        width: globeSize * dpr,
        height: globeSize * dpr,
        phi: phiRef.current,
        theta: 0.3,
        dark: 1,
        diffuse: 1.2,
        mapSamples: 16000,
        mapBrightness: 6,
        baseColor: [0.05, 0.05, 0.15],
        markerColor: [0.024, 0.714, 0.831],
        glowColor: [0.05, 0.1, 0.2],
        markers: [
          { location: ORIGIN, size: 0.08 },
          ...POINTS.map(location => ({
            location,
            size: 0.03,
          })),
        ],
        arcs: [],
        arcColor: [0.3, 0.53, 0.97],
        arcWidth: 2,
        arcHeight: 0.4,
      });

      function rotate() {
        phiRef.current += isDeployingRef.current ? 0.003 : 0.005;
        if (globeRef.current) globeRef.current.update({ phi: phiRef.current });
        rafId = requestAnimationFrame(rotate);
      }
      rafId = requestAnimationFrame(rotate);
    }

    initGlobe();
    // Cleanup only on unmount — NOT on isDeploying change
    return () => { cancelAnimationFrame(rafId); if (globeRef.current) { globeRef.current.destroy(); globeRef.current = null; } };
  }, []); // eslint-disable-line react-hooks/exhaustive-deps

  return (
    <div
      ref={containerRef}
      style={{
        width: '100%',
        height: '100%',
        display: 'flex',
        alignItems: 'center',
        justifyContent: 'center',
      }}
    >
      <canvas
        ref={canvasRef}
        style={{
          width: `${globeSize}px`,
          height: `${globeSize}px`,
          contain: 'layout paint size',
          opacity: 1,
        }}
      />
    </div>
  );
}

/* ── Main App ──────────────────────────────────────────── */
type TabId = 'OVERVIEW' | 'SAVINGS' | 'PATHS' | 'JOBS';

export default function GlobalMatrixApp() {
  const [analysisResult, setAnalysisResult] = useState<AnalysisResult | null>(null);
  const [isAnalyzing, setIsAnalyzing] = useState(false);
  const [projectId, setProjectId] = useState('');
  const [dryRun, setDryRun] = useState(true);
  const [accessKey, setAccessKey] = useState('');
  const [activeTab, setActiveTab] = useState<TabId>('OVERVIEW');
  const [currentStep, setCurrentStep] = useState(0);
  const [error, setError] = useState<string | null>(null);
  const [liveEnabled, setLiveEnabled] = useState(false);
  const [consoleLines, setConsoleLines] = useState<string[]>(['Ready.']);
  const cleanupRef = useRef<(() => void) | null>(null);

  // ── Voice / Chat state ──────────────────────────────
  const [voiceState, setVoiceState] = useState<VoiceState>('idle');
  const [chatMessages, setChatMessages] = useState<ChatMessage[]>([]);
  const voiceAgentRef = useRef<VoiceAgent | null>(null);
  // FIX #11: Console auto-scroll ref
  const consoleEndRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    fetchConfig()
      .then((cfg) => { setProjectId(cfg.project_id || ''); setLiveEnabled(cfg.live_enabled); })
      .catch(() => setError('The server is not answering.'));
  }, []);

  // FIX #11: Auto-scroll console when new lines arrive
  useEffect(() => {
    consoleEndRef.current?.scrollIntoView({ behavior: 'smooth' });
  }, [consoleLines]);

  const launch = useCallback(async (sample: boolean) => {
    cleanupRef.current?.();
    setIsAnalyzing(true);
    setError(null);
    setAnalysisResult(null);
    setCurrentStep(0);
    setConsoleLines([]);
    const print = (line: string) => setConsoleLines(prev => [...prev, line]);
    try {
      const sessionId = await startAnalysis(sample ? { sample } : { projectId, dryRun, accessKey });
      cleanupRef.current = subscribeProgress(sessionId, {
        onStep: (step: StepEvent) => {
          setCurrentStep(step.step);
          if (step.status === 'running') print(`${step.step}. ${step.title}`);
        },
        onLog: print,
        onComplete: (result: AnalysisResult) => { setAnalysisResult(result); setIsAnalyzing(false); print('✓ Finished'); },
        onError: (msg: string) => { setError(msg); setIsAnalyzing(false); },
      });
    } catch (err) { setError(err instanceof Error ? err.message : 'Analysis failed'); setIsAnalyzing(false); }
  }, [projectId, dryRun, accessKey]);

  useEffect(() => () => { cleanupRef.current?.(); voiceAgentRef.current?.stop(); }, []);

  // ── Voice toggle handler ──────────────────────────────
  const handleVoiceToggle = useCallback(async () => {
    if (voiceAgentRef.current && voiceState !== 'idle') {
      voiceAgentRef.current.stop();
      voiceAgentRef.current = null;
      return;
    }
    try {
      const agent = new VoiceAgent(await fetchVoiceToken(accessKey), {
        onStateChange: (s) => setVoiceState(s),
        onUserTranscript: (text) => {
          if (text.trim()) setChatMessages(prev => [...prev, { role: 'user', text, timestamp: Date.now() }]);
        },
        onAITranscript: (text) => {
          if (text.trim()) setChatMessages(prev => [...prev, { role: 'ai', text, timestamp: Date.now() }]);
        },
        onError: (msg) => console.error('[Voice]', msg),
      });
      voiceAgentRef.current = agent;
      await agent.start();
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Voice is not available');
    }
  }, [voiceState, accessKey]);

  const handleSendText = useCallback((text: string) => {
    if (voiceAgentRef.current) voiceAgentRef.current.sendText(text);
  }, []);

  const metrics = analysisResult?.savings?.monthly;

  const jobs = analysisResult?.jobs ?? [];
  const limited = jobs.filter(j => j.limited);
  const paths = [...new Set(limited.flatMap(j => j.paths))].slice(0, 10);

  return (
    <ErrorBoundary>
      <div className="telemetry-root" style={{ display: 'flex', flexDirection: 'column' }}>

        {/* ── Top Bar ── */}
        <div style={{
          display: 'flex', justifyContent: 'space-between', alignItems: 'center',
          padding: '14px 24px', borderBottom: '1px solid rgba(255,255,255,0.04)', zIndex: 20,
        }}>
          <div style={{ display: 'flex', alignItems: 'center', gap: '24px' }}>
            <h1 style={{ fontFamily: "'Space Grotesk', sans-serif", fontSize: '1rem', fontWeight: 700, letterSpacing: '0.08em', margin: 0 }}>
              ECOOPS <span style={{ color: '#4cd7f6' }}>CI OPTIMIZER</span>
            </h1>
            {(['OVERVIEW', 'SAVINGS', 'PATHS', 'JOBS'] as TabId[]).map((tab) => (
              <button key={tab} type="button" onClick={() => setActiveTab(tab)} aria-pressed={activeTab === tab} style={{
                ...label, color: activeTab === tab ? '#4cd7f6' : label.color,
                cursor: 'pointer', background: 'none', border: 0, padding: '4px 0',
                borderBottom: `1px solid ${activeTab === tab ? '#4cd7f6' : 'transparent'}`,
              }}>{tab}</button>
            ))}
          </div>
          <div style={{ display: 'flex', alignItems: 'center', gap: '12px', fontFamily: "'Inter', sans-serif", fontSize: '0.65rem', color: 'rgba(220,226,248,0.4)' }}>
            {isAnalyzing ? `STEP ${currentStep || 1} OF 6` : analysisResult?.sample ? 'SAMPLE DATA, NOT A REAL PROJECT' : analysisResult?.project ?? 'NO ANALYSIS YET'}
          </div>
        </div>

        {/* ── Main Content ── */}
        <div style={{ flex: 1, display: 'flex', position: 'relative', overflow: 'hidden' }}>

          {/* Left sidebar: Config + metrics */}
          <div style={{ width: '240px', padding: '16px', display: 'flex', flexDirection: 'column', gap: '12px', zIndex: 10 }}>

            <button type="button" className="te-glass" onClick={() => launch(true)} disabled={isAnalyzing} style={{
              padding: '12px', borderRadius: '8px', border: '1px solid rgba(76,215,246,0.5)', color: '#4cd7f6',
              ...{ fontFamily: label.fontFamily, fontSize: '0.75rem', fontWeight: 600 }, cursor: isAnalyzing ? 'not-allowed' : 'pointer',
            }}>{isAnalyzing ? 'Analyzing…' : 'Try the sample project'}</button>

            <form className="te-glass" style={{ padding: '14px', borderRadius: '8px', display: 'flex', flexDirection: 'column', gap: '8px' }}
              onSubmit={e => { e.preventDefault(); launch(false); }}>
              <div style={label}>YOUR PROJECT</div>
              {!liveEnabled && <div style={{ fontSize: '0.65rem', color: 'rgba(220,226,248,0.6)' }}>Live runs are turned off on this server.</div>}
              <input className="te-input" style={{ fontSize: '0.8rem' }} value={projectId} onChange={e => setProjectId(e.target.value)}
                placeholder="GitLab project ID" aria-label="GitLab project ID" inputMode="numeric" required disabled={isAnalyzing || !liveEnabled} />
              <input className="te-input" style={{ fontSize: '0.8rem' }} value={accessKey} onChange={e => setAccessKey(e.target.value)}
                placeholder="Access key" aria-label="Access key" type="password" autoComplete="off" required disabled={isAnalyzing || !liveEnabled} />
              <label style={{ display: 'flex', gap: '6px', fontSize: '0.7rem', color: 'rgba(220,226,248,0.7)' }}>
                <input type="checkbox" checked={dryRun} onChange={e => setDryRun(e.target.checked)} disabled={isAnalyzing || !liveEnabled} />
                Dry run (change nothing)
              </label>
              <button type="submit" disabled={isAnalyzing || !liveEnabled} style={{
                padding: '8px', border: 0, borderRadius: '6px', color: 'white', fontWeight: 600, fontSize: '0.7rem',
                background: liveEnabled ? '#0891b2' : 'rgba(46,53,69,0.8)', cursor: liveEnabled && !isAnalyzing ? 'pointer' : 'not-allowed',
              }}>{dryRun ? 'Analyze' : 'Analyze and open a merge request'}</button>
            </form>
            {error && <div role="alert" style={{ padding: '8px', border: '1px solid rgba(239,68,68,0.5)', borderRadius: '4px', color: '#fca5a5', fontSize: '0.7rem' }}>{error}</div>}

            {[
              { name: 'RUNS NOT NEEDED', value: analysisResult ? `${analysisResult.metrics.total_wasted_runs} of ${analysisResult.metrics.total_runs}` : '—' },
              { name: 'MINUTES NOT NEEDED', value: analysisResult ? `${analysisResult.metrics.total_wasted_minutes} of ${analysisResult.metrics.total_minutes}` : '—' },
              { name: 'PUSHES MEASURED', value: analysisResult ? `${analysisResult.commits_analyzed} in ${analysisResult.metrics.days_analyzed} days` : '—' },
            ].map(m => (
              <div key={m.name} className="te-glass" style={{ padding: '10px 12px', borderRadius: '6px' }}>
                <div style={{ ...label, fontSize: '0.55rem' }}>{m.name}</div>
                <div style={{ fontFamily: mono, fontSize: '0.95rem', fontWeight: 700, color: '#4edea3', marginTop: '4px' }}>{m.value}</div>
              </div>
            ))}
            {analysisResult?.mr_url && <a href={analysisResult.mr_url} target="_blank" rel="noopener noreferrer" style={{ color: '#4cd7f6', fontSize: '0.75rem' }}>Open the merge request ↗</a>}
          </div>

          {/* Center Content — switches based on activeTab */}
          <div style={{ flex: 1, display: 'flex', flexDirection: 'column', alignItems: 'center', justifyContent: 'center', position: 'relative' }}>

            {/* ━━━ OVERVIEW TAB ━━━ Globe is always mounted (hidden via CSS) to avoid cobe destroy crash */}
            <div style={{ display: activeTab === 'OVERVIEW' ? 'contents' : 'none' }}>
              <CobeGlobe isDeploying={isAnalyzing} />

                {/* Results overlay */}
                {analysisResult && metrics && (
                  <div style={{
                    position: 'absolute', bottom: '110px', left: '50%', transform: 'translateX(-50%)',
                    display: 'flex', gap: '10px', zIndex: 20, animation: 'te-fadeSlideUp 0.5s ease',
                  }}>
                    {[
                      { label: 'MIN / MONTH', value: metrics.minutes_saved.toLocaleString(), color: '#4cd7f6' },
                      { label: 'COST / MONTH', value: `$${metrics.cost_saved.toFixed(2)}`, color: '#4edea3' },
                      { label: 'CO₂ / MONTH', value: `${metrics.co2_avoided_kg.toFixed(1)} kg`, color: '#a855f7' },
                      { label: 'TREES FOR A YEAR', value: `≈ ${metrics.trees_equivalent}`, color: '#4edea3', icon: '🌳' },
                    ].map(m => (
                      <div key={m.label} className="te-glass te-glow-cyan" style={{ padding: '10px 14px', textAlign: 'center', minWidth: '100px' }}>
                        {m.icon && <div style={{ fontSize: '1rem' }}>{m.icon}</div>}
                        <div style={{ fontFamily: "'JetBrains Mono', monospace", fontSize: '1.1rem', fontWeight: 700, color: m.color }}>{m.value}</div>
                        <div style={{ fontFamily: "'Space Grotesk', sans-serif", fontSize: '0.4rem', letterSpacing: '0.12em', color: 'rgba(220,226,248,0.3)', marginTop: '2px' }}>{m.label}</div>
                      </div>
                    ))}
                  </div>
                )}
            </div>

            {/* ━━━ SAVINGS TAB ━━━ */}
            {activeTab === 'SAVINGS' && (
              <div style={{ width: '100%', height: '100%', padding: '24px', overflow: 'auto', animation: 'te-fadeSlideUp 0.4s ease' }}>
                <div style={{ fontFamily: "'Space Grotesk', sans-serif", fontSize: '0.55rem', letterSpacing: '0.15em', color: 'rgba(220,226,248,0.35)', marginBottom: '20px' }}>MEASURED ON PAST PUSHES</div>

                {/* Top metric cards */}
                <div style={{ display: 'grid', gridTemplateColumns: 'repeat(4, 1fr)', gap: '12px', marginBottom: '24px' }}>
                  {[
                    { label: 'JOBS LIMITED', value: analysisResult ? `${limited.length} of ${jobs.length}` : '—', sub: 'to the files they use', color: '#4cd7f6', icon: '⚙️' },
                    { label: 'RUNS NOT NEEDED', value: analysisResult ? `${analysisResult.metrics.waste_percentage.toFixed(1)}%` : '—', sub: 'of all job runs', color: '#ef4444', icon: '🔥' },
                    { label: 'PUSHES MEASURED', value: analysisResult ? `${analysisResult.commits_analyzed}` : '—', sub: `over ${analysisResult?.metrics.days_analyzed || '—'} days`, color: '#a855f7', icon: '📊' },
                    { label: 'RUNS TO SKIP', value: analysisResult ? `${analysisResult.metrics.total_wasted_runs}` : '—', sub: 'on the same history', color: '#f59e0b', icon: '⚠️' },
                  ].map(m => (
                    <div key={m.label} className="te-glass" style={{ padding: '16px', borderRadius: '8px', textAlign: 'center' }}>
                      <div style={{ fontSize: '1.2rem', marginBottom: '4px' }}>{m.icon}</div>
                      <div style={{ fontFamily: "'JetBrains Mono', monospace", fontSize: '1.6rem', fontWeight: 700, color: m.color, textShadow: `0 0 12px ${m.color}30` }}>{m.value}</div>
                      <div style={{ fontFamily: "'Space Grotesk', sans-serif", fontSize: '0.45rem', letterSpacing: '0.12em', color: 'rgba(220,226,248,0.35)', marginTop: '4px' }}>{m.label}</div>
                      <div style={{ fontFamily: "'Inter', sans-serif", fontSize: '0.5rem', color: 'rgba(220,226,248,0.2)', marginTop: '2px' }}>{m.sub}</div>
                    </div>
                  ))}
                </div>

                {/* Savings & Impact row */}
                <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: '12px' }}>
                  {/* Projected Savings */}
                  <div className="te-glass" style={{ padding: '16px', borderRadius: '8px' }}>
                    <div style={{ fontFamily: "'Space Grotesk', sans-serif", fontSize: '0.5rem', letterSpacing: '0.15em', color: 'rgba(220,226,248,0.35)', marginBottom: '14px' }}>PROJECTED PER MONTH</div>
                    {[
                      { label: 'Minutes Saved', value: metrics ? `${metrics.minutes_saved.toLocaleString()} min` : '—', color: '#4cd7f6' },
                      { label: 'Cost Reduction', value: metrics ? `$${metrics.cost_saved.toFixed(2)}` : '—', color: '#4edea3' },
                      { label: 'Energy Saved', value: metrics ? `${metrics.energy_saved_kwh.toFixed(2)} kWh` : '—', color: '#f59e0b' },
                      { label: 'CO₂ Avoided', value: metrics ? `${metrics.co2_avoided_kg.toFixed(2)} kg` : '—', color: '#a855f7' },
                      { label: 'Tree Equivalent', value: metrics ? `🌳 ${metrics.trees_equivalent} trees` : '—', color: '#10b981' },
                    ].map(row => (
                      <div key={row.label} style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', padding: '8px 0', borderBottom: '1px solid rgba(255,255,255,0.03)' }}>
                        <span style={{ fontFamily: "'Inter', sans-serif", fontSize: '0.6rem', color: 'rgba(220,226,248,0.4)' }}>{row.label}</span>
                        <span style={{ fontFamily: "'JetBrains Mono', monospace", fontSize: '0.7rem', fontWeight: 600, color: row.color }}>{row.value}</span>
                      </div>
                    ))}
                  </div>

                  {/* Annual Projection */}
                  <div className="te-glass" style={{ padding: '16px', borderRadius: '8px' }}>
                    <div style={{ fontFamily: "'Space Grotesk', sans-serif", fontSize: '0.5rem', letterSpacing: '0.15em', color: 'rgba(220,226,248,0.35)', marginBottom: '14px' }}>PROJECTED PER YEAR</div>
                    {[
                      { label: 'Hours Saved', value: analysisResult ? `${analysisResult.savings.annual.hours_saved.toLocaleString()} hrs` : '—', color: '#4cd7f6' },
                      { label: 'Cost Reduction', value: analysisResult ? `$${analysisResult.savings.annual.cost_saved.toFixed(2)}` : '—', color: '#4edea3' },
                      { label: 'CO₂ Avoided', value: analysisResult ? `${analysisResult.savings.annual.co2_avoided_kg.toFixed(1)} kg` : '—', color: '#a855f7' },
                      { label: 'Tree Equivalent', value: analysisResult ? `🌳 ${analysisResult.savings.annual.trees_equivalent} trees` : '—', color: '#10b981' },
                    ].map(row => (
                      <div key={row.label} style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', padding: '8px 0', borderBottom: '1px solid rgba(255,255,255,0.03)' }}>
                        <span style={{ fontFamily: "'Inter', sans-serif", fontSize: '0.6rem', color: 'rgba(220,226,248,0.4)' }}>{row.label}</span>
                        <span style={{ fontFamily: "'JetBrains Mono', monospace", fontSize: '0.7rem', fontWeight: 600, color: row.color }}>{row.value}</span>
                      </div>
                    ))}
                    {!analysisResult && (
                      <div style={{ textAlign: 'center', padding: '20px 0', fontFamily: "'Inter', sans-serif", fontSize: '0.6rem', color: 'rgba(220,226,248,0.2)' }}>
                        Run an analysis to see projections
                      </div>
                    )}
                  </div>
                </div>
              </div>
            )}

            {/* ━━━ PATHS TAB ━━━ */}
            {activeTab === 'PATHS' && (
              <div style={{ width: '100%', height: '100%', padding: '24px', overflow: 'auto' }}>
                <div style={{ ...label, marginBottom: '20px' }}>JOBS AND THE FILES THAT START THEM</div>
                {limited.length === 0 ? <p style={{ fontSize: '0.8rem' }}>{analysisResult ? 'No job was limited.' : 'Run an analysis to see the paths.'}</p> : (
                  <svg viewBox={`0 0 800 ${Math.max(limited.length, paths.length) * 46 + 10}`} role="img" aria-label="Each limited job linked to its file paths" style={{ width: '100%', height: 'auto' }}>
                    {limited.flatMap((j, i) => j.paths.map(p => paths.indexOf(p)).filter(k => k >= 0).map(k => (
                      <path key={`${j.name}-${k}`} d={`M 220 ${24 + i * 46} C 350 ${24 + i * 46}, 400 ${24 + k * 46}, 530 ${24 + k * 46}`} fill="none" stroke="#4cd7f6" strokeWidth="1.5" opacity="0.45" />
                    )))}
                    {[...limited.map((j, i) => ({ text: j.name, x: 10, y: i, w: 210, color: '#4cd7f6' })), ...paths.map((p, i) => ({ text: p, x: 530, y: i, w: 260, color: '#c084fc' }))].map(n => (
                      <g key={`${n.x}-${n.text}`}>
                        <rect x={n.x} y={8 + n.y * 46} width={n.w} height="32" rx="6" fill="rgba(6,182,212,0.08)" stroke={n.color} strokeOpacity="0.4" />
                        <text x={n.x + n.w / 2} y={28 + n.y * 46} textAnchor="middle" fill={n.color} fontSize="13" fontFamily={mono}>{n.text.length > 30 ? `${n.text.slice(0, 29)}…` : n.text}</text>
                      </g>
                    ))}
                  </svg>
                )}
                {analysisResult && <p style={{ fontSize: '0.75rem', marginTop: '16px' }}>{analysisResult.sample ? 'Sample only: the file was not sent to GitLab.' : analysisResult.lint_valid ? 'GitLab accepts the new CI file.' : analysisResult.lint_valid === null ? 'The new CI file was not checked by GitLab.' : 'GitLab did not accept the new CI file.'}</p>}
              </div>
            )}

            {/* ━━━ JOBS TAB ━━━ */}
            {activeTab === 'JOBS' && (
              <div style={{ width: '100%', height: '100%', padding: '24px', overflow: 'auto' }}>
                <div style={{ ...label, marginBottom: '20px' }}>EVERY JOB IN THE CI FILE</div>
                {jobs.length === 0 && <p style={{ fontSize: '0.8rem' }}>Run an analysis to see the jobs.</p>}
                <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fill, minmax(220px, 1fr))', gap: '14px' }}>
                  {jobs.map(j => (
                    <div key={j.name} className="te-glass" style={{ padding: '16px', borderRadius: '10px', border: `1px solid ${j.limited ? 'rgba(16,185,129,0.5)' : 'rgba(255,255,255,0.08)'}` }}>
                      <div style={{ fontFamily: mono, fontSize: '0.85rem', fontWeight: 600, color: '#4cd7f6' }}>{j.name}</div>
                      <div style={{ fontSize: '0.7rem', margin: '8px 0', color: j.limited ? '#4edea3' : 'rgba(220,226,248,0.7)' }}>{j.limited ? 'Limited to its files' : `Unchanged: ${j.reason}`}</div>
                      <div style={{ fontFamily: mono, fontSize: '0.7rem', color: 'rgba(220,226,248,0.7)' }}>{j.skippable_runs} of {j.runs} runs not needed<br />{j.skippable_minutes} of {j.minutes} minutes</div>
                    </div>
                  ))}
                </div>
              </div>
            )}

          </div>

          {/* Right: log */}
          <div style={{ width: '260px', padding: '16px', display: 'flex', flexDirection: 'column', zIndex: 10 }}>
            <div className="te-glass" style={{ flex: 1, padding: '14px', borderRadius: '8px', display: 'flex', flexDirection: 'column' }}>
              <div style={{ display: 'flex', alignItems: 'center', gap: '6px', marginBottom: '10px' }}>
                <span style={{ width: '6px', height: '6px', borderRadius: '50%', background: '#4cd7f6', display: 'inline-block' }} className={isAnalyzing ? 'te-dot-blink' : ''} />
                <span style={{ fontFamily: "'Space Grotesk', sans-serif", fontSize: '0.5rem', letterSpacing: '0.12em', color: 'rgba(220,226,248,0.4)' }}>ANALYSIS LOG</span>
              </div>
              <div style={{
                flex: 1, overflow: 'auto', background: '#070e1d', borderRadius: '4px', padding: '10px',
                fontFamily: mono, fontSize: '0.65rem', lineHeight: 1.7,
              }}>
                {consoleLines.map((line, i) => (
                  <div key={i} style={{ color: line.startsWith('✓') ? '#4edea3' : /^\d\./.test(line) ? '#4cd7f6' : 'rgba(220,226,248,0.7)' }}>
                    {line}
                  </div>
                ))}
                <div style={{ animation: 'te-pulse 1s infinite' }}>▊</div>
                {/* FIX #11: Scroll anchor */}
                <div ref={consoleEndRef} />
              </div>
            </div>

          </div>
        </div>
      </div>

      {/* ── Voice Mic Button (bottom center) ── */}
      <VoiceMicButton voiceState={voiceState} onToggle={handleVoiceToggle} />

      {/* ── Chat Box (bottom right) ── */}
      <ChatBox
        messages={chatMessages}
        onSendText={handleSendText}
        isConnected={voiceState === 'listening' || voiceState === 'speaking'}
      />

    </ErrorBoundary>
  );
}

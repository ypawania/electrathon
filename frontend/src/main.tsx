import { StrictMode, useEffect, useMemo, useState, type ReactNode } from 'react';
import { createRoot } from 'react-dom/client';
import { CartesianGrid, Line, LineChart, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts';
import { appendSample, clock, currentReading, value } from './format.mjs';
import { readImuLog } from './sd-log.mjs';
import type { Configuration, Lap, Measure, Session, Snapshot, Source } from './types';
import './styles.css';

const colors = ['#d9f447', '#78abff', '#f6ad63'];
const sensorFlags = [[1, 'Wheel speed'], [2, 'Battery voltage'], [4, 'Battery current'],
  [8, 'Battery temperature'], [16, 'Primary IMU'], [64, 'SD logger'], [256, 'Secondary IMU']] as const;

async function api<T>(path: string, body?: object): Promise<T> {
  const response = await fetch(path, body === undefined ? { cache: 'no-store' } : {
    method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body),
  });
  const result = await response.json();
  if (!response.ok) throw new Error(result.detail ?? `Request failed (${response.status})`);
  return result as T;
}

function useTelemetry() {
  const [snapshot, setSnapshot] = useState<Snapshot | null>(null);
  const [samples, setSamples] = useState<Measure[]>([]);
  const [transport, setTransport] = useState('Connecting');
  useEffect(() => {
    let open = true;
    let timer: ReturnType<typeof setTimeout>;
    let watchdog: ReturnType<typeof setTimeout>;
    const consume = (state: Snapshot) => {
      if (!open) return;
      setSnapshot(state);
      const sample = state.measurement;
      if (sample) setSamples(old => appendSample(old, sample));
      else setSamples([]);
    };
    const poll = async () => {
      if (!open) return;
      try {
        consume(await api<Snapshot>('/api/state'));
        if (open) setTransport('REST polling');
      } catch {
        if (open) {
          setTransport('Backend unavailable');
          setSnapshot(null);
        }
      }
      if (open) timer = setTimeout(poll, 750);
    };
    const connection = new WebSocket(`${location.protocol === 'https:' ? 'wss' : 'ws'}://${location.host}/ws`);
    connection.onmessage = message => {
      if (!open) return;
      clearTimeout(watchdog);
      watchdog = setTimeout(() => connection.close(), 2500);
      setTransport('WebSocket');
      consume(JSON.parse(message.data) as Snapshot);
    };
    connection.onclose = () => {
      clearTimeout(watchdog);
      if (open) void poll();
    };
    watchdog = setTimeout(() => connection.close(), 1600);
    return () => {
      open = false;
      clearTimeout(watchdog);
      clearTimeout(timer);
      connection.close();
    };
  }, []);
  return { snapshot, samples, transport };
}

function Metric({ title, reading, unit, note, accent = false }: {
  title: string; reading: string; unit?: string; note?: string; accent?: boolean;
}) {
  return <article className={`metric ${accent ? 'metric-accent' : ''}`}>
    <div className="metric-label">{title}</div>
    <div className="metric-value">{reading}{unit && <small>{unit}</small>}</div>
    {note && <div className="metric-note">{note}</div>}
  </article>;
}

type ChartRow = Record<string, number | null>;
type Series = { key: string; label: string; unit: string };

function Trace({ title, subtitle, rows, series, lapAxis = false }: {
  title: string; subtitle?: string; rows: ChartRow[]; series: Series[]; lapAxis?: boolean;
}) {
  return <article className="panel trace">
    <div className="panel-head"><div><h2>{title}</h2>{subtitle && <p>{subtitle}</p>}</div></div>
    <div className="chart-key">{series.map((line, index) =>
      <span key={line.key}><i style={{ background: colors[index] }} />{line.label} · {line.unit}</span>)}
    </div>
    <div className="chart" role="img" aria-label={`${title}, ${series.map(line => `${line.label} in ${line.unit}`).join(', ')}`}>
      {rows.length < 2 ? <div className="empty">Waiting for two data points</div> :
        <ResponsiveContainer width="100%" height="100%">
          <LineChart data={rows} margin={{ top: 4, right: 14, left: -15, bottom: 4 }}>
            <CartesianGrid stroke="#2c3439" strokeDasharray="3 5" vertical={false} />
            <XAxis dataKey="time" type="number" domain={['dataMin', 'dataMax']}
              allowDecimals={!lapAxis} tickFormatter={lapAxis ? String : clock} minTickGap={38}
              stroke="#a1acb1" tickLine={false} tick={{ fontSize: 12 }} />
            <YAxis stroke="#a1acb1" tickLine={false} axisLine={false} tick={{ fontSize: 12 }} domain={['auto', 'auto']} />
            <Tooltip labelFormatter={time => lapAxis ? `Lap ${time}` : clock(Number(time))}
              contentStyle={{ background: '#171e22', border: '1px solid #414a50', borderRadius: 8 }} />
            {series.map((line, index) => <Line key={line.key} dataKey={line.key} name={line.label} unit={` ${line.unit}`}
              stroke={colors[index]} strokeWidth={2} dot={false} activeDot={{ r: 4 }} isAnimationActive={false} />)}
          </LineChart>
        </ResponsiveContainer>}
    </div>
  </article>;
}

function Section({ title, children }: { title: string; children: ReactNode }) {
  return <article className="panel details"><h2>{title}</h2>{children}</article>;
}

function ImuLog() {
  const [rows, setRows] = useState<ChartRow[]>([]);
  const [note, setNote] = useState('');
  const [axis, setAxis] = useState('Long');
  const [loading, setLoading] = useState(false);
  const unit = axis === 'Yaw' ? '°/s' : 'g';
  return <>
    <Section title="Vehicle SD diagnostics">
      <p>Compare both IMUs from a vehicle CSV fragment. The file is read in this browser.</p>
      <div className="actions">
        <label><span>SD log CSV</span><input type="file" accept=".csv,text/csv" disabled={loading}
          onChange={event => {
            const file = event.target.files?.[0];
            if (!file) return;
            setRows([]);
            setNote('Reading SD log…');
            setLoading(true);
            void readImuLog(file).then(data => {
              setRows(data);
              setNote(`${file.name} · One plotted sample per second`);
            }).catch(error => setNote(error.message)).finally(() => setLoading(false));
          }} /></label>
        <label><span>Axis</span><select value={axis} onChange={event => setAxis(event.target.value)}>
          <option value="Long">Longitudinal acceleration</option><option value="Lat">Lateral acceleration</option>
          <option value="Yaw">Yaw rate</option>
        </select></label>
      </div>
      {note && <p role="status">{note}</p>}
    </Section>
    {rows.length > 0 && <Trace title="Recorded dual IMU trace" subtitle="SD fragment time" rows={rows}
      series={[{ key: `imu1${axis}`, label: 'Primary IMU', unit }, { key: `imu2${axis}`, label: 'Secondary IMU', unit }]} />}
  </>;
}

function App() {
  const { snapshot, samples, transport } = useTelemetry();
  const [view, setView] = useState<'race' | 'diagnostics' | 'review'>('race');
  const [source, setSource] = useState<Source>('demo');
  const [rate, setRate] = useState(1);
  const [config, setConfig] = useState<Configuration>();
  const [notice, setNotice] = useState('');
  const [busy, setBusy] = useState(false);
  const [sessions, setSessions] = useState<Session[]>([]);
  const [selected, setSelected] = useState('');
  const [history, setHistory] = useState<Measure[]>([]);
  const [laps, setLaps] = useState<Lap[]>([]);
  const [refresh, setRefresh] = useState(0);
  const activeId = snapshot?.measurement?.session_id;
  const measure: Measure | null = currentReading(snapshot);
  const health = snapshot?.health;
  const synthetic = snapshot?.synthetic ?? source === 'demo';
  const state = snapshot?.paused ? 'paused' : health?.state ?? 'disconnected';

  useEffect(() => { void api<Configuration>('/api/config').then(result => {
    setConfig(result);
    setSource(result.source);
    setRate(result.rate);
  }).catch(() => {}); }, []);

  useEffect(() => {
    if (view !== 'review') return;
    let valid = true;
    void api<Session[]>('/api/sessions').then(result => {
      if (valid) setSessions(result);
    }).catch(error => { if (valid) setNotice(error.message); });
    return () => { valid = false; };
  }, [view, activeId, refresh]);

  const reviewId = selected || activeId || sessions[0]?.id;
  const reviewSource = sessions.find(session => session.id === reviewId)?.source;
  useEffect(() => {
    setHistory([]);
    setLaps([]);
    if (view !== 'review' || !reviewId) return;
    let valid = true;
    Promise.all([
      api<Measure[]>(`/api/sessions/${reviewId}/history`),
      api<Lap[]>(`/api/sessions/${reviewId}/laps`),
    ]).then(([recorded, events]) => {
      if (valid) { setHistory(recorded); setLaps(events); }
    }).catch(error => { if (valid) setNotice(error.message); });
    return () => { valid = false; };
  }, [view, reviewId, refresh]);

  const chartRows = useMemo(() => samples.map(sample => ({
    time: sample.race_elapsed_s, kmh: sample.speed_mps === null ? null : sample.speed_mps * 3.6,
    power: sample.battery.power_w, voltage: sample.voltage_v, current: sample.current_a,
    long: sample.accel_long_g, lat: sample.accel_lat_g, yaw: sample.yaw_deg_s,
    rssi: sample.rssi_dbm, snr: sample.snr_db,
  })), [samples]);

  const reviewRows = useMemo(() => history.map(sample => ({
    time: sample.race_elapsed_s, kmh: sample.speed_mps === null ? null : sample.speed_mps * 3.6,
    watts: sample.battery.power_w,
  })), [history]);

  const command = async (path: string, data: object, success = '') => {
    setBusy(true);
    setNotice('');
    try {
      await api(path, data);
      setNotice(success);
      setRefresh(current => current + 1);
    } catch (error) {
      setNotice(error instanceof Error ? error.message : 'Request failed');
    } finally {
      setBusy(false);
    }
  };
  const markLap = () => void command('/api/events', { kind: 'lap' }, 'Lap recorded');
  const markStop = () => void command('/api/events', { kind: 'driver_stop' }, 'Driver stop recorded');

  return <div className="shell">
    <header className="topbar">
      <a className="brand" href="/" aria-label="Electrathon race dashboard">
        <span className="brand-mark" aria-hidden="true">↯</span>
        <span>Electrathon<small>Race telemetry</small></span>
      </a>
      <nav aria-label="Dashboard views">
        {([['race', 'Race control'], ['diagnostics', 'Diagnostics'], ['review', 'Session review']] as const)
          .map(([key, label]) => <button className={view === key ? 'active' : ''} aria-current={view === key ? 'page' : undefined}
            onClick={() => setView(key)} key={key}>{label}</button>)}
      </nav>
      <div className={`link-state ${state}`}><i />{state}</div>
    </header>
    <main>
      <div className="masthead">
        <div>
          <div className="context">{synthetic ? 'Simulated · Not actual race data' : 'Pit station'}</div>
          <h1>{view === 'race' ? 'Race control' : view === 'diagnostics' ? 'Diagnostics' : 'Session review'}</h1>
        </div>
        <form className="controls" onSubmit={event => {
          event.preventDefault();
          void command('/api/source', { source, rate }, `Started ${source}`);
        }}>
          <label htmlFor="source"><span>Telemetry source</span>
            <select id="source" value={source} onChange={event => setSource(event.target.value as Source)}>
              <option value="demo">Synthetic demo</option><option value="serial">USB receiver</option>
              <option value="replay">Recorded replay</option><option value="idle">Idle</option>
            </select></label>
          {source === 'replay' && <label htmlFor="rate"><span>Playback</span>
            <select id="rate" value={rate} onChange={event => setRate(Number(event.target.value))}>
              {[0.25, 0.5, 1, 2, 4, 8, 16].map(speed => <option key={speed} value={speed}>{speed}×</option>)}
            </select></label>}
          <button className="button" disabled={busy}>Apply</button>
          {snapshot?.source === 'replay' && <button type="button" className="button secondary" disabled={busy}
            onClick={() => void command('/api/replay/pause', { paused: !snapshot.paused })}>
            {snapshot.paused ? 'Resume' : 'Pause'}
          </button>}
        </form>
      </div>
      <div className="signal-strip">
        <span>Vehicle <strong>{snapshot?.measurement?.vehicle_id ?? '—'}</strong></span>
        <span>Source <strong>{snapshot?.source ?? '—'}</strong></span>
        <span>Last packet <strong>{health?.age_s == null ? '—' : `${value(health.age_s, 1)} s ago`}</strong></span>
        <span>RSSI <strong>{value(measure?.rssi_dbm, 1)} dBm</strong></span>
        <span>Delivery estimate <strong>{health?.estimated_delivery == null ? '—' : value(health.estimated_delivery * 100) + '%'}</strong></span>
      </div>
      <div className="notices" role="status">
        {snapshot?.source_error && <p>{snapshot.source_error}</p>}
        {snapshot?.storage_error && <p>Storage unavailable. {snapshot.storage_error}</p>}
        {!measure && <p>{state === 'paused' ? 'Replay paused. Charts retain the recorded samples.' : 'Current readings unavailable.'}</p>}
        {notice && <p>{notice}</p>}
      </div>

      {view === 'race' && <>
        <section className="grid metrics" aria-label="Live vehicle measurements">
          <Metric title="Wheel speed" reading={value(measure?.speed_mps == null ? null : measure.speed_mps * 3.6, 1)} unit="km/h" accent />
          <Metric title="Battery voltage" reading={value(measure?.voltage_v, 2)} unit="V" />
          <Metric title="Battery current" reading={value(measure?.current_a, 1)} unit="A" />
          <Metric title="Battery draw" reading={value(measure?.battery.power_w)} unit="W" />
          <Metric title="Estimated charge" reading={value(measure?.battery.soc == null ? null : measure.battery.soc * 100)} unit="%"
            note={measure?.battery.status === 'UNCALIBRATED' ? 'Uncalibrated' : 'Estimate only'} />
          <Metric title="Estimated runtime" reading={clock(measure?.battery.runtime_s)} unit="min:s" note="At recent demand" />
        </section>
        <div className="grid split">
          <Trace title="Wheel speed" subtitle="Recent telemetry samples" rows={chartRows} series={[{ key: 'kmh', label: 'Wheel speed', unit: 'km/h' }]} />
          <Section title="Race timing">
            <dl className="timing">
              <div><dt>Race elapsed</dt><dd>{clock(measure?.race_elapsed_s)}</dd></div>
              <div><dt>Current lap</dt><dd>{clock(measure?.estimated_lap_s ?? (measure && snapshot?.lap_elapsed_s))}</dd></div>
              <div><dt>Confirmed laps</dt><dd>{snapshot?.confirmed_laps ?? 0}</dd></div>
              <div><dt>Driver stops</dt><dd>{snapshot?.driver_stops ?? 0} / 2</dd></div>
            </dl>
            <div className="actions"><button className="button" onClick={markLap} disabled={busy || !measure}>Mark lap</button>
              <button className="button secondary" onClick={markStop} disabled={busy || !measure || snapshot?.driver_stops === 2}>Record stop</button></div>
          </Section>
        </div>
        <div className="grid split">
          <Trace title="Electrical demand" rows={chartRows} series={[{ key: 'power', label: 'Battery power', unit: 'W' }]} />
          <Section title="Pace advisory">
            <div className="advisory">{value(measure?.pace.target_lap_s)} <small>s / lap</small></div>
            <p>{measure?.pace.target_lap_s != null ? `${measure.pace.additional_laps} additional laps in the ${synthetic ? 'synthetic' : 'measured-curve'} plan`
              : 'Waiting for a feasible pace estimate'}</p>
            <p>Race time budget {clock(config?.race_duration_s)} · Manual pit decisions</p>
          </Section>
        </div>
      </>}

      {view === 'diagnostics' && <>
        <div className="grid equal">
          <Trace title="Battery voltage" rows={chartRows} series={[{ key: 'voltage', label: 'Terminal voltage', unit: 'V' }]} />
          <Trace title="Battery current" rows={chartRows} series={[{ key: 'current', label: 'Battery current', unit: 'A' }]} />
          <Trace title="Primary IMU acceleration" rows={chartRows} series={[{ key: 'long', label: 'Longitudinal', unit: 'g' },
            { key: 'lat', label: 'Lateral', unit: 'g' }]} />
          <Trace title="Primary IMU yaw" rows={chartRows} series={[{ key: 'yaw', label: 'Yaw rate', unit: '°/s' }]} />
          <Trace title="Radio signal strength" rows={chartRows} series={[{ key: 'rssi', label: 'RSSI', unit: 'dBm' }]} />
          <Trace title="Radio signal quality" rows={chartRows} series={[{ key: 'snr', label: 'SNR', unit: 'dB' }]} />
          <Section title="Packet integrity">
            <dl className="detail-list">
              {[['Accepted', health?.unique], ['Observed sequence gaps', health?.observed_missing],
                ['Duplicate packets', health?.duplicates], ['Out of order', health?.late],
                ['Application CRC failures', health?.application_crc], ['Boot changes', health?.boot_changes]]
                .map(([label, count]) => <div key={label}><dt>{label}</dt><dd>{count ?? 0}</dd></div>)}
              <div><dt>Outage duration</dt><dd>{value(health?.outage_s, 1)} s</dd></div>
              <div><dt>Mean RSSI / SNR</dt><dd>{value(health?.rssi_dbm?.mean, 1)} dBm / {value(health?.snr_db?.mean, 1)} dB</dd></div>
            </dl>
            <p>Delivery is estimated from forward sequence gaps over recent accepted packets.</p>
          </Section>
          <Section title="Device status">
            <dl className="detail-list">{sensorFlags.map(([mask, label]) =>
              <div key={mask}><dt>{label}</dt><dd>{!measure ? 'Unknown' : measure.flags & mask ? 'Valid' : 'Unavailable'}</dd></div>)}
              <div><dt>Battery case temperature</dt><dd>{value(measure?.temperature_c, 1)} °C</dd></div></dl>
            <p>The secondary IMU stream is recorded to the vehicle SD card. Telemetry v1 carries its health flag.</p>
            {measure?.flags && measure.flags & 128 ? <p>Device saturation or integration gap reported.</p> : null}
            {[...(measure?.anomalies ?? []), ...(measure?.battery.warnings ?? [])].map(warning => <p key={warning}>{warning.replaceAll('_', ' ')}</p>)}
          </Section>
          <ImuLog />
        </div>
      </>}

      {view === 'review' && <>
        <Section title="Recorded sessions">
          <div className="actions">
            <label htmlFor="session"><span>Select a session</span><select id="session" value={reviewId ?? ''} onChange={event => setSelected(event.target.value)}>
              {!sessions.length && <option value="">No recorded sessions</option>}
              {sessions.map(session => <option key={session.id} value={session.id}>
                {new Date(session.started_at * 1000).toLocaleString()} · {session.source}
              </option>)}
            </select></label>
            <button className="button secondary" onClick={() => setRefresh(old => old + 1)}>Refresh</button>
            {reviewId && <a className="button secondary" href={`/api/sessions/${reviewId}/export`}>Export CSV</a>}
          </div>
          {reviewSource?.endsWith(':synthetic') && <p className="context">Simulated · Not actual race data</p>}
        </Section>
        <div className="grid equal review-grid">
          <Trace title="Recorded wheel speed" rows={reviewRows} series={[{ key: 'kmh', label: 'Wheel speed', unit: 'km/h' }]} />
          <Trace title="Recorded battery demand" rows={reviewRows} series={[{ key: 'watts', label: 'Battery power', unit: 'W' }]} />
          <Trace title="Energy per confirmed lap" rows={laps.map(lap => ({ time: lap.number, wh: lap.energy_wh }))} lapAxis
            series={[{ key: 'wh', label: 'Estimated energy', unit: 'Wh' }]} />
          <Trace title="Confirmed lap duration" rows={laps.map(lap => ({ time: lap.number, seconds: lap.duration_s }))} lapAxis
            series={[{ key: 'seconds', label: 'Lap duration', unit: 's' }]} />
          <Section title="Confirmed lap summary">
            <table><thead><tr><th>Lap</th><th>Duration</th><th>Estimated energy</th><th>Timing</th></tr></thead><tbody>
              {laps.map(lap => <tr key={lap.number}><td>{lap.number}</td><td>{value(lap.duration_s, 1)} s</td>
                <td>{value(lap.energy_wh, 2)} Wh</td><td>{lap.timing_source}</td></tr>)}
            </tbody></table>
            {!laps.length && <p>No confirmed laps recorded.</p>}
          </Section>
        </div>
      </>}
      <footer><span>Electrathon telemetry · Protocol v1</span><span>{transport}</span></footer>
    </main>
  </div>;
}

createRoot(document.getElementById('root')!).render(<StrictMode><App /></StrictMode>);

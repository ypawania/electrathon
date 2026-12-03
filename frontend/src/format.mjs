export function value(number, digits = 0) {
  return number == null || !Number.isFinite(number) ? '—' : number.toFixed(digits);
}

export function clock(seconds) {
  if (seconds == null || !Number.isFinite(seconds)) return '—';
  const whole = Math.floor(Math.max(0, seconds));
  return [Math.floor(whole / 60), whole % 60].map(part => String(part).padStart(2, '0')).join(':');
}

export function currentReading(snapshot) {
  return snapshot && !snapshot.paused && ['live', 'degraded'].includes(snapshot.health.state)
    ? snapshot.measurement : null;
}

export function appendSample(samples, sample, limit = 180) {
  const previous = samples.at(-1);
  if (previous?.session_id === sample.session_id && previous.sequence === sample.sequence) return samples;
  return previous?.session_id === sample.session_id ? [...samples, sample].slice(-limit) : [sample];
}

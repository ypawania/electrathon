import test from 'node:test';
import assert from 'node:assert/strict';
import { appendSample, clock, currentReading, value } from '../src/format.mjs';

test('readings are hidden when stale, paused or disconnected', () => {
  const measurement = { speed: 12 };
  const live = { health: { state: 'live' }, measurement };
  assert.equal(currentReading(live), measurement);
  assert.equal(currentReading({ ...live, paused: true }), null);
  assert.equal(currentReading({ ...live, health: { state: 'stale' } }), null);
  assert.equal(currentReading(null), null);
});
test('history deduplicates WebSocket snapshots and resets at reboot', () => {
  const sample = { session_id: 'a', sequence: 1 };
  const running = [sample];
  assert.equal(appendSample(running, sample), running);
  assert.deepEqual(appendSample(running, { ...sample, session_id: 'b' }), [{ ...sample, session_id: 'b' }]);
  assert.equal(appendSample(running, { ...sample, sequence: 2 }, 1).length, 1);
});
test('unknown and zero measurements remain distinct', () => {
  assert.equal(value(null), '—');
  assert.equal(value(0), '0');
  assert.equal(clock(70), '01:10');
});

test('SD diagnostics preserve both IMUs and validity without uploading the file', async () => {
  const { readImuLog } = await import('../src/sd-log.mjs');
  const csv = [
    'schema,boot_id,time_ms,status_flags,imu1_ax_g,imu1_ay_g,imu1_gz_deg_s,imu2_ax_g,imu2_ay_g,imu2_gz_deg_s',
    '1,123,10,272,0.1,0.2,1,0.3,0.4,2',
    '1,123,1010,16,0.5,0.6,3,0.7,0.8,4',
    '1,123,2010',
  ].join('\n');
  const rows = await readImuLog(new Blob([csv]));
  assert.deepEqual(rows.map(row => [row.time, row.imu1Long, row.imu2Long]), [[0, 0.1, 0.3], [1, 0.5, null]]);
});

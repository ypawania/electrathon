const columns = ['schema', 'boot_id', 'time_ms', 'status_flags',
  'imu1_ax_g', 'imu1_ay_g', 'imu1_gz_deg_s', 'imu2_ax_g', 'imu2_ay_g', 'imu2_gz_deg_s'];

export async function readImuLog(file) {
  const reader = file.stream().pipeThrough(new TextDecoderStream()).getReader();
  const rows = [];
  let pending = '';
  let indexes;
  let boot;
  let firstTime = null;
  let lastTime = null;
  let previousBin = -1;

  function add(line) {
    const cells = line.trim().split(',');
    if (cells.length === 1 && !cells[0]) return;
    if (!indexes) {
      indexes = Object.fromEntries(columns.map(key => [key, cells.indexOf(key)]));
      if (Object.values(indexes).includes(-1)) throw new Error('Select a v1 vehicle SD CSV fragment');
      return;
    }
    const number = key => {
      const cell = cells[indexes[key]];
      return cell?.trim() ? Number(cell) : Number.NaN;
    };
    if (number('schema') !== 1) throw new Error('Unsupported SD log schema');
    const id = cells[indexes.boot_id];
    const stamp = number('time_ms');
    const flags = number('status_flags');
    if (!id || !Number.isInteger(stamp) || stamp < 0 || !Number.isInteger(flags)) {
      throw new Error('Invalid timestamp or sensor flags in the SD log');
    }
    boot ??= id;
    if (boot !== id || (lastTime !== null && stamp < lastTime)) {
      throw new Error('Select a fragment from a single boot with increasing times');
    }
    firstTime ??= stamp;
    lastTime = stamp;
    // Keep at most one point per second. The original SD log retains full resolution.
    const bin = Math.floor((stamp - firstTime) / 1000);
    if (bin === previousBin) return;
    previousBin = bin;
    const axis = (key, mask) => {
      const reading = number(key);
      return (flags & mask) && Number.isFinite(reading) ? reading : null;
    };
    rows.push({
      time: (stamp - firstTime) / 1000,
      imu1Long: axis('imu1_ax_g', 16), imu1Lat: axis('imu1_ay_g', 16), imu1Yaw: axis('imu1_gz_deg_s', 16),
      imu2Long: axis('imu2_ax_g', 256), imu2Lat: axis('imu2_ay_g', 256), imu2Yaw: axis('imu2_gz_deg_s', 256),
    });
    if (rows.length > 10_000) throw new Error('Use an SD fragment shorter than 10,000 seconds');
  }

  try {
    for (;;) {
      const { done, value } = await reader.read();
      if (done) break;
      const lines = (pending + value).split('\n');
      pending = lines.pop() ?? '';
      if (pending.length > 8192) throw new Error('Invalid CSV line length');
      lines.forEach(add);
    }
  } finally {
    await reader.cancel();
    reader.releaseLock();
  }
  if (!rows.length) throw new Error('The SD log contains no complete samples');
  return rows;
}

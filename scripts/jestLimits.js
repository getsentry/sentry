import os from 'node:os';

const WORKER_HEAP_MB = 2048;
const WORKER_MEMORY_BYTES = 2.5 * 1024 ** 3;
const MEMORY_SHARE = 0.3;

/**
 * `CI` isn't enough: people and agents set it locally to turn off watch mode.
 */
function isLocalRun(env = process.env) {
  return env.GITHUB_ACTIONS !== 'true';
}

export function getLocalWorkerLimit({
  cores = os.availableParallelism(),
  memory = os.totalmem(),
} = {}) {
  return Math.max(
    1,
    Math.min(
      Math.floor((memory * MEMORY_SHARE) / WORKER_MEMORY_BYTES),
      Math.floor(cores * 0.75)
    )
  );
}

/**
 * Jest joins repeated `--maxWorkers` values, so `75%` and `2` become 75 workers.
 *
 * @param {string[]} args
 * @param {{cores?: number, fallback?: string, local?: boolean, memory?: number}} [options]
 */
export function limitWorkers(
  args,
  {
    cores = os.availableParallelism(),
    fallback,
    local = isLocalRun(),
    memory = os.totalmem(),
  } = {}
) {
  const end = args.includes('--') ? args.indexOf('--') : args.length;
  const options = [];
  let requested = fallback;

  for (let index = 0; index < end; index++) {
    const arg = args[index] ?? '';
    const inline = /^(?:--max-?workers=|-w=?)(.+)$/i.exec(arg);
    if (inline) {
      requested = inline[1];
    } else if (/^(?:--max-?workers|-w)$/i.test(arg)) {
      requested = args[++index];
    } else {
      options.push(arg);
    }
  }

  if (local) {
    const limit = getLocalWorkerLimit({cores, memory});
    const amount = Number.parseInt(requested ?? '', 10);
    const workers = requested?.trim().endsWith('%')
      ? Math.floor((amount / 100) * cores)
      : amount;
    requested = String(workers > 0 ? Math.min(workers, limit) : limit);
  }

  return [
    ...(requested ? [`--maxWorkers=${requested}`] : []),
    ...options,
    ...args.slice(end),
  ];
}

/**
 * V8 rarely collects garbage until it nears its heap limit, so each worker grows to
 * whatever limit it's given. `.envrc` sets a large one for builds.
 */
export function limitHeap(nodeOptions = '', local = isLocalRun()) {
  if (!local) {
    return nodeOptions;
  }
  return [
    nodeOptions.replace(/--max[-_]old[-_]space[-_]size(?:=|\s+)\S+/g, '').trim(),
    `--max-old-space-size=${WORKER_HEAP_MB}`,
  ]
    .filter(Boolean)
    .join(' ');
}

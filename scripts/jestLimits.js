import {createRequire} from 'node:module';
import os from 'node:os';

const require = createRequire(new URL('../tests/js/package.json', import.meta.url));
export const {buildArgv, yargsOptions} = createRequire(
  require.resolve('jest/package.json')
)('jest-cli');

const WORKER_HEAP_MB = 2048;
const WORKER_MEMORY_BYTES = 2.5 * 1024 ** 3;
const MEMORY_SHARE = 0.3;

/**
 * `CI` isn't enough: people and agents set it locally to turn off watch mode.
 */
const isLocalRun = process.env.GITHUB_ACTIONS !== 'true';

/** @param {{cores: number, memory: number}} machine */
export function getLocalWorkerLimit({cores, memory}) {
  return Math.max(
    1,
    Math.min(
      Math.floor((memory * MEMORY_SHARE) / WORKER_MEMORY_BYTES),
      Math.floor(cores * 0.75)
    )
  );
}

/**
 * Jest joins repeated `--maxWorkers` values and uses the first number, so `75%` and `2`
 * become 75 workers. A whole number at the front overrides any others.
 *
 * @param {string[]} args
 * @param {{cores?: number, fallback?: string, local?: boolean, memory?: number}} [options]
 */
export async function limitWorkers(
  args,
  {
    cores = os.availableParallelism(),
    fallback,
    local = isLocalRun,
    memory = os.totalmem(),
  } = {}
) {
  const parsed = await buildArgv(args).catch(() => null);
  // Jest reports invalid options more clearly when it runs.
  if (!parsed) {
    return args;
  }
  const {maxWorkers, runInBand, watch, watchAll} = parsed;

  // Jest rejects `--maxWorkers` alongside `--runInBand`.
  if (runInBand) {
    return args;
  }
  if (!local) {
    return maxWorkers || !fallback ? args : [`--maxWorkers=${fallback}`, ...args];
  }

  const watchDefault = watch || watchAll ? '50%' : undefined;
  const requested = String([maxWorkers || fallback || watchDefault].flat().at(-1) ?? '');
  const amount = Number.parseInt(requested, 10);
  const workers = requested.trim().endsWith('%')
    ? Math.floor((amount / 100) * cores)
    : amount;
  const limit = getLocalWorkerLimit({cores, memory});
  return [
    `--maxWorkers=${Number.isNaN(workers) ? limit : Math.min(Math.max(workers, 1), limit)}`,
    ...args,
  ];
}

/**
 * V8 rarely collects garbage until it nears its heap limit, so each worker grows to
 * whatever limit it's given. `.env.defaults` sets a large one for builds.
 */
export function limitHeap(nodeOptions = '', local = isLocalRun) {
  if (!local) {
    return nodeOptions;
  }
  return `${nodeOptions} --max-old-space-size=${WORKER_HEAP_MB}`.trim();
}

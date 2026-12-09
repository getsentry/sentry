// Re-exported from its own module so `import()` of this file puts the replay
// SDK in an async chunk; importing the `@sentry/react` barrel dynamically
// would keep it in the initial bundle.
export {replayIntegration} from '@sentry/react';

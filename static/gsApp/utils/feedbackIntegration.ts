// Re-exported from its own module so `import()` of this file puts the feedback
// SDK in an async chunk; importing the `@sentry/react` barrel dynamically
// would keep it in the initial bundle.
export {feedbackIntegration} from '@sentry/react';

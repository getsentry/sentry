import type {Docs} from 'sentry/components/onboarding/gettingStartedDoc/types';
import {crashReport} from 'sentry/gettingStartedDocs/rust/crashReport';

import {onboarding} from './onboarding';

export const docs: Docs = {onboarding, crashReportOnboarding: crashReport};

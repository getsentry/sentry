import {MotionGlobalConfig} from 'motion/react';

import {IS_ACCEPTANCE_TEST, NODE_ENV} from 'sentry/constants/env';
import {ConfigStore} from 'sentry/stores/configStore';
import type {Config} from 'sentry/types/system';
import {installTrustedTypesPolicies} from 'sentry/utils/trustedTypes';

if (IS_ACCEPTANCE_TEST || NODE_ENV === 'test') {
  MotionGlobalConfig.skipAnimations = true;
}

export function commonInitialization(config: Config) {
  installTrustedTypesPolicies();

  if (NODE_ENV === 'development') {
    import(/* webpackMode: "eager" */ 'sentry/utils/silenceReactUnsafeWarnings');
  }

  ConfigStore.loadInitialData(config);
}

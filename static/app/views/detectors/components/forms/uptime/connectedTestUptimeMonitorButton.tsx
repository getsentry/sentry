import type {ButtonProps} from '@sentry/scraps/button';

import {TestUptimeMonitorButton} from 'sentry/views/detectors/components/uptime/testUptimeMonitorButton';

import {getUptimeRequestData, useUptimeDetectorForm, uptimeMethodHasBody} from './fields';

interface ConnectedTestUptimeMonitorButtonProps {
  size?: ButtonProps['size'];
}

export function ConnectedTestUptimeMonitorButton({
  size,
}: ConnectedTestUptimeMonitorButtonProps) {
  const form = useUptimeDetectorForm();

  const getFormData = () => {
    const {url, method, headers, body, timeoutMs, assertion} = getUptimeRequestData(
      form.state.values
    );
    return {
      url: url || undefined,
      method,
      headers,
      body: uptimeMethodHasBody(method) ? body : null,
      timeoutMs,
      assertion,
    };
  };

  return <TestUptimeMonitorButton getFormData={getFormData} size={size} />;
}

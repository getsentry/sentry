import {Fragment} from 'react';

import {InfoText} from '@sentry/scraps/info';
import {Text} from '@sentry/scraps/text';
import {Tooltip} from '@sentry/scraps/tooltip';

import {t} from 'sentry/locale';
import type {StatusCodeOpTreeNode} from 'sentry/views/detectors/components/uptime/assertions/assertionFailure/models/statusCodeOpTreeNode';
import {COMPARISON_OPTIONS} from 'sentry/views/detectors/components/uptime/assertions/comparisonOptions';

export function StatusCodeOpRow({node}: {node: StatusCodeOpTreeNode}) {
  const comparisonOption = COMPARISON_OPTIONS.find(
    opt => opt.value === node.value.operator.cmp
  );

  if (!comparisonOption) {
    throw new Error(`Invalid comparison operator: ${node.value.operator.cmp}`);
  }

  const {symbol, label} = comparisonOption;

  const content = (
    <Fragment>
      <Text variant="danger">[Failed] </Text>
      Status Code | Rule:{' '}
      <Text variant="primary">
        status_code{' '}
        <Tooltip skipWrapper aria-label={t('Comparison operator')} title={label}>
          {symbol}
        </Tooltip>{' '}
        {node.value.value}
      </Text>
    </Fragment>
  );

  return (
    <InfoText
      aria-label={t('Status code check')}
      title={<Text variant="muted">{content}</Text>}
      mode="overflowOnly"
      variant="muted"
    >
      {content}
    </InfoText>
  );
}

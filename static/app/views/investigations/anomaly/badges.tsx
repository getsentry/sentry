import {IconCheckmark} from '@sentry/icons/checkmark';
import {IconNot} from '@sentry/icons/not';
import {IconTimer} from '@sentry/icons/timer';

import {Tag} from '@sentry/scraps/badge';
import {Flex} from '@sentry/scraps/layout';

import {t} from 'sentry/locale';

const URGENCY = {
  high: {label: t('High'), variant: 'danger'},
  medium: {label: t('Medium'), variant: 'warning'},
  low: {label: t('Low'), variant: 'muted'},
} as const;

export function AnomalyBadges({
  icons = true,
  status,
  urgency,
}: {
  icons?: boolean;
  status: 'open' | 'resolved' | 'ruled_out' | null;
  urgency: string | null;
}) {
  const level =
    urgency && urgency in URGENCY ? URGENCY[urgency as keyof typeof URGENCY] : null;
  return (
    <Flex align="center" gap="md" wrap="wrap">
      {level ? <Tag variant={level.variant}>{level.label}</Tag> : null}
      {status === 'ruled_out' ? (
        <Tag variant="muted" icon={icons ? <IconNot size="xs" /> : undefined}>
          {t('Ruled out')}
        </Tag>
      ) : status === 'open' ? (
        <Tag variant="info" icon={icons ? <IconTimer size="xs" /> : undefined}>
          {t('Ongoing')}
        </Tag>
      ) : status === 'resolved' ? (
        <Tag variant="success" icon={icons ? <IconCheckmark size="xs" /> : undefined}>
          {t('Resolved')}
        </Tag>
      ) : null}
    </Flex>
  );
}

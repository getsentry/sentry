import {IconCheckmark} from '@sentry/icons/checkmark';
import {IconClose} from '@sentry/icons/close';
import {IconLock} from '@sentry/icons/lock';

import {InfoText} from '@sentry/scraps/info';
import {Flex, Grid, Stack} from '@sentry/scraps/layout';
import {Text} from '@sentry/scraps/text';

import {t} from 'sentry/locale';

export const SCM_CONNECT_DESCRIPTION = t(
  'With your repo linked, Sentry detects your platform, shows you the exact line that caused each error, and more.'
);

interface ScmInfoItem {
  label: string;
  tooltip?: string;
}

const SCM_INFO_SECTIONS: Array<{
  icon: React.ReactNode;
  items: ScmInfoItem[];
  title: string;
  tooltip?: string;
}> = [
  {
    title: t('How we use repository access:'),
    icon: <IconCheckmark size="xs" variant="success" aria-hidden />,
    items: [
      {label: t('Source code context'), tooltip: t('Show code around errors')},
      {
        label: t('Commit attribution'),
        tooltip: t('Identify which commit introduced an issue'),
      },
      {label: t('Issue auto assignment'), tooltip: t('Route issues by code ownership')},
      {
        label: t('AI debugging with Seer'),
        tooltip: t('Connect code to telemetry to debug and fix issues'),
      },
    ],
  },
  {
    title: t('We will never:'),
    tooltip: t(
      "If a feature needs more access to your code, we'll always ask you first. No surprises."
    ),
    icon: <IconClose size="xs" variant="danger" aria-hidden />,
    items: [
      {label: t('Train AI on your code')},
      {label: t('Merge code into your branches')},
      {label: t('Use your code for anything beyond debugging and support')},
    ],
  },
];

export function ScmRevokeAccessNote() {
  return (
    <Flex gap="sm" align="center">
      <IconLock size="sm" variant="secondary" locked aria-hidden />
      <Text variant="secondary" size="md" density="comfortable">
        {t('Revoke access any time in settings')}
      </Text>
    </Flex>
  );
}

/**
 * What Sentry uses repository access for, and what it never does with it.
 */
export function ScmAccessInfo() {
  return (
    <Grid
      columns={{zero: '1fr', md: '1fr 1fr'}}
      gap="2xl"
      width="100%"
      background="secondary"
      borderColor="primary"
      radius="xl"
      padding="xl"
    >
      {SCM_INFO_SECTIONS.map(section => (
        <Stack key={section.title} gap="lg">
          <Flex align="center" gap="sm">
            {section.tooltip ? (
              <InfoText
                title={section.tooltip}
                position="right"
                variant="primary"
                size="md"
                density="compressed"
              >
                {section.title}
              </InfoText>
            ) : (
              <Text size="md" density="compressed" variant="primary">
                {section.title}
              </Text>
            )}
          </Flex>
          <Stack as="ul" gap="md" margin="0" padding="0">
            {section.items.map(item => (
              <Grid as="li" key={item.label} columns="max-content 1fr" gap="md">
                <Flex paddingTop="2xs">{section.icon}</Flex>
                <Flex>
                  {item.tooltip ? (
                    <InfoText
                      title={item.tooltip}
                      position="right"
                      variant="primary"
                      size="md"
                      density="comfortable"
                    >
                      {item.label}
                    </InfoText>
                  ) : (
                    <Text variant="primary" size="md" density="comfortable">
                      {item.label}
                    </Text>
                  )}
                </Flex>
              </Grid>
            ))}
          </Stack>
        </Stack>
      ))}
    </Grid>
  );
}

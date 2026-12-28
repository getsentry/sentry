import type {ReactNode} from 'react';
import {IconGithub} from '@sentry/icons/github';

import {Avatar} from '@sentry/scraps/avatar';
import {Flex, Stack} from '@sentry/scraps/layout';
import {Text} from '@sentry/scraps/text';

import {t} from 'sentry/locale';

import type {InstallSessionOrganization} from './types';

interface ConnectionSummaryProps {
  githubAccount: string;
  organization: InstallSessionOrganization;
}

export function ConnectionSummary({githubAccount, organization}: ConnectionSummaryProps) {
  return (
    <Stack gap="lg">
      <SummaryCard
        label={t('GitHub account')}
        icon={<IconGithub size="xl" />}
        name={githubAccount}
      />
      <SummaryCard
        label={t('Sentry organization')}
        icon={
          <Avatar
            type="letter_avatar"
            identifier={organization.slug}
            name={organization.name}
            size={32}
          />
        }
        name={organization.name}
        description={organization.slug}
      />
    </Stack>
  );
}

function SummaryCard({
  description,
  icon,
  label,
  name,
}: {
  icon: ReactNode;
  label: string;
  name: string;
  description?: string;
}) {
  return (
    <Stack gap="sm" role="group" aria-label={label}>
      <Text as="p" size="sm" variant="muted">
        {label}
      </Text>
      <Flex align="center" gap="md" borderColor="secondary" radius="md" padding="lg">
        <Flex width="32px" height="32px" align="center" justify="center" flexShrink={0}>
          {icon}
        </Flex>
        {/* Names wrap instead of being cut off, since similar ones may differ at the end. */}
        <Stack gap="2xs" minWidth="0">
          <Text bold wordBreak="break-word">
            {name}
          </Text>
          {description && (
            <Text size="xs" variant="muted" wordBreak="break-word">
              {description}
            </Text>
          )}
        </Stack>
      </Flex>
    </Stack>
  );
}

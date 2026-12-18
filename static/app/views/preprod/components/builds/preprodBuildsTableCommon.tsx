import {Fragment} from 'react';
import {IconCheckmark} from '@sentry/icons/checkmark';
import {IconCommit} from '@sentry/icons/commit';
import {IconNot} from '@sentry/icons/not';
import {PlatformIcon} from 'platformicons';

import {Tag} from '@sentry/scraps/badge';
import {Button} from '@sentry/scraps/button';
import {InfoText} from '@sentry/scraps/info';
import {Container, Flex, Stack} from '@sentry/scraps/layout';
import {Table} from '@sentry/scraps/table';
import {Text} from '@sentry/scraps/text';
import {Tooltip} from '@sentry/scraps/tooltip';

import {InteractionStateLayer} from 'sentry/components/interactionStateLayer/interactionStateLayer';
import {TimeSince} from 'sentry/components/timeSince';
import {t, tn} from 'sentry/locale';
import {InstallAppButton} from 'sentry/views/preprod/components/installAppButton';
import {getDistributionErrorTooltip} from 'sentry/views/preprod/components/installDetailsContent';
import {
  getBuildNumber,
  type BuildDetailsApiResponse,
} from 'sentry/views/preprod/types/buildDetailsTypes';

import {FullRowLink} from './preprodBuildsTableStyles';

export function PreprodBuildsHeaderCells({
  showProjectColumn,
}: {
  showProjectColumn: boolean;
}) {
  return (
    <Fragment>
      <Table.HeaderCell>{t('App')}</Table.HeaderCell>
      {showProjectColumn && <Table.HeaderCell>{t('Project')}</Table.HeaderCell>}
      <Table.HeaderCell>{t('Build')}</Table.HeaderCell>
    </Fragment>
  );
}

export function PreprodBuildsCreatedHeaderCell() {
  return <Table.HeaderCell>{t('Created')}</Table.HeaderCell>;
}

interface PreprodBuildsRowCellsProps {
  build: BuildDetailsApiResponse;
  showInteraction: boolean;
  showProjectColumn: boolean;
  rowLink?: {to: string; onClick?: () => void};
  showInstallGroups?: boolean;
  showInstallabilityIndicator?: boolean;
}

const MAX_VISIBLE_INSTALL_GROUPS = 3;

export function PreprodBuildsRowCells({
  build,
  rowLink,
  showInteraction,
  showProjectColumn,
  showInstallGroups = false,
  showInstallabilityIndicator = false,
}: PreprodBuildsRowCellsProps) {
  const buildNumber = getBuildNumber(build.app_info);
  const installGroups = showInstallGroups
    ? (build.distribution_info?.install_groups ?? [])
    : [];
  const visibleInstallGroups = installGroups.slice(0, MAX_VISIBLE_INSTALL_GROUPS);
  const hiddenInstallGroups = installGroups.slice(MAX_VISIBLE_INSTALL_GROUPS);

  return (
    <Fragment>
      {showInteraction && <InteractionStateLayer as="td" />}
      <Table.RowCell justify="start">
        {build.app_info?.name || build.app_info?.app_id ? (
          <Stack gap="xs">
            <Flex align="center" gap="2xs">
              {build.app_info?.platform && (
                <PlatformIcon platform={build.app_info.platform} />
              )}
              <Container paddingLeft="xs">
                <Text size="lg" bold>
                  {rowLink ? (
                    <FullRowLink to={rowLink.to} onClick={rowLink.onClick}>
                      {build.app_info?.name || '--'}
                    </FullRowLink>
                  ) : (
                    build.app_info?.name || '--'
                  )}
                </Text>
              </Container>
              {(build.distribution_info?.is_installable ||
                showInstallabilityIndicator) && (
                <Flex align="center" position="relative">
                  {build.distribution_info?.is_installable ? (
                    <InstallAppButton
                      projectId={build.project_slug}
                      artifactId={build.id}
                      platform={build.app_info.platform ?? null}
                      source="builds_table"
                      variant="icon"
                    />
                  ) : (
                    <Tooltip
                      title={getDistributionErrorTooltip(
                        build.distribution_info?.error_code,
                        build.distribution_info?.error_message
                      )}
                      skipWrapper
                    >
                      <span>
                        <Button
                          aria-label={t('Not installable')}
                          icon={<IconNot variant="danger" size="xs" />}
                          variant="transparent"
                          size="zero"
                          disabled
                        />
                      </span>
                    </Tooltip>
                  )}
                </Flex>
              )}
            </Flex>
            <Flex align="center" gap="xs">
              <Text size="sm" variant="muted">
                {build.app_info?.app_id || '--'}
              </Text>
              {build.app_info?.build_configuration && (
                <Fragment>
                  <Text size="sm" variant="muted">
                    {' • '}
                  </Text>
                  <InfoText
                    title={t('Build configuration')}
                    size="sm"
                    variant="muted"
                    monospace
                  >
                    {build.app_info.build_configuration}
                  </InfoText>
                </Fragment>
              )}
            </Flex>
          </Stack>
        ) : null}
      </Table.RowCell>

      {showProjectColumn && (
        <Table.RowCell justify="start">
          <Text>{build.project_slug}</Text>
        </Table.RowCell>
      )}

      <Table.RowCell justify="start" minWidth={0}>
        <Stack gap="xs" minWidth={0} width="100%">
          <Flex align="center" gap="xs">
            {build.app_info?.version !== null && (
              <Text size="lg" bold>
                {build.app_info?.version}
              </Text>
            )}
            {buildNumber && (
              <Text size="lg" variant="muted">
                ({buildNumber})
              </Text>
            )}
            {build.state === 3 && <IconCheckmark size="sm" variant="success" />}
          </Flex>
          <Flex align="center" gap="xs" minWidth={0}>
            <IconCommit size="xs" />
            <Text size="sm" variant="muted" monospace>
              {(build.vcs_info?.head_sha?.slice(0, 7) || '--').toUpperCase()}
            </Text>
            {build.vcs_info?.pr_number && (
              <Fragment>
                <Text size="sm" variant="muted">
                  #{build.vcs_info?.pr_number}
                </Text>
              </Fragment>
            )}
            {build.vcs_info?.head_ref !== null && (
              <Fragment>
                <Text size="sm" variant="muted">
                  –
                </Text>
                <Flex flex={1} minWidth={0} overflow="hidden">
                  <InfoText
                    title={build.vcs_info?.head_ref || undefined}
                    mode="overflowOnly"
                    size="sm"
                    variant="muted"
                  >
                    {build.vcs_info?.head_ref || t('N/A')}
                  </InfoText>
                </Flex>
              </Fragment>
            )}
          </Flex>
          {visibleInstallGroups.length > 0 && (
            <Flex align="center" gap="xs" wrap="wrap">
              {visibleInstallGroups.map(group => (
                <Tag
                  key={group}
                  style={{maxWidth: '100%', minWidth: 0}}
                  title={group}
                  variant="muted"
                >
                  <Text ellipsis variant="inherit">
                    {group}
                  </Text>
                </Tag>
              ))}
              {hiddenInstallGroups.length > 0 && (
                <Tooltip title={hiddenInstallGroups.join(', ')}>
                  <Tag
                    aria-label={tn(
                      '%s more install group',
                      '%s more install groups',
                      hiddenInstallGroups.length
                    )}
                    variant="muted"
                  >
                    +{hiddenInstallGroups.length}
                  </Tag>
                </Tooltip>
              )}
            </Flex>
          )}
        </Stack>
      </Table.RowCell>
    </Fragment>
  );
}

export function PreprodBuildsCreatedRowCell({build}: {build: BuildDetailsApiResponse}) {
  return (
    <Table.RowCell>
      {build.app_info?.date_added ? (
        <TimeSince date={build.app_info.date_added} unitStyle="short" />
      ) : (
        '-'
      )}
    </Table.RowCell>
  );
}

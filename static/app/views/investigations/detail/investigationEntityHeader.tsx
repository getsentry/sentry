import {Fragment} from 'react';
import {IconIssues} from '@sentry/icons/issues';

import {UserAvatar} from '@sentry/scraps/avatar';
import {Tag} from '@sentry/scraps/badge';
import {formatElapsedDuration} from '@sentry/scraps/duration';
import {EntityHeader} from '@sentry/scraps/entityHeader';
import type {LinkProps} from '@sentry/scraps/link';
import {Text} from '@sentry/scraps/text';
import {Tooltip} from '@sentry/scraps/tooltip';

import {t} from 'sentry/locale';
import {userDisplayName} from 'sentry/utils/formatters';
import {normalizeUrl} from 'sentry/utils/url/normalizeUrl';
import {useOrganization} from 'sentry/utils/useOrganization';
import {getInvestigationAnomalyPath} from 'sentry/views/investigations/anomaly/paths';
import {useAnomalyVariant} from 'sentry/views/investigations/anomaly/variant';
import {getInvestigationSource} from 'sentry/views/investigations/source';
import {getWorkflowStatusBlock} from 'sentry/views/investigations/statusBlock/getSeerStatusBlock';
import type {SeerStatusBlockVariant} from 'sentry/views/investigations/statusBlock/seerStatusBlock';
import type {InvestigationDetail} from 'sentry/views/investigations/types';
import {
  formatSourceType,
  getInvestigationDisplayTitle,
} from 'sentry/views/investigations/utils';

import {ACTIVITY_ELEMENT_ID} from './outline';
import {useInvestigationViewers} from './presence';
import {getWorkflowTiming, useRunSeconds} from './useRunSeconds';

const STATUS_TAG_VARIANT = {
  running: 'info',
  awaitingInput: 'warning',
  failed: 'danger',
  complete: 'success',
  cancelled: 'muted',
} as const satisfies Record<SeerStatusBlockVariant, string>;

interface InvestigationEntityHeaderProps {
  /** `count` is `null` when the comments couldn't be loaded. */
  comments: {
    count: number | null;
    hasMore: boolean;
    isLoading: boolean;
    onClick: () => void;
  } | null;
  investigation: InvestigationDetail;
  /** Where the title links to; without it, the title is text. */
  titleTo?: LinkProps['to'];
}

export function InvestigationEntityHeader({
  comments,
  investigation,
  titleTo,
}: InvestigationEntityHeaderProps) {
  const organization = useOrganization();
  const [anomalyVariant] = useAnomalyVariant();
  const workflow = investigation.workflowReport;
  const status = workflow && getWorkflowStatusBlock(workflow);
  const runSeconds = useRunSeconds(workflow && getWorkflowTiming(workflow));
  const viewers = useInvestigationViewers(investigation.id);
  const source = getInvestigationSource(investigation);
  const participants = workflow?.participants ?? [];

  const title = {
    label: t('Investigation'),
    value: getInvestigationDisplayTitle(investigation),
    tags: [
      status ? (
        <Tag key="status" variant={STATUS_TAG_VARIANT[status.variant]}>
          {status.statusLabel}
        </Tag>
      ) : null,
    ],
  };

  return (
    <EntityHeader
      maxWidth="xl"
      title={titleTo ? {...title, type: 'link', to: titleTo} : {...title, type: 'text'}}
      people={{
        label: t('Viewed by'),
        users: viewers.users,
        total: viewers.total,
        isLoading: viewers.isLoading,
        getUserStatus: viewers.getUserStatus,
        renderTooltip: user => {
          return (
            <Fragment>
              <Tooltip.Header trailingItems={viewers.getViewedTime(user)}>
                {t('Viewed by')}
              </Tooltip.Header>
              <Tooltip.Grid>
                <Tooltip.Row>
                  <Text size="sm">{userDisplayName(user)}</Text>
                </Tooltip.Row>
              </Tooltip.Grid>
            </Fragment>
          );
        },
      }}
      stats={{
        label: t('Investigation stats'),
        items: [
          workflow
            ? {
                label: t('Run time'),
                value:
                  runSeconds === null ? null : formatElapsedDuration(runSeconds * 1000),
              }
            : null,
          comments
            ? {
                label: t('Comments'),
                value: {
                  type: 'link',
                  content:
                    comments.count !== null && comments.hasMore
                      ? `${comments.count}+`
                      : comments.count,
                  to: {hash: ACTIVITY_ELEMENT_ID},
                  onClick: event => {
                    event.preventDefault();
                    comments.onClick();
                  },
                },
                isLoading: comments.isLoading,
              }
            : null,
        ],
      }}
      metadata={{
        label: t('Investigation properties'),
        items: [
          source.groupId
            ? {
                type: 'link',
                label: t('Source'),
                value: source.monitorName ?? t('View issue'),
                to: normalizeUrl(
                  `/organizations/${organization.slug}/issues/${source.groupId}/`
                ),
                leadingGraphic: <IconIssues size="md" variant="muted" />,
              }
            : investigation.sourceType === 'detector' &&
                investigation.source?.snapshot?.type === 'anomaly' &&
                anomalyVariant === 'page'
              ? {
                  type: 'link',
                  label: t('Source'),
                  value: t('View anomaly'),
                  to: getInvestigationAnomalyPath(organization.slug, investigation.id),
                }
              : {
                  type: 'text',
                  label: t('Source'),
                  value: formatSourceType(investigation.sourceType),
                },
          {
            type: 'date',
            label: t('Last update'),
            date: investigation.dateUpdated,
            mode: 'full',
          },
          participants.length > 0
            ? {
                type: 'list',
                label: t('Participants'),
                mode: 'full',
                maxVisible: 2,
                items: participants.map(({name, email}, index) => {
                  const key = `${email ?? name}:${index}`;
                  return {
                    key,
                    type: 'text',
                    value: name,
                    tooltip: email,
                    leadingGraphic: (
                      <UserAvatar
                        user={{
                          id: key,
                          name,
                          email: email ?? '',
                          username: '',
                          ip_address: '',
                        }}
                        size={16}
                      />
                    ),
                  };
                }),
              }
            : null,
        ],
      }}
    />
  );
}

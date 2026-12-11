import {Fragment} from 'react';
import {IconIssues} from '@sentry/icons/issues';

import {UserAvatar} from '@sentry/scraps/avatar';
import {Tag} from '@sentry/scraps/badge';
import {formatElapsedDuration} from '@sentry/scraps/duration';
import {EntityHeader} from '@sentry/scraps/entityHeader';
import {getRelativeDate} from '@sentry/scraps/relativeTime';
import {Text} from '@sentry/scraps/text';
import {Tooltip} from '@sentry/scraps/tooltip';

import {t} from 'sentry/locale';
import type {AvatarUser} from 'sentry/types/user';
import {userDisplayName} from 'sentry/utils/formatters';
import {normalizeUrl} from 'sentry/utils/url/normalizeUrl';
import {useOrganization} from 'sentry/utils/useOrganization';
import {getInvestigationSource} from 'sentry/views/investigations/source';
import type {SeerStatusBlockVariant} from 'sentry/views/investigations/statusBlock/seerStatusBlock';
import type {
  InvestigationDetail,
  InvestigationViewer,
} from 'sentry/views/investigations/types';
import {
  formatSourceType,
  getInvestigationDisplayTitle,
  getInvestigationPath,
} from 'sentry/views/investigations/utils';

import {ACTIVITY_ELEMENT_ID} from './outline';
import {useInvestigationViewers} from './presence';
import type {InvestigationRun} from './runTimer';

const STATUS_TAG_VARIANT = {
  running: 'info',
  awaitingInput: 'warning',
  failed: 'danger',
  complete: 'success',
  cancelled: 'muted',
} as const satisfies Record<SeerStatusBlockVariant, string>;

interface InvestigationEntityHeaderProps {
  comments: {count: number; hasMore: boolean; onClick: () => void} | null;
  investigation: InvestigationDetail;
  run: InvestigationRun | null;
  titleType: 'text' | 'link';
}

export function getViewerPresentation({
  active,
  lastSeen,
}: Pick<InvestigationViewer, 'active' | 'lastSeen'>) {
  if (active) {
    return {status: {description: t('viewing now')}, tooltipTime: t('Now')};
  }
  const viewedAgo = getRelativeDate(lastSeen);
  return {
    status: {variant: 'muted' as const, description: t('viewed %s', viewedAgo)},
    tooltipTime: viewedAgo,
  };
}

export function InvestigationEntityHeader({
  comments,
  investigation,
  run,
  titleType,
}: InvestigationEntityHeaderProps) {
  const organization = useOrganization();
  const workflow = investigation.workflowReport;
  const viewers = useInvestigationViewers(investigation.id);
  const source = getInvestigationSource(investigation);
  const participants = workflow?.participants ?? [];

  const title = {
    label: t('Investigation'),
    value: getInvestigationDisplayTitle(investigation),
    tags: [
      run?.status ? (
        <Tag key="status" variant={STATUS_TAG_VARIANT[run.status.variant]}>
          {run.status.statusLabel}
        </Tag>
      ) : null,
    ],
  };

  const getPresentation = (user: AvatarUser) => {
    const viewer = viewers.getViewer(user.id);
    return viewer ? getViewerPresentation(viewer) : undefined;
  };

  return (
    <EntityHeader
      maxWidth="xl"
      title={
        titleType === 'link'
          ? {
              ...title,
              type: 'link',
              to: getInvestigationPath(organization.slug, investigation.id),
            }
          : {...title, type: 'text'}
      }
      people={{
        label: t('Viewed by'),
        users: viewers.users,
        total: viewers.total,
        isLoading: viewers.isLoading,
        getUserStatus: user => getPresentation(user)?.status,
        renderTooltip: user => {
          return (
            <Fragment>
              <Tooltip.Header trailingItems={getPresentation(user)?.tooltipTime}>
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
          run
            ? {
                label: t('Run time'),
                value:
                  run.seconds === null ? null : formatElapsedDuration(run.seconds * 1000),
                isLoading: run.isLoading,
              }
            : null,
          comments
            ? {
                label: t('Comments'),
                value: {
                  type: 'link',
                  content: comments.hasMore ? `${comments.count}+` : comments.count,
                  to: {hash: ACTIVITY_ELEMENT_ID},
                  onClick: event => {
                    event.preventDefault();
                    comments.onClick();
                  },
                },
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
                    value: name || email || '',
                    tooltip: name && email ? email : undefined,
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

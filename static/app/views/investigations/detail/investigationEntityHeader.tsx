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
import type {AvatarUser} from 'sentry/types/user';
import {userDisplayName} from 'sentry/utils/formatters';
import {normalizeUrl} from 'sentry/utils/url/normalizeUrl';
import {useOrganization} from 'sentry/utils/useOrganization';
import {getInvestigationSource} from 'sentry/views/investigations/source';
import type {SeerStatusBlockVariant} from 'sentry/views/investigations/statusBlock/seerStatusBlock';
import type {
  InvestigationDetail,
  WorkflowReport,
} from 'sentry/views/investigations/types';
import {
  formatSourceType,
  getInvestigationDisplayTitle,
} from 'sentry/views/investigations/utils';

import {ACTIVITY_ELEMENT_ID} from './outline';
import {useInvestigationViewers} from './presence';
import {useRunSeconds, type InvestigationRun} from './runTimer';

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
  run: InvestigationRun | null;
  /** Where the title links to; without it, the title is text. */
  titleTo?: LinkProps['to'];
}

type Participant = NonNullable<WorkflowReport['participants']>[number];

/** Participants aren't Sentry users, so their avatar is a letter avatar built from the name and email. */
function participantToAvatarUser({name, email}: Participant, id: string): AvatarUser {
  return {id, name, email: email ?? '', username: '', ip_address: ''};
}

export function InvestigationEntityHeader({
  comments,
  investigation,
  run,
  titleTo,
}: InvestigationEntityHeaderProps) {
  const organization = useOrganization();
  const runSeconds = useRunSeconds(run?.timing);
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
          run
            ? {
                label: t('Run time'),
                value:
                  runSeconds === null ? null : formatElapsedDuration(runSeconds * 1000),
                isLoading: run.isLoading,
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
                items: participants.map((participant, index) => {
                  const {name, email} = participant;
                  const key = `${email ?? name}:${index}`;
                  return {
                    key,
                    type: 'text',
                    value: name || email || '',
                    tooltip: name && email ? email : undefined,
                    leadingGraphic: (
                      <UserAvatar
                        user={participantToAvatarUser(participant, key)}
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

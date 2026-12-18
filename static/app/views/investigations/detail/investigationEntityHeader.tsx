import {Fragment} from 'react';
import {IconIssues} from '@sentry/icons/issues';

import {UserAvatar} from '@sentry/scraps/avatar';
import {Tag} from '@sentry/scraps/badge';
import {formatElapsedDuration} from '@sentry/scraps/duration';
import {
  EntityHeader,
  type EntityHeaderMetadataItemProps,
} from '@sentry/scraps/entityHeader';
import type {LinkProps} from '@sentry/scraps/link';
import {Text} from '@sentry/scraps/text';
import {Tooltip} from '@sentry/scraps/tooltip';

import {t} from 'sentry/locale';
import {userDisplayName} from 'sentry/utils/formatters';
import {ellipsize} from 'sentry/utils/string/ellipsize';
import {normalizeUrl} from 'sentry/utils/url/normalizeUrl';
import {useOrganization} from 'sentry/utils/useOrganization';
import {makeMonitorDetailsPathname} from 'sentry/views/detectors/pathnames';
import {getInvestigationSource} from 'sentry/views/investigations/source';
import {getWorkflowStatusBlock} from 'sentry/views/investigations/statusBlock/getSeerStatusBlock';
import type {SeerStatusBlockVariant} from 'sentry/views/investigations/statusBlock/seerStatusBlock';
import type {InvestigationDetail} from 'sentry/views/investigations/types';
import {
  formatSourceType,
  getActorName,
  getInvestigationDisplayTitle,
} from 'sentry/views/investigations/utils';
import {getStrategyLabel} from 'sentry/views/seerWorkflows/strategies';
import {
  getAutomationDetailPath,
  useAutomationsEnabled,
} from 'sentry/views/seerWorkflows/utils';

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

/** The trigger's type and name, linked to its page when it has one to open. */
function useTriggerMetadata(
  trigger: InvestigationDetail['trigger']
): EntityHeaderMetadataItemProps | null {
  const organization = useOrganization();
  const automationsEnabled = useAutomationsEnabled();

  switch (trigger?.type) {
    case 'user':
      return {
        type: 'text',
        label: t('User'),
        value: getActorName(trigger.user),
        mode: 'full',
      };
    case 'automation': {
      const {id, name, strategy} = trigger.automation;
      const item = {
        label: t('Automation'),
        value: name ?? getStrategyLabel(strategy),
        mode: 'full',
      } as const;
      return automationsEnabled
        ? {...item, type: 'link', to: getAutomationDetailPath(organization.slug, id)}
        : {...item, type: 'text'};
    }
    case 'detector': {
      const {id, name} = trigger.detector;
      const item = {label: t('Monitor'), mode: 'full'} as const;
      return name === null
        ? {...item, type: 'text', value: t('Deleted')}
        : {
            ...item,
            type: 'link',
            value: name,
            to: makeMonitorDetailsPathname(organization.slug, id),
          };
    }
    default:
      return null;
  }
}

// A prompt can be pages long, and a tooltip can't scroll.
const MAX_PROMPT_LENGTH = 500;

function PromptTooltip({prompt}: {prompt: string}) {
  return (
    <Fragment>
      <Tooltip.Header>{t('Original prompt')}</Tooltip.Header>
      <Tooltip.Grid>
        <Tooltip.Row>
          <Text size="sm" wrap="pre-wrap">
            {ellipsize(prompt, MAX_PROMPT_LENGTH)}
          </Text>
        </Tooltip.Row>
      </Tooltip.Grid>
    </Fragment>
  );
}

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
  const workflow = investigation.workflowReport;
  const status = workflow && getWorkflowStatusBlock(workflow);
  const runSeconds = useRunSeconds(workflow && getWorkflowTiming(workflow));
  const viewers = useInvestigationViewers(investigation.id);
  const source = getInvestigationSource(investigation);
  const prompt = investigation.source?.prompt;
  const triggerMetadata = useTriggerMetadata(investigation.trigger);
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
          triggerMetadata,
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
            : triggerMetadata && !prompt
              ? null
              : {
                  type: 'text',
                  label: t('Source'),
                  value: formatSourceType(investigation.sourceType),
                  tooltip: prompt ? <PromptTooltip prompt={prompt} /> : undefined,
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

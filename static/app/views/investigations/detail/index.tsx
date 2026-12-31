import {Fragment} from 'react';
import {useNavigate} from 'react-router';
import {IconCopy} from '@sentry/icons/copy';
import {IconDelete} from '@sentry/icons/delete';
import {IconEllipsis} from '@sentry/icons/ellipsis';
import {IconInput} from '@sentry/icons/input';
import {IconLink} from '@sentry/icons/link';
import {IconOpen} from '@sentry/icons/open';
import {IconSeer} from '@sentry/icons/seer';
import {IconStack} from '@sentry/icons/stack';
import {useQueryClient} from '@tanstack/react-query';

import {openConfirmModal} from '@sentry/scraps/confirm';
import {Stack} from '@sentry/scraps/layout';
import {toast} from '@sentry/scraps/toast';

import {AnalyticsArea} from 'sentry/components/analyticsArea';
import {LoadingIndicator} from 'sentry/components/loadingIndicator';
import {SentryDocumentTitle} from 'sentry/components/sentryDocumentTitle';
import {t} from 'sentry/locale';
import {isNotFoundError} from 'sentry/utils/requestError/requestError';
import {useCopyToClipboard} from 'sentry/utils/useCopyToClipboard';
import {useIsSentryEmployee} from 'sentry/utils/useIsSentryEmployee';
import {useOrganization} from 'sentry/utils/useOrganization';
import {useParams} from 'sentry/utils/useParams';
import {
  getInvestigationDetailQueryOptions,
  useDeleteInvestigationMutation,
  useDuplicateInvestigationMutation,
} from 'sentry/views/investigations/api';
import {useInvestigationAskSeer} from 'sentry/views/investigations/investigationLLMContext';
import {useOpenRenameInvestigationModal} from 'sentry/views/investigations/renameInvestigationModal';
import type {InvestigationDetail} from 'sentry/views/investigations/types';
import {
  getInvestigationAgentTraceUrl,
  getInvestigationDisplayTitle,
  getInvestigationPath,
  getInvestigationsPath,
  getRenameDisabledReason,
} from 'sentry/views/investigations/utils';
import {TopBar} from 'sentry/views/navigation/topBar';
import {NotFoundPage} from 'sentry/views/notFoundPage';
import {RouteError} from 'sentry/views/routeError';
import {useLLMContext} from 'sentry/views/seerExplorer/contexts/llmContext';
import {registerLLMContext} from 'sentry/views/seerExplorer/contexts/registerLLMContext';

import {InvestigationAccess} from './investigationAccess';
import {InvestigationPageContent} from './investigationPageContent';
import {useInvestigationDetail} from './useInvestigationDetail';

function InvestigationDetailPageInner({
  investigation,
}: {
  investigation: InvestigationDetail;
}) {
  const organization = useOrganization();
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const {copy} = useCopyToClipboard();
  const displayedTitle = getInvestigationDisplayTitle(investigation);
  const openRenameModal = useOpenRenameInvestigationModal();
  const renameDisabledReason = getRenameDisabledReason(investigation);
  const {getLLMContext} = useLLMContext();
  const askSeer = useInvestigationAskSeer();
  const isSentryEmployee = useIsSentryEmployee();
  // The trace is an internal view, so only employees get the link.
  const agentTraceUrl = isSentryEmployee
    ? getInvestigationAgentTraceUrl(investigation)
    : null;
  const duplicateMutation = useDuplicateInvestigationMutation(organization.slug, {
    onSuccess: duplicate => {
      toast.success(t('Investigation duplicated.'));
      navigate(getInvestigationPath(organization.slug, duplicate.id));
    },
    onError: () => toast.error(t('Unable to duplicate investigation.')),
  });
  const deleteMutation = useDeleteInvestigationMutation(organization.slug, {
    onSuccess: () => {
      queryClient.removeQueries({
        queryKey: getInvestigationDetailQueryOptions(organization.slug, investigation.id)
          .queryKey,
        exact: true,
      });
      toast.success(t('Investigation deleted.'));
      navigate(getInvestigationsPath(organization.slug));
    },
    onError: () => toast.error(t('Unable to delete investigation.')),
  });

  return (
    <Fragment>
      <SentryDocumentTitle title={displayedTitle} orgSlug={organization.slug} />
      <TopBar.Slot
        name="breadcrumbs"
        title={{
          type: 'page-title',
          label: displayedTitle,
          trailingActions: {
            type: 'menu',
            items: [
              ...(askSeer
                ? [
                    {
                      key: 'ask-seer',
                      label: t('Ask Seer'),
                      leadingItems: <IconSeer />,
                      onAction: () =>
                        askSeer({
                          prompt: t(
                            'What would you like to know about this investigation?'
                          ),
                          // This node with everything beneath it, so the
                          // hypotheses and blocks on screen come along.
                          context: getLLMContext(true).nodes[0],
                        }),
                    },
                  ]
                : []),
              {
                key: 'copy-link',
                label: t('Copy link'),
                leadingItems: <IconLink />,
                onAction: () =>
                  copy(
                    `${window.location.origin}${getInvestigationPath(
                      organization.slug,
                      investigation.id
                    )}`,
                    {successMessage: t('Investigation link copied.')}
                  ),
              },
              ...(agentTraceUrl
                ? [
                    {
                      key: 'agent-trace',
                      label: t('Open agent trace'),
                      leadingItems: <IconOpen />,
                      externalHref: agentTraceUrl,
                    },
                  ]
                : []),
              {
                key: 'rename',
                label: t('Rename'),
                leadingItems: <IconInput />,
                disabled: Boolean(renameDisabledReason),
                tooltip: renameDisabledReason,
                onAction: () => openRenameModal(investigation, displayedTitle),
              },
              {
                key: 'duplicate',
                label: t('Duplicate'),
                leadingItems: <IconCopy />,
                onAction: () => duplicateMutation.mutate(investigation),
              },
              {
                key: 'delete',
                label: t('Delete'),
                leadingItems: <IconDelete />,
                priority: 'danger',
                onAction: () =>
                  openConfirmModal({
                    message: t('Are you sure you want to delete this investigation?'),
                    priority: 'danger',
                    confirmText: t('Delete'),
                    onConfirm: () => deleteMutation.mutate(investigation),
                  }),
              },
            ],
            triggerLabel: t('Investigation actions'),
            triggerIcon: <IconEllipsis />,
          },
        }}
        items={[
          {
            type: 'link',
            label: t('Investigations'),
            to: getInvestigationsPath(organization.slug),
            leadingGraphic: <IconStack size="md" />,
          },
        ]}
      />
      <InvestigationPageContent investigation={investigation} />
    </Fragment>
  );
}

const InvestigationDetailPage = registerLLMContext(
  'investigation',
  InvestigationDetailPageInner
);

export function InvestigationBootstrapPage({investigationId}: {investigationId: string}) {
  const organization = useOrganization();
  const {
    data: investigation,
    error,
    isError,
    isPending,
  } = useInvestigationDetail(investigationId);

  if (isPending && !investigation) {
    return <LoadingIndicator />;
  }
  if (isNotFoundError(error) && !investigation) {
    return (
      <Stack flex={1} padding="2xl 3xl">
        <NotFoundPage
          title={t('Unknown Investigation')}
          parent={t('Investigations')}
          returnTo={{
            label: t('Go to investigations'),
            to: getInvestigationsPath(organization.slug),
          }}
        />
      </Stack>
    );
  }
  if (isError && !investigation) {
    return (
      <Stack flex={1} padding="2xl 3xl">
        <RouteError error={error} />
      </Stack>
    );
  }
  if (!investigation) {
    return null;
  }

  return <InvestigationDetailPage investigation={investigation} />;
}

export default function InvestigationDetailView() {
  const {investigationId} = useParams<{investigationId: string}>();

  return (
    <AnalyticsArea name="investigations.details" overrideParent>
      <InvestigationAccess>
        <InvestigationBootstrapPage investigationId={investigationId} />
      </InvestigationAccess>
    </AnalyticsArea>
  );
}

import {useEffect, useEffectEvent} from 'react';
import {
  queryOptions,
  useMutationState,
  useQuery,
  useQueryClient,
} from '@tanstack/react-query';
import {motion} from 'motion/react';

import {Alert} from '@sentry/scraps/alert';
import {Button, LinkButton} from '@sentry/scraps/button';
import {Container, Stack} from '@sentry/scraps/layout';
import {usePictureInPicture} from '@sentry/scraps/pictureInPicture';
import {Text} from '@sentry/scraps/text';

import {Placeholder} from 'sentry/components/placeholder';
import {t} from 'sentry/locale';
import type {OrganizationIntegration} from 'sentry/types/integrations';
import {canManageIntegrations} from 'sentry/utils/integrationUtil';
import {useReplayForCriticalFlow} from 'sentry/utils/replays/useReplayForCriticalFlow';
import {useOrganization} from 'sentry/utils/useOrganization';
import type {
  ConnectScmData,
  PendingUserInput,
  RespondToUserInputOptions,
} from 'sentry/views/seerExplorer/types';
import {getProviderConfigUrl} from 'sentry/views/settings/organizationRepositories/getProviderConfigUrl';
import {organizationIntegrationsQueryOptions} from 'sentry/views/settings/organizationRepositories/hooks/organizationIntegrationsQueryOptions';

import {openConnectScmModal} from './connectScmModal';
import {
  repoAccessInstallScope,
  repoAccessQueryOptions,
  type RepoAccess,
} from './repoAccessQuery';
import {
  getRequestInstallKey,
  getTitles,
  RequestInstallButton,
  SCM_CATEGORY,
  type RequestFailureReason,
} from './requestInstallButton';

function autoResumeOptions(orgSlug: string, pauseId: string) {
  return queryOptions({
    queryKey: ['seer-explorer-scm-auto-resume', orgSlug, pauseId],
    queryFn: (): 'attempted' | 'failed' | null => null,
    initialData: null,
    enabled: false,
    gcTime: Infinity,
  });
}

type Problem = {body: string} & (
  | {
      /**
       * The fix is installing source control, which only Sentry owners, managers and admins can
       * do; members request it from the owners.
       */
      needsInstall: true;
    }
  | {
      fix: {label: string; to: string} | {href: string; label: string};
      needsInstall: false;
      requestReason?: RequestFailureReason;
    }
);

function getManageReposUrl(
  integrations: OrganizationIntegration[],
  repoName: string
): string | undefined {
  const owner = repoName.split('/')[0]?.toLowerCase();
  return (
    integrations
      .filter(
        i =>
          i.status === 'active' &&
          i.domainName?.split('/').slice(1).join('/').toLowerCase() === owner
      )
      .map(i => getProviderConfigUrl(i))
      .find(url => url !== null) ?? undefined
  );
}

/**
 * What's stopping Seer from opening the repo, and how to fix it. Null when nothing Sentry can
 * name is, so Continue is the way forward.
 */
function getProblem(
  access: RepoAccess,
  orgSlug: string,
  manageReposUrl: string | undefined
): Problem | null {
  const integrationsPath = `/settings/${orgSlug}/integrations/?category=${encodeURIComponent(SCM_CATEGORY)}`;

  if (access.syncFailure) {
    return {
      body: t("Sentry couldn't finish importing repositories."),
      fix: {label: t('Go to repositories'), to: `/settings/${orgSlug}/repos/`},
      needsInstall: false,
    };
  }
  switch (access.status) {
    case 'unknown':
      return null;
    case 'no_scm_integration':
      return {
        body: t('No source control is connected to this organization.'),
        needsInstall: true,
      };
    case 'scm_account_not_connected':
      return {
        body: access.connectedAccounts.length
          ? t(
              "This repo's account isn't connected to this organization. Connected: %s.",
              access.connectedAccounts.join(', ')
            )
          : t("This repo's account isn't connected to this organization."),
        needsInstall: true,
      };
    case 'repo_not_in_sentry':
      if (manageReposUrl) {
        return {
          body: t(
            "This repo isn't in Sentry. Check its name. If it's right, give Sentry access to it with Manage repositories."
          ),
          fix: {label: t('Manage repositories'), href: manageReposUrl},
          needsInstall: false,
          requestReason: 'repo_not_in_sentry',
        };
      }
      return {
        body: t(
          "This repo isn't in Sentry. Check its name, and that Sentry has access to it."
        ),
        fix: {label: t('Go to repositories'), to: `/settings/${orgSlug}/repos/`},
        needsInstall: false,
        requestReason: 'repo_not_in_sentry',
      };
    default:
      return {
        body: t("Seer couldn't open this repo."),
        fix: {label: t('Go to integrations'), to: integrationsPath},
        needsInstall: false,
      };
  }
}

/**
 * A button that opens where to fix the problem in a new tab, one that acts here, or one that
 * asks the organization's owners to install source control.
 */
type PromptAction =
  | {label: string; to: string}
  | {href: string; label: string}
  | {label: string; onClick: () => void}
  | {
      failureReason: RequestFailureReason | undefined;
      requestMessage: string;
      requested: boolean;
    };

/** What the popup says. Every version has the same layout. */
interface Prompt {
  /**
   * The buttons. The first is the way forward: where to fix the problem (or, for a member,
   * asking the owners to), or Continue when Sentry can't say what's wrong.
   */
  actions: PromptAction[];
  /** Null while it's checking, when placeholders stand in for the text and the buttons. */
  body: string | null;
  title: string;
  variant: 'muted' | 'warning';
  hint?: string;
}

/** What to say, given this pause's latest answer (if any) and whether the check failed. */
function getPrompt({
  access,
  checkFailed,
  repoName,
  orgSlug,
  manageReposUrl,
  findingManageReposUrl,
  canInstall,
  requestedMessages,
  onConnect,
  onContinue,
}: {
  access: RepoAccess | undefined;
  /** Whether the user can install integrations, which members can't. */
  canInstall: boolean;
  checkFailed: boolean;
  findingManageReposUrl: boolean;
  manageReposUrl: string | undefined;
  onConnect: () => void;
  onContinue: () => void;
  orgSlug: string;
  /** Null when there's no repo: a list of repos came back empty. */
  repoName: string | null;
  /** The messages of the member's requests to the owners during this pause. */
  requestedMessages: string[];
}): Prompt {
  const continueRun = {label: t('Continue'), onClick: onContinue};
  const titles = getTitles(repoName);

  if (!access) {
    // No answer for this pause yet, so whatever was wrong may already be fixed.
    if (!checkFailed) {
      return {title: titles.checking, variant: 'muted', body: null, actions: []};
    }
    return {
      title: titles.couldntCheck,
      variant: 'warning',
      body: t('Continue and Seer will try again.'),
      actions: [continueRun],
    };
  }

  if (access.status === 'repos_syncing') {
    if (!repoName) {
      return {
        title: t("Source control is connected. Getting this organization's repos."),
        variant: 'muted',
        body: t('This usually takes a few seconds.'),
        actions: [],
      };
    }
    return {
      title: titles.checking,
      variant: 'muted',
      body: t('Sentry is importing repositories.'),
      actions: [],
    };
  }
  if (findingManageReposUrl) {
    return {title: titles.checking, variant: 'muted', body: null, actions: []};
  }
  const problem = getProblem(access, orgSlug, canInstall ? manageReposUrl : undefined);
  if (!problem) {
    return {
      title: titles.cant,
      variant: 'warning',
      body: t(
        "Sentry can't tell what's wrong. Check the repo name, or continue and Seer will try again."
      ),
      actions: [continueRun],
    };
  }

  const requestReason = problem.needsInstall ? undefined : problem.requestReason;
  const mustRequest =
    !canInstall && (problem.needsInstall || requestReason !== undefined);
  const requestMessage = `${titles.requestStart} ${problem.body}`;
  const requested = mustRequest && requestedMessages.includes(requestMessage);
  const fix: PromptAction = mustRequest
    ? {requestMessage, requested, failureReason: requestReason}
    : problem.needsInstall
      ? {label: t('Connect source control'), onClick: onConnect}
      : problem.fix;
  const hint = mustRequest
    ? requestReason
      ? t('Request access from your Sentry organization owners.')
      : t('Request source control from your Sentry organization owners.')
    : undefined;

  return {
    title: titles.cant,
    variant: 'warning',
    body: problem.body,
    hint,
    actions: [fix],
  };
}

interface ConnectScmBlockProps {
  pendingInput: PendingUserInput;
  respondToUserInput: (
    inputId: string,
    responseData?: Record<string, unknown>,
    options?: RespondToUserInputOptions
  ) => void;
}

/**
 * The prompt above the composer while a run waits on a repo it couldn't open, or on source
 * control after a list of repos came back empty. It checks while the tab is visible.
 * Before the first answer it shows that it's checking or that it couldn't check; subsequent
 * failures keep the last answer. Once Seer has access, the run resumes by itself once per pause.
 */
export function ConnectScmBlock({
  pendingInput,
  respondToUserInput,
}: ConnectScmBlockProps) {
  const data = pendingInput.data as ConnectScmData;
  const repoName = data.repo_name;
  const organization = useOrganization();
  // The messages of the member's requests to the owners during this pause.
  const requestedMessages = useMutationState({
    filters: {mutationKey: getRequestInstallKey(pendingInput.id), status: 'success'},
    select: mutation => mutation.state.variables as string,
  });
  const {data: integrationId} = useQuery(
    repoAccessInstallScope(organization.slug, pendingInput.id)
  );
  // A failed check keeps the last answer, so this is this pause's latest answer.
  const {data: access, isError: checkFailed} = useQuery({
    ...repoAccessQueryOptions({
      orgSlug: organization.slug,
      repoName,
      integrationId: integrationId ?? undefined,
      checkId: pendingInput.id,
    }),
  });

  const canAccess = access?.status === 'found';
  const canInstall = canManageIntegrations(organization);
  const needsManageReposUrl =
    access?.status === 'repo_not_in_sentry' && repoName !== null && canInstall;
  const {data: integrations, isPending: integrationsPending} = useQuery({
    ...organizationIntegrationsQueryOptions({organization}),
    enabled: needsManageReposUrl,
  });
  const manageReposUrl =
    integrations && repoName ? getManageReposUrl(integrations, repoName) : undefined;
  const queryClient = useQueryClient();
  const {data: resumeStatus} = useQuery(
    autoResumeOptions(organization.slug, pendingInput.id)
  );
  const autoResume = useEffectEvent(() => {
    const {queryKey} = autoResumeOptions(organization.slug, pendingInput.id);
    if (!queryClient.getQueryData(queryKey)) {
      queryClient.setQueryData(queryKey, 'attempted');
      respondToUserInput(
        pendingInput.id,
        {decision: 'retry'},
        {onError: () => queryClient.setQueryData(queryKey, 'failed')}
      );
    }
  });

  useEffect(() => {
    if (canAccess) {
      autoResume();
    }
  }, [canAccess]);

  const {pipWindow, closePipWindow} = usePictureInPicture();

  useReplayForCriticalFlow({flowName: 'seer_connect_scm'});

  function openConnectModal() {
    openConnectScmModal({organization, inputId: pendingInput.id, repoName});
  }

  if (canAccess && resumeStatus !== 'failed') {
    return null;
  }

  if (canAccess || access?.status === 'repo_ambiguous') {
    return (
      <Container padding="0 xl">
        <Alert variant="danger">
          {canAccess
            ? t("Seer couldn't resume the chat.")
            : t("Seer couldn't open this repository.")}
        </Alert>
      </Container>
    );
  }

  const prompt: Prompt = pipWindow
    ? {
        title: getTitles(repoName).cant,
        variant: 'warning',
        body: t('To fix this, move the chat back into the main window.'),
        actions: [{label: t('Move chat back'), onClick: closePipWindow}],
      }
    : getPrompt({
        access,
        checkFailed,
        repoName,
        orgSlug: organization.slug,
        manageReposUrl,
        findingManageReposUrl: needsManageReposUrl && integrationsPending,
        canInstall,
        requestedMessages,
        onConnect: openConnectModal,
        onContinue: () => respondToUserInput(pendingInput.id, {decision: 'retry'}),
      });
  const isChecking = prompt.body === null;
  const otherWays = repoName
    ? t('You can also tell Seer to use a different repo or continue without code.')
    : t('You can also tell Seer to continue without code.');

  return (
    <Container padding="0 xl">
      <motion.div initial={{opacity: 0, y: 10}} animate={{opacity: 1, y: 0}}>
        <Alert variant={prompt.variant}>
          <Stack gap="lg">
            <Stack gap="xs">
              <Text bold>{prompt.title}</Text>
              {isChecking ? (
                <Placeholder height="1em" width="80%" testId="repo-access-checking" />
              ) : (
                <Text size="sm">{prompt.body}</Text>
              )}
              {!isChecking &&
                (prompt.hint ? (
                  <Text size="sm">{`${prompt.hint} ${otherWays}`}</Text>
                ) : (
                  <Text size="sm" variant="muted">
                    {otherWays}
                  </Text>
                ))}
            </Stack>
            {isChecking ? (
              <Placeholder height="28px" width="160px" />
            ) : (
              <Stack gap="sm" align="start">
                {prompt.actions.map((action, index) => {
                  if ('requestMessage' in action) {
                    return (
                      <RequestInstallButton
                        key="request-installation"
                        failureReason={action.failureReason}
                        message={action.requestMessage}
                        pauseId={pendingInput.id}
                        repoName={repoName}
                        requested={action.requested}
                      />
                    );
                  }
                  const variant = index === 0 ? 'primary' : undefined;
                  if ('href' in action) {
                    return (
                      <LinkButton
                        key={action.label}
                        href={action.href}
                        external
                        size="sm"
                        variant={variant}
                      >
                        {action.label}
                      </LinkButton>
                    );
                  }
                  return 'to' in action ? (
                    <LinkButton
                      key={action.label}
                      to={action.to}
                      openInNewTab
                      size="sm"
                      variant={variant}
                    >
                      {action.label}
                    </LinkButton>
                  ) : (
                    <Button
                      key={action.label}
                      size="sm"
                      variant={variant}
                      onClick={action.onClick}
                    >
                      {action.label}
                    </Button>
                  );
                })}
              </Stack>
            )}
          </Stack>
        </Alert>
      </motion.div>
    </Container>
  );
}

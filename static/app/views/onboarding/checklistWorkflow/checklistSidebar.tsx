import {Fragment, type ReactNode} from 'react';
import {IconCircle} from '@sentry/icons/circle';
import {IconCircleCheckmark} from '@sentry/icons/circleCheckmark';
import {IconCircleFill} from '@sentry/icons/circleFill';
import {IconSentry} from '@sentry/icons/sentry';

import {DescriptionList} from '@sentry/scraps/descriptionList';
import {Container, Flex, Stack} from '@sentry/scraps/layout';
import {Link} from '@sentry/scraps/link';
import {Separator} from '@sentry/scraps/separator';
import {Text} from '@sentry/scraps/text';

import {t, tct} from 'sentry/locale';
import {useOrganization} from 'sentry/utils/useOrganization';

import {
  CHECKLIST_STAGES,
  useChecklistSelections,
  useChecklistStep,
  type ChecklistStageId,
} from './checklistContext';
import {useChecklistData} from './checklistDataContext';

function SectionLabel({children}: {children: ReactNode}) {
  return (
    <Text size="sm" bold variant="muted">
      {children}
    </Text>
  );
}

/**
 * The overview beside every step: where the user is in the setup, what is
 * already connected, and the ways to leave the flow early.
 */
export function ChecklistSidebar() {
  const organization = useOrganization();
  const {projectPick} = useChecklistData();
  const project =
    projectPick && projectPick.kind !== 'create' ? projectPick.project : null;

  return (
    <Container
      as="aside"
      aria-label={t('Your setup')}
      background="secondary"
      borderLeftColor="primary"
      padding={{xs: 'xl', md: '3xl'}}
    >
      <Stack justify="between" gap="3xl" height="100%">
        <Stack gap="3xl">
          <Flex justify="between" align="center" gap="md">
            <Flex align="center" gap="sm">
              <IconSentry size="lg" />
              <Text bold size="lg">
                {t('Sentry')}
              </Text>
            </Flex>
            <Text variant="muted">{organization.slug}</Text>
          </Flex>
          <SetupStages />
          <ConnectedSummary />
          <Stack gap="sm">
            <SectionLabel>{t('Adding another provider')}</SectionLabel>
            <Text variant="muted">
              {tct(
                'Other providers and accounts are added in [link:Settings, Integrations]. Their repos show up here next time.',
                {link: <Link to={`/settings/${organization.slug}/integrations/`} />}
              )}
            </Text>
          </Stack>
        </Stack>
        <Stack gap="lg">
          <Separator orientation="horizontal" />
          <Flex align="center" gap="lg" wrap="wrap">
            <Text variant="muted">{t('Know your way around?')}</Text>
            {project ? (
              <Link to={`/settings/${organization.slug}/projects/${project.slug}/keys/`}>
                {t('Just need a DSN')}
              </Link>
            ) : null}
            <Link to={`/organizations/${organization.slug}/issues/`}>
              {t('Skip setup')}
            </Link>
          </Flex>
        </Stack>
      </Stack>
    </Container>
  );
}

function SetupStages() {
  const {stage: currentStage} = useChecklistStep();
  const currentIndex = CHECKLIST_STAGES.indexOf(currentStage);

  return (
    <Stack gap="lg">
      <SectionLabel>{t('Your setup')}</SectionLabel>
      <Stack role="list" gap="lg">
        {CHECKLIST_STAGES.map((stage, index) => {
          const isCurrent = index === currentIndex;
          return (
            <Flex
              key={stage}
              role="listitem"
              aria-current={isCurrent ? 'step' : undefined}
              gap="md"
              align="start"
            >
              {index < currentIndex ? (
                <IconCircleCheckmark variant="success" />
              ) : isCurrent ? (
                <IconCircleFill variant="accent" />
              ) : (
                <IconCircle variant="muted" />
              )}
              <Stack gap="2xs">
                <Text bold={isCurrent} variant={isCurrent ? undefined : 'muted'}>
                  {getStageTitle(stage)}
                </Text>
                <StageSummary stage={stage} />
              </Stack>
            </Flex>
          );
        })}
      </Stack>
    </Stack>
  );
}

function getStageTitle(stage: ChecklistStageId): string {
  switch (stage) {
    case 'connect-code':
      return t('Connect code');
    case 'set-up':
      return t('Set up Sentry');
    case 'verify':
      return t('Verify');
    default:
      return stage;
  }
}

function StageSummary({stage}: {stage: ChecklistStageId}) {
  const {selections} = useChecklistSelections();
  const {step} = useChecklistStep();
  const {scm} = useChecklistData();

  let summary: string;
  switch (stage) {
    case 'connect-code': {
      const provider = scm.providers.scmProviders.find(
        p => p.key === selections.provider
      );
      const accounts = scm.integrationRepos.map(entry => entry.integration.name);
      const isPastStage = step !== 'scm-provider' && step !== 'repo';
      if (provider && selections.repo) {
        summary = [provider.name, selections.repo.identifier].join(' • ');
      } else if (isPastStage) {
        summary = t('Skipped');
      } else if (provider) {
        summary = [provider.name, ...accounts].join(' • ');
      } else {
        summary = t('GitHub, GitLab and more');
      }
      break;
    }
    case 'set-up':
      summary = t('Coding agent, CLI or manual');
      break;
    case 'verify':
      summary = t('Send your first event');
      break;
    default:
      summary = '';
  }

  return (
    <Text size="sm" variant="muted">
      {summary}
    </Text>
  );
}

function ConnectedSummary() {
  const {selections} = useChecklistSelections();
  const {scm} = useChecklistData();
  const {providers, integrationRepos} = scm;

  // Before a provider is picked, every connection counts. After, only the
  // picked provider's, since those are the repos on offer.
  const integrations = selections.provider
    ? providers.activeIntegrations.filter(i => i.provider.key === selections.provider)
    : providers.activeIntegrations;
  if (integrations.length === 0) {
    return null;
  }

  const providerNames = [...new Set(integrations.map(i => i.provider.name))];
  const reposLoaded =
    integrationRepos.length > 0 && integrationRepos.every(entry => !entry.isPending);
  const repoCount = integrationRepos.reduce((sum, entry) => sum + entry.repos.length, 0);

  return (
    <Stack gap="md">
      <SectionLabel>{t('Already connected')}</SectionLabel>
      <DescriptionList columns="max-content 1fr" gap="sm xl" terms="muted">
        <DescriptionList.Term>{t('Provider')}</DescriptionList.Term>
        <DescriptionList.Details>{providerNames.join(', ')}</DescriptionList.Details>
        <DescriptionList.Term>{t('Account')}</DescriptionList.Term>
        <DescriptionList.Details>
          {integrations.map(i => i.name).join(', ')}
        </DescriptionList.Details>
        {reposLoaded ? (
          <Fragment>
            <DescriptionList.Term>{t('Repos')}</DescriptionList.Term>
            <DescriptionList.Details>
              {t('%s visible to Sentry', repoCount)}
            </DescriptionList.Details>
          </Fragment>
        ) : null}
      </DescriptionList>
    </Stack>
  );
}

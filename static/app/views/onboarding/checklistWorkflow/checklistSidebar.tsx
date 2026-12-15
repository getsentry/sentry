import {Fragment, type ReactNode} from 'react';
import {IconCircle} from '@sentry/icons/circle';
import {IconCircleCheckmark} from '@sentry/icons/circleCheckmark';
import {IconCircleFill} from '@sentry/icons/circleFill';
import {IconSentry} from '@sentry/icons/sentry';

import {DescriptionList} from '@sentry/scraps/descriptionList';
import {Container, Flex, Grid, Stack} from '@sentry/scraps/layout';
import {Link} from '@sentry/scraps/link';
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
    // On wide screens the sidebar stays in view while the step scrolls. Its
    // footer holds the ways out of setup, so it is pinned and only the content
    // above it scrolls.
    <Stack
      as="aside"
      aria-label={t('Your setup')}
      background="secondary"
      borderLeftColor="primary"
      position={{xs: 'static', md: 'sticky'}}
      top="0"
      alignSelf="start"
      height={{xs: 'auto', md: '100vh'}}
    >
      <Container
        flexGrow={1}
        minHeight="0"
        overflowY={{xs: 'visible', md: 'auto'}}
        padding={{xs: 'xl', md: '3xl'}}
      >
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
            <SectionLabel>{t('Missing a repo?')}</SectionLabel>
            <Text variant="muted">
              {tct(
                'Sentry only sees the repos each account shares with it. Change that in [link:Settings, Integrations].',
                {link: <Link to={`/settings/${organization.slug}/integrations/`} />}
              )}
            </Text>
          </Stack>
        </Stack>
      </Container>
      <Container borderTopColor="primary" padding={{xs: 'xl', md: 'xl 3xl'}}>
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
      </Container>
    </Stack>
  );
}

function SetupStages() {
  const {stage: currentStage} = useChecklistStep();
  const currentIndex = CHECKLIST_STAGES.indexOf(currentStage);

  return (
    <Stack role="list" gap="lg">
      {CHECKLIST_STAGES.map((stage, index) => {
        const isCurrent = index === currentIndex;
        return (
          <Grid
            key={stage}
            role="listitem"
            aria-current={isCurrent ? 'step' : undefined}
            columns="auto 1fr"
            gap="2xs md"
            align="center"
          >
            <Flex justify="center">
              <Text bold variant={isCurrent ? undefined : 'muted'}>
                {index + 1}
              </Text>
            </Flex>
            <Text bold={isCurrent} variant={isCurrent ? undefined : 'muted'}>
              {getStageTitle(stage)}
            </Text>
            <Flex justify="center">
              {index < currentIndex ? (
                <IconCircleCheckmark
                  role="img"
                  aria-label={t('Done')}
                  variant="success"
                />
              ) : isCurrent ? (
                <IconCircleFill
                  role="img"
                  aria-label={t('In progress')}
                  variant="accent"
                />
              ) : (
                <IconCircle role="img" aria-label={t('To do')} variant="muted" />
              )}
            </Flex>
            <StageSummary stage={stage} />
          </Grid>
        );
      })}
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
      const integration = scm.selectedIntegration;
      if (integration && selections.repo) {
        summary = [integration.provider.name, selections.repo.identifier].join(' • ');
      } else if (step === 'connect-code') {
        summary = t('GitHub, GitLab and more');
      } else {
        summary = t('Skipped');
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
  const {scm} = useChecklistData();
  const {providers, integrationRepos} = scm;
  const integrations = providers.activeIntegrations;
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

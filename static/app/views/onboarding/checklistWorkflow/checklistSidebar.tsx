import {IconCircle} from '@sentry/icons/circle';
import {IconCircleCheckmark} from '@sentry/icons/circleCheckmark';
import {IconCircleFill} from '@sentry/icons/circleFill';
import {PlatformIcon} from 'platformicons';

import {OrganizationAvatar} from '@sentry/scraps/avatar';
import {Button} from '@sentry/scraps/button';
import {Container, Flex, Grid, Stack} from '@sentry/scraps/layout';
import {Link} from '@sentry/scraps/link';
import {Text} from '@sentry/scraps/text';

import {ScmRepositoryAccessInfo} from 'sentry/components/onboarding/scm/scmRepositoryAccessInfo';
import {platforms} from 'sentry/data/platforms';
import {t} from 'sentry/locale';
import {useOrganization} from 'sentry/utils/useOrganization';

import {
  CHECKLIST_STAGES,
  useChecklistSelections,
  useChecklistStep,
  type ChecklistStageId,
} from './checklistContext';
import {useChecklistData} from './checklistDataContext';
import {openOrganizationAvatarModal} from './organizationAvatarModal';

/**
 * The overview beside every step: where the user is in the setup, how Sentry
 * uses code access while they connect it, and the ways to leave the flow early.
 */
export function ChecklistSidebar() {
  const organization = useOrganization();
  const {stage} = useChecklistStep();
  const {projectPick} = useChecklistData();
  const project =
    projectPick && projectPick.kind !== 'create' ? projectPick.project : null;

  return (
    // The footer holds the ways out of setup, so on wide screens it is pinned
    // and only the content above it scrolls.
    <Stack
      as="aside"
      aria-label={t('Your setup')}
      background="secondary"
      borderLeftColor="primary"
      minHeight="0"
    >
      <Container
        flexGrow={1}
        minHeight="0"
        overflowY={{xs: 'visible', md: 'auto'}}
        padding={{xs: 'xl', md: '3xl'}}
      >
        <Stack gap="3xl" maxWidth="423px">
          <Flex align="center" gap="sm">
            {organization.access.includes('org:write') ? (
              <Button
                variant="transparent"
                size="zero"
                aria-label={t('Edit organization avatar')}
                tooltipProps={{title: t('Edit organization avatar')}}
                onClick={openOrganizationAvatarModal}
              >
                <OrganizationAvatar organization={organization} size={24} />
              </Button>
            ) : (
              <OrganizationAvatar organization={organization} size={24} />
            )}
            <Text bold size="lg">
              {organization.name}
            </Text>
          </Flex>
          {/* Extra space sets the stages apart from the details below them. */}
          <Container paddingBottom="xl">
            <SetupStages />
          </Container>
          {/* Only where the user decides on giving Sentry code access. */}
          {stage === 'connect-code' ? (
            <Stack gap="2xl">
              <ScmRepositoryAccessInfo />
            </Stack>
          ) : null}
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
            {t('Skip this and take me to Sentry')}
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
            gap="xs md"
            align="center"
          >
            <Flex justify="center">
              <Text bold size="lg" variant={isCurrent ? undefined : 'muted'}>
                {index + 1}
              </Text>
            </Flex>
            <Text bold={isCurrent} size="lg" variant={isCurrent ? undefined : 'muted'}>
              {getStageTitle(stage)}
            </Text>
            {/* Under the title, not the number, so the state icon lines up with
                the title. */}
            <Flex column="2" align="center" gap="sm">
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
              <StageSummary stage={stage} />
            </Flex>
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
      // Says what the user does next until there is a repo to show.
      const integration = scm.selectedIntegration;
      if (integration && selections.repo) {
        summary = [integration.provider.name, selections.repo.identifier].join(' • ');
      } else if (step !== 'connect-code') {
        summary = t('Skipped');
      } else if (scm.providers.activeIntegrations.length > 0) {
        summary = t('Pick a provider');
      } else {
        summary = t('No providers');
      }
      break;
    }
    case 'set-up': {
      const framework = platforms.find(p => p.id === selections.platform);
      if (framework) {
        return (
          <Stack gap="xs">
            <Flex align="center" gap="xs">
              <PlatformIcon platform={framework.id} size={16} alt="" />
              <Text size="md" variant="muted">
                {framework.name}
              </Text>
            </Flex>
            <Text size="md" variant="muted">
              {t('Choose features')}
            </Text>
          </Stack>
        );
      }
      summary = t('Pick a framework');
      break;
    }
    case 'verify':
      summary = t('Send your first event');
      break;
    default:
      summary = '';
  }

  return (
    <Text size="md" variant="muted">
      {summary}
    </Text>
  );
}

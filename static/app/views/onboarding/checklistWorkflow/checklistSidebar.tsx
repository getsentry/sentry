import type {ReactNode} from 'react';
import styled from '@emotion/styled';
import {IconCircle} from '@sentry/icons/circle';
import {IconCircleCheckmark} from '@sentry/icons/circleCheckmark';
import {IconCircleFill} from '@sentry/icons/circleFill';
import {IconEdit} from '@sentry/icons/edit';
import {PlatformIcon} from 'platformicons';

import {OrganizationAvatar} from '@sentry/scraps/avatar';
import {Button} from '@sentry/scraps/button';
import {Container, Flex, Grid, Stack} from '@sentry/scraps/layout';
import {Link} from '@sentry/scraps/link';
import {RevealOnHover} from '@sentry/scraps/revealOnHover';
import {Heading, Text} from '@sentry/scraps/text';

import {ScmRepositoryAccessInfo} from 'sentry/components/onboarding/scm/scmRepositoryAccessInfo';
import {platforms} from 'sentry/data/platforms';
import {t} from 'sentry/locale';
import {useOrganization} from 'sentry/utils/useOrganization';

import {
  CHECKLIST_STAGES,
  CHECKLIST_STEPS,
  useChecklistSelections,
  useChecklistStep,
  type ChecklistStageId,
  type ChecklistStepId,
} from './checklistContext';
import {useChecklistData} from './checklistDataContext';
import {FRAMEWORKS} from './frameworks';
import {getProductLabel} from './getPlatformProducts';
import {openOrganizationAvatarModal} from './organizationAvatarModal';

/**
 * The overview beside every step: where the user is in the setup, how Sentry
 * uses code access while they connect it, and the ways to leave the flow early.
 */
export function ChecklistSidebar() {
  const organization = useOrganization();
  const {stage, step} = useChecklistStep();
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
          <OrganizationHeader />
          {/* Extra space sets the stages apart from the details below them. */}
          <Container paddingBottom="xl">
            <SetupStages />
          </Container>
          {/* Only where the user decides on giving Sentry code access. */}
          {stage === 'connect-code' ? (
            <Stack gap="2xl">
              <Stack as="section" aria-label={t('Why connect your code')} gap="md">
                <Heading as="h2" size="md">
                  {t('Why connect your code?')}
                </Heading>
                <Text variant="muted">
                  {t(
                    'We look for the languages and frameworks in your repository, so the next step can suggest what to set up.'
                  )}
                </Text>
              </Stack>
              <ScmRepositoryAccessInfo titleAs="h2" />
            </Stack>
          ) : null}
          {stage === 'set-up' ? <StepExplainer step={step} /> : null}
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

function OrganizationHeader() {
  const organization = useOrganization();
  const name = (
    <Flex align="center" gap="sm" minWidth="0">
      {/* The name beside it says the same, and the letters would be read out. */}
      <OrganizationAvatar aria-hidden organization={organization} size={24} />
      <Text bold size="lg" ellipsis>
        {organization.name}
      </Text>
    </Flex>
  );

  if (!organization.access.includes('org:write')) {
    return name;
  }

  // The hint is part of the button's name, so screen readers hear what the
  // click does, and touch screens, which cannot hover, always show it.
  return (
    // Hugs the button, so the hint shows only where a click opens the modal.
    <RevealOnHover alignSelf="start" minWidth="0">
      <Button variant="transparent" size="zero" onClick={openOrganizationAvatarModal}>
        <Flex align="center" gap="md" minWidth="0">
          {name}
          <RevealOnHover.Action>
            <Flex align="center" gap="xs">
              <IconEdit aria-hidden size="xs" variant="muted" />
              <Text size="sm" variant="muted">
                {t('Change logo')}
              </Text>
            </Flex>
          </RevealOnHover.Action>
        </Flex>
      </Button>
    </RevealOnHover>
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
            {/* Under the title, not the number, so the state icons line up with
                the title. */}
            <Stack column="2" gap="sm">
              <StageTasks stage={stage} />
            </Stack>
          </Grid>
        );
      })}
    </Stack>
  );
}

// Explains the step on the left. Steps without an explainer show nothing.
function StepExplainer({step}: {step: ChecklistStepId}) {
  switch (step) {
    case 'framework':
      return <FrameworkExplainer />;
    default:
      return null;
  }
}

function FrameworkExplainer() {
  return (
    <Stack as="section" aria-label={t('About frameworks')} gap="md">
      <Heading as="h2" size="md">
        {t('Sentry hooks into %s languages and frameworks', FRAMEWORKS.length)}
      </Heading>
      <Stack gap="sm">
        <Text variant="muted">{t('What do you want to set up first?')}</Text>
        <Text variant="muted">{t('You can start with the:')}</Text>
      </Stack>
      {/* The last item fades out, to show the list goes on. */}
      <FadeOut as="ul" gap="xs" margin="0" padding="0">
        {APP_KINDS.map(kind => (
          <Container as="li" key={kind}>
            <Text>{kind}</Text>
          </Container>
        ))}
      </FadeOut>
    </Stack>
  );
}

const APP_KINDS = [
  t('Backend'),
  t('Frontend'),
  t('Mobile app'),
  t('Serverless functions'),
  t('Desktop app'),
  t('Game'),
  t('AI agent'),
  t('Background jobs'),
  t('Command line tool'),
  t('Browser extension'),
  t('Embedded device'),
];

const FadeOut = styled(Stack)`
  list-style: none;
  mask-image: linear-gradient(to bottom, black calc(100% - 2lh), transparent);
`;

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

interface StageTask {
  content: ReactNode;
  key: string;
  /**
   * The step where the user does the task. Null for a task that no step covers
   * yet, which stays to do.
   */
  step: ChecklistStepId | null;
}

// One state icon for each task, so every pick gets its own checkmark.
function StageTasks({stage}: {stage: ChecklistStageId}) {
  const {step} = useChecklistStep();
  const tasks = useStageTasks(stage);
  const currentStepIndex = CHECKLIST_STEPS.indexOf(step);

  return tasks.map(task => {
    const taskStepIndex = task.step === null ? -1 : CHECKLIST_STEPS.indexOf(task.step);
    return (
      <Flex key={task.key} align="start" gap="sm">
        {/* One text line high, so the icon stays beside the first line of a
            task that wraps. */}
        <Flex align="center" flexShrink={0} height="1lh">
          {taskStepIndex === -1 || taskStepIndex > currentStepIndex ? (
            <IconCircle role="img" aria-label={t('To do')} variant="muted" />
          ) : taskStepIndex === currentStepIndex ? (
            <IconCircleFill role="img" aria-label={t('In progress')} variant="accent" />
          ) : (
            <IconCircleCheckmark role="img" aria-label={t('Done')} variant="success" />
          )}
        </Flex>
        {typeof task.content === 'string' ? (
          <Text size="md" variant="muted">
            {task.content}
          </Text>
        ) : (
          task.content
        )}
      </Flex>
    );
  });
}

function useStageTasks(stage: ChecklistStageId): StageTask[] {
  const {selections} = useChecklistSelections();
  const {step} = useChecklistStep();
  const {scm} = useChecklistData();

  switch (stage) {
    case 'connect-code': {
      // Says what the user does next until there is a repo to show.
      const integration = scm.selectedIntegration;
      let content: string;
      if (integration && selections.repo) {
        content = [integration.provider.name, selections.repo.identifier].join(' • ');
      } else if (step !== 'connect-code') {
        content = t('Skipped');
      } else if (scm.providers.activeIntegrations.length > 0) {
        content = t('Pick a provider');
      } else {
        content = t('Add a provider');
      }
      return [{key: 'code', step: 'connect-code', content}];
    }
    case 'set-up': {
      const framework = platforms.find(p => p.id === selections.platform);
      return [
        {
          key: 'framework',
          step: 'framework',
          content: framework ? (
            <Flex align="center" gap="xs">
              <PlatformIcon platform={framework.id} size={16} alt="" />
              <Text size="md" variant="muted">
                {framework.name}
              </Text>
            </Flex>
          ) : (
            t('Pick a framework')
          ),
        },
        {
          key: 'features',
          step: 'products',
          content: selections.products
            ? selections.products.map(getProductLabel).join(', ')
            : t('Choose features'),
        },
        {key: 'install', step: 'install', content: t('Install the SDK')},
      ];
    }
    case 'verify':
      return [{key: 'event', step: 'verify', content: t('Send your first event')}];
    default:
      return [];
  }
}

import type {ReactNode} from 'react';
import styled from '@emotion/styled';
import {IconCheckmark} from '@sentry/icons/checkmark';
import {IconClose} from '@sentry/icons/close';
import {PlatformIcon} from 'platformicons';

import brokenCodeImage from 'sentry-images/spot/broken-code-dark-textured.png';

import {Container, Flex, Grid, Stack} from '@sentry/scraps/layout';
import {Link} from '@sentry/scraps/link';
import {Heading, Text} from '@sentry/scraps/text';

import {platforms} from 'sentry/data/platforms';
import {t} from 'sentry/locale';
import {useOrganization} from 'sentry/utils/useOrganization';

import {
  CHECKLIST_STAGES,
  useChecklistSelections,
  useChecklistStep,
  type ChecklistStageId,
  type ChecklistStepId,
} from './checklistContext';
import {useChecklistData} from './checklistDataContext';
import {FRAMEWORKS} from './frameworks';
import {getProductLabel} from './getPlatformProducts';

/**
 * The overview beside every step: where the user is in the setup, how Sentry
 * uses code access while they connect it, and the way out of setup.
 */
export function ChecklistSidebar() {
  const organization = useOrganization();
  const {stage, step} = useChecklistStep();

  return (
    <SidebarPane
      as="aside"
      aria-label={t('Your setup')}
      position="relative"
      background="secondary"
      radius="xl"
      padding={{xs: 'xl', md: '3xl'}}
      // On wide screens the pane stays put while the step beside it scrolls.
      overflowY={{xs: 'visible', md: 'hidden'}}
    >
      {/* Decoration only. Before the content, so the content paints over it
          where they meet on short screens. */}
      <Container display={{xs: 'none', md: 'block'}}>
        <Illustration src={brokenCodeImage} alt="" />
      </Container>
      <Flex justify="center" position="relative">
        <Stack width="100%" maxWidth="640px" gap="2xl" padding="3xl 0">
          <SetupStages />
          {/* Only where the user decides on giving Sentry code access. */}
          {stage === 'connect-code' ? <CodeAccessCard /> : null}
          {stage === 'set-up' ? <StepExplainer step={step} /> : null}
        </Stack>
      </Flex>
      {/* On wide screens it sits in the corner without pushing the stages
          down. After the stages, so it paints over their box and stays
          clickable. */}
      <Container
        position={{xs: 'static', md: 'absolute'}}
        top="0"
        right="0"
        padding={{xs: '0', md: '3xl'}}
        order={{xs: -1, md: 0}}
      >
        <Flex justify="end">
          <Link to={`/organizations/${organization.slug}/issues/`}>
            <Text size="lg" bold variant="primary">
              {t('Exit setup')}
            </Text>
          </Link>
        </Flex>
      </Container>
    </SidebarPane>
  );
}

function SetupStages() {
  const {stage: currentStage} = useChecklistStep();
  const currentIndex = CHECKLIST_STAGES.indexOf(currentStage);

  return (
    <Stack role="list" gap="2xs" padding="3xl 0">
      {CHECKLIST_STAGES.map((stage, index) =>
        index <= currentIndex ? (
          <StageWithTasks
            key={stage}
            stage={stage}
            number={index + 1}
            isComplete={index < currentIndex}
          />
        ) : (
          <Flex
            key={stage}
            role="listitem"
            gap="lg"
            align="start"
            // The first stage starts at the top, level with the step title.
            paddingTop={index === 0 ? '0' : 'xl'}
          >
            <Flex
              width="28px"
              height="28px"
              align="center"
              justify="center"
              flexShrink={0}
            >
              <Text size="lg" bold variant="muted" density="comfortable">
                {index + 1}
              </Text>
            </Flex>
            <Container flexGrow={1} minWidth="0" paddingBottom="xl">
              {/* As tall as the number, so the title centers on it. */}
              <Flex minHeight="28px" align="center">
                <Text size="lg" bold variant="muted" density="comfortable">
                  {getStageTitle(stage)}
                </Text>
              </Flex>
            </Container>
          </Flex>
        )
      )}
    </Stack>
  );
}

interface StageWithTasksProps {
  /**
   * A stage the user has moved past. Its picks stay listed, so the user sees
   * their progress.
   */
  isComplete: boolean;
  number: number;
  stage: ChecklistStageId;
}

/**
 * The stage the user is in, or one they finished: the tasks listed under the
 * title, joined to the number by a line. A finished stage has a check in
 * place of its number.
 */
function StageWithTasks({isComplete, number, stage}: StageWithTasksProps) {
  const tasks = useStageTasks(stage, isComplete);

  return (
    <Flex role="listitem" aria-current={isComplete ? undefined : 'step'} gap="lg">
      <Stack align="center" gap="lg" flexShrink={0}>
        <StageNumber align="center" justify="center" radius="full">
          {isComplete ? (
            <IconCheckmark size="sm" aria-label={t('Done')} />
          ) : (
            <Text size="lg" bold variant="inherit" density="compressed">
              {number}
            </Text>
          )}
        </StageNumber>
        <StageLine flexGrow={1} />
      </Stack>
      <Stack flexGrow={1} minWidth="0" gap="xl" paddingBottom="xl">
        {/* As tall as the number, so the title centers on it. */}
        <Flex minHeight="28px" align="center">
          <Text
            size="lg"
            bold
            variant={isComplete ? 'primary' : 'accent'}
            density="comfortable"
          >
            {getStageTitle(stage)}
          </Text>
        </Flex>
        <Stack as="ul" gap="xl" margin="0" padding="0">
          {tasks.map(task => (
            <TaskRow
              as="li"
              key={task.key}
              justify="between"
              align="center"
              gap="md"
              paddingTop="lg"
            >
              <DisabledText size="lg" density="compressed">
                {task.label}
              </DisabledText>
              {task.value ? (
                <Flex justify="end" minWidth="0">
                  {task.value}
                </Flex>
              ) : null}
            </TaskRow>
          ))}
        </Stack>
      </Stack>
    </Flex>
  );
}

const ACCESS_USES = [
  t('Source code context'),
  t('Commit attribution'),
  t('Issue auto assignment'),
  t('AI debugging with Seer'),
];

const ACCESS_NEVER = [
  t('Train AI on your code'),
  t('Merge code into your branches'),
  t('Use your code for anything beyond debugging and support'),
];

/**
 * Why connecting code helps, what Sentry does with the access and what it
 * never does.
 */
function CodeAccessCard() {
  return (
    <Card
      as="section"
      aria-label={t('Why connect your code')}
      background="primary"
      borderColor="secondary"
      radius="xl"
      padding="2xl"
      gap="2xl"
    >
      <Text size="xl" variant="muted" density="comfortable">
        {t(
          'Connecting your code lets us detect your stack, point to the commit that caused an issue, and open fixes as pull requests.'
        )}
      </Text>
      <Grid columns="1fr 1fr">
        <AccessList
          title={t('How we use access')}
          items={ACCESS_USES}
          icon={<IconCheckmark aria-hidden size="md" variant="accent" />}
        />
        <AccessList
          title={t('Never without your permission')}
          items={ACCESS_NEVER}
          icon={
            <MutedGraphic>
              <IconClose aria-hidden size="md" />
            </MutedGraphic>
          }
        />
      </Grid>
    </Card>
  );
}

function AccessList({
  icon,
  items,
  title,
}: {
  icon: ReactNode;
  items: string[];
  title: string;
}) {
  return (
    <Stack gap="lg" minWidth="0">
      <Heading as="h2" size="lg" variant="primary" density="comfortable">
        {title}
      </Heading>
      <Stack as="ul" gap="md" margin="0" padding="0">
        {items.map(item => (
          <Flex as="li" key={item} align="start" gap="md">
            {/* One text line high, so the icon stays beside the first line of
                an item that wraps. */}
            <Flex align="center" flexShrink={0} height="1lh">
              {icon}
            </Flex>
            <Text size="lg" variant="muted" density="comfortable">
              {item}
            </Text>
          </Flex>
        ))}
      </Stack>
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
      return t('Set up');
    case 'verify':
      return t('Verify');
    default:
      return stage;
  }
}

interface StageTask {
  key: string;
  label: string;
  /**
   * What the user picked for the task, shown to the right of the label once
   * there is a pick.
   */
  value?: ReactNode;
}

function useStageTasks(stage: ChecklistStageId, isComplete: boolean): StageTask[] {
  const {selections} = useChecklistSelections();
  const {step} = useChecklistStep();
  const {availableProducts, scm} = useChecklistData();

  switch (stage) {
    case 'connect-code': {
      const integration = selections.repo ? scm.selectedIntegration : null;
      return [
        {
          key: 'provider',
          label: t('Provider'),
          value: integration ? <TaskValue>{integration.provider.name}</TaskValue> : null,
        },
        {
          key: 'repository',
          label: t('Repository'),
          value: selections.repo ? (
            <TaskValue>{selections.repo.identifier}</TaskValue>
          ) : isComplete ? (
            // Past this stage with no repo: the user went on without code.
            <TaskValue>{t('Skipped')}</TaskValue>
          ) : null,
        },
      ];
    }
    case 'set-up': {
      const framework = platforms.find(p => p.id === selections.platform);
      // On the features step every feature is on until one is turned off, so
      // the list shows before anything changes.
      const products =
        selections.products ?? (step === 'products' ? availableProducts : null);
      return [
        {
          key: 'sdk',
          label: t('SDK'),
          value: framework ? (
            <Flex align="center" gap="sm">
              <PlatformIcon platform={framework.id} size={16} alt="" />
              <TaskValue>{framework.name}</TaskValue>
            </Flex>
          ) : null,
        },
        {
          key: 'features',
          label: t('Features'),
          value: products?.length ? (
            <TaskValue>{products.map(getProductLabel).join(', ')}</TaskValue>
          ) : null,
        },
        {
          key: 'install',
          label: t('Install'),
          value: isComplete ? <TaskValue>{t('Done')}</TaskValue> : null,
        },
      ];
    }
    case 'verify':
      return [{key: 'event', label: t('Send first event')}];
    default:
      return [];
  }
}

function TaskValue({children}: {children: ReactNode}) {
  return (
    <Text size="lg" variant="muted" density="compressed" align="right">
      {children}
    </Text>
  );
}

// The pane is inset from the window edges, and clips the illustration that
// hangs off its corner.
const SidebarPane = styled(Stack)`
  overflow-x: hidden;
`;

const Illustration = styled('img')`
  position: absolute;
  right: -228px;
  bottom: -132px;
  width: 487px;
  transform: rotate(-37.98deg);
  pointer-events: none;
`;

const StageNumber = styled(Flex)`
  width: 28px;
  height: 28px;
  background: ${p => p.theme.tokens.background.accent.vibrant};
  color: ${p => p.theme.tokens.content.onVibrant.light};
`;

const StageLine = styled(Container)`
  width: 2px;
  background: ${p => p.theme.tokens.graphics.neutral.muted};
`;

const TaskRow = styled(Flex)`
  list-style: none;
  border-top: 1px dashed ${p => p.theme.tokens.border.primary};
`;

const DisabledText = styled(Text)`
  color: ${p => p.theme.tokens.content.disabled};
`;

const Card = styled(Stack)`
  box-shadow: ${p => p.theme.shadow.medium};
`;

const MutedGraphic = styled(Flex)`
  color: ${p => p.theme.tokens.graphics.neutral.muted};
`;

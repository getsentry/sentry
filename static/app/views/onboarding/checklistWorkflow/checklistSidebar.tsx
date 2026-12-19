import type {ReactNode} from 'react';
import styled from '@emotion/styled';
import {IconCheckmark} from '@sentry/icons/checkmark';
import {IconCircle} from '@sentry/icons/circle';
import {IconCircleCheckmark} from '@sentry/icons/circleCheckmark';
import {IconClose} from '@sentry/icons/close';
import {IconSubtract} from '@sentry/icons/subtract';
import {AnimatePresence} from 'motion/react';
import {PlatformIcon} from 'platformicons';

import {Tag} from '@sentry/scraps/badge';
import {Container, Flex, Grid, Stack} from '@sentry/scraps/layout';
import {Heading, Text} from '@sentry/scraps/text';

import {platforms} from 'sentry/data/platforms';
import {t} from 'sentry/locale';
import {getIntegrationIcon} from 'sentry/utils/integrationUtil';

import {
  CHECKLIST_STAGES,
  useChecklistSelections,
  useChecklistStep,
  type ChecklistStageId,
} from './checklistContext';
import {useChecklistData} from './checklistDataContext';
import {MotionContainer, slideIn} from './checklistMotion';
import {FRAMEWORKS} from './frameworks';
import {getProductLabel} from './getPlatformProducts';
import {OrganizationMark} from './organizationMark';

/**
 * The overview beside every step: whose setup it is, where the user is in it,
 * and how Sentry uses code access while they connect it. Wide screens only:
 * narrow ones get ChecklistProgress above the step instead.
 */
export function ChecklistSidebar() {
  const {stage, step} = useChecklistStep();

  return (
    <SidebarPane
      as="aside"
      aria-label={t('Your setup')}
      display={{xs: 'none', '3xl': 'flex'}}
      // Holds a card on its way out in place.
      position="relative"
      background="primary"
      borderRightColor="secondary"
      // Narrow at the sides, so the current task's band reaches near the
      // edges. Everything else is inset to line up with the tasks' text.
      padding={`3xl ${PANE_PADDING_X}`}
      gap="3xl"
      // The pane stays put while the step beside it scrolls.
      overflowY="auto"
    >
      {/* As tall as the Exit setup button across from it, so the two line
          up. */}
      <Flex align="center" minHeight="36px" padding={`0 ${CONTENT_INSET}`}>
        <OrganizationMark />
      </Flex>
      <SetupStages />
      {/* Context for the step, at the foot of the pane. */}
      {/* A card on its way out leaves the layout at once, so while it slides
          away it adds nothing to the pane's height. */}
      <AnimatePresence initial={false} mode="popLayout">
        {stage === 'connect-code' || step === 'framework' ? (
          <MotionContainer
            key={stage}
            {...slideIn}
            padding={`0 ${CONTENT_INSET}`}
            marginTop="auto"
          >
            {stage === 'connect-code' ? <CodeAccessCard /> : <FrameworkExplainer />}
          </MotionContainer>
        ) : null}
      </AnimatePresence>
    </SidebarPane>
  );
}

const PANE_PADDING_X = 'md';
// Past the pane's padding, where the stage titles and task rows start.
const CONTENT_INSET = '2xl';

/**
 * The stages as a short bar, for narrow screens, which have no sidebar. Each
 * stage shows its main pick: the repository, then the SDK.
 */
export function ChecklistProgress() {
  const {stage: currentStage} = useChecklistStep();
  const currentIndex = CHECKLIST_STAGES.indexOf(currentStage);

  return (
    <Grid
      as="ol"
      aria-label={t('Setup progress')}
      columns="repeat(3, minmax(0, 1fr))"
      gap="sm"
      margin="0"
      padding="0"
    >
      {CHECKLIST_STAGES.map((stage, index) => (
        <ProgressItem
          as="li"
          key={stage}
          gap="xs"
          minWidth="0"
          aria-current={index === currentIndex ? 'step' : undefined}
        >
          <ProgressSegment
            height="4px"
            radius="full"
            marginBottom="xs"
            data-filled={index <= currentIndex}
          />
          <Text
            size="sm"
            bold={index === currentIndex}
            variant={index === currentIndex ? 'accent' : 'muted'}
            ellipsis
          >
            {getStageTitle(stage)}
          </Text>
          <ProgressPick stage={stage} isComplete={index < currentIndex} />
        </ProgressItem>
      ))}
    </Grid>
  );
}

function ProgressPick({
  isComplete,
  stage,
}: {
  isComplete: boolean;
  stage: ChecklistStageId;
}) {
  const {selections} = useChecklistSelections();

  if (stage === 'connect-code') {
    if (selections.repo) {
      return (
        <Text size="sm" ellipsis>
          {selections.repo.identifier}
        </Text>
      );
    }
    return isComplete ? (
      <Text size="sm" variant="muted" ellipsis>
        {t('Skipped')}
      </Text>
    ) : null;
  }
  if (stage === 'set-up') {
    const framework = platforms.find(p => p.id === selections.platform);
    return framework ? (
      <Flex align="center" gap="xs" minWidth="0">
        <Flex flexShrink={0}>
          <PlatformIcon platform={framework.id} size={14} alt="" />
        </Flex>
        <Text size="sm" ellipsis>
          {framework.name}
        </Text>
      </Flex>
    ) : null;
  }
  return null;
}

function SetupStages() {
  const {stage: currentStage} = useChecklistStep();
  const currentIndex = CHECKLIST_STAGES.indexOf(currentStage);
  const currentTask = useCurrentTask();

  return (
    <Stack as="ol" gap="xl" margin="0" padding="0">
      {CHECKLIST_STAGES.map((stage, index) => (
        <Stage
          key={stage}
          stage={stage}
          currentTask={currentTask}
          state={
            index < currentIndex
              ? 'complete'
              : index === currentIndex
                ? 'current'
                : 'next'
          }
        />
      ))}
    </Stack>
  );
}

type StageState = 'complete' | 'current' | 'next';
type TaskState = 'complete' | 'current' | 'next' | 'skipped';

/**
 * One stage: its title, then a row for each task. A finished task shows what
 * the user picked, so they see their progress. A stage still ahead shows only
 * its title.
 */
function Stage({
  currentTask,
  stage,
  state,
}: {
  currentTask: string;
  stage: ChecklistStageId;
  state: StageState;
}) {
  const tasks = useStageTasks(stage);
  const currentTaskIndex = tasks.findIndex(task => task.key === currentTask);

  return (
    <StageItem as="li" gap="md" aria-current={state === 'current' ? 'step' : undefined}>
      <Container padding={`0 ${CONTENT_INSET}`}>
        <Text size="md" bold variant={state === 'next' ? 'muted' : 'primary'}>
          {getStageTitle(stage)}
        </Text>
      </Container>
      {state === 'next' ? null : (
        <TaskList as="ul" margin="0" padding="0">
          {tasks.map((task, index) => (
            <Task
              key={task.key}
              task={task}
              state={getTaskState(task, state, index, currentTaskIndex)}
            />
          ))}
        </TaskList>
      )}
    </StageItem>
  );
}

function getTaskState(
  task: StageTask,
  stageState: StageState,
  index: number,
  currentTaskIndex: number
): TaskState {
  if (stageState === 'current') {
    if (index === currentTaskIndex) {
      return 'current';
    }
    if (index > currentTaskIndex) {
      return 'next';
    }
  }
  // Behind the user. A task with no pick was skipped, as when they go on
  // without connecting code.
  return task.pick ? 'complete' : 'skipped';
}

function Task({state, task}: {state: TaskState; task: StageTask}) {
  return (
    <TaskRow
      as="li"
      align="center"
      gap="lg"
      padding={`lg ${CONTENT_INSET}`}
      radius="md"
      data-state={state}
    >
      <TaskIcon flexShrink={0} data-state={state}>
        <TaskStateIcon state={state} />
      </TaskIcon>
      {state === 'complete' ? (
        task.pick
      ) : (
        <Flex justify="between" gap="md" flexGrow={1} minWidth="0">
          <Text
            size="md"
            variant={
              state === 'current' ? 'accent' : state === 'skipped' ? 'muted' : 'primary'
            }
          >
            {task.label}
          </Text>
          {state === 'skipped' ? (
            <Text size="md" variant="muted">
              {t('Skipped')}
            </Text>
          ) : null}
        </Flex>
      )}
    </TaskRow>
  );
}

function TaskStateIcon({state}: {state: TaskState}) {
  switch (state) {
    case 'complete':
      return <IconCircleCheckmark size="md" aria-label={t('Done')} />;
    case 'skipped':
      // The row says it was skipped.
      return <IconSubtract size="md" aria-hidden />;
    default:
      return <IconCircle size="md" aria-hidden />;
  }
}

/**
 * The task the user is on. Connecting code is one step, which is about the
 * provider until one is connected, and about the repository after.
 */
function useCurrentTask(): string {
  const {step} = useChecklistStep();
  const {scm} = useChecklistData();

  switch (step) {
    case 'connect-code':
      return scm.integrationRepos.length > 0 ? 'repository' : 'provider';
    case 'framework':
      return 'sdk';
    case 'products':
      return 'features';
    case 'install':
      return 'install';
    case 'verify':
      return 'event';
    default:
      return step;
  }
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
    <Stack
      as="section"
      aria-label={t('Why connect your code')}
      background="secondary"
      radius="lg"
      padding="2xl"
      gap="xl"
    >
      <Text size="md" variant="muted" density="comfortable" textWrap="balance">
        {t(
          'Connecting your code lets us detect your stack, point to the commit that caused an issue, and open fixes as pull requests.'
        )}
      </Text>
      <Stack gap="xl">
        <AccessList
          title={t('How we use access')}
          items={ACCESS_USES}
          icon={<IconCheckmark aria-hidden size="sm" variant="accent" />}
        />
        <AccessList
          title={t('Never without your permission')}
          items={ACCESS_NEVER}
          icon={
            <MutedGraphic>
              <IconClose aria-hidden size="sm" />
            </MutedGraphic>
          }
        />
      </Stack>
    </Stack>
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
    <Stack gap="md" minWidth="0">
      <Heading as="h2" size="md" variant="primary">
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
            <Text variant="muted" density="comfortable">
              {item}
            </Text>
          </Flex>
        ))}
      </Stack>
    </Stack>
  );
}

function FrameworkExplainer() {
  return (
    <Stack
      as="section"
      aria-label={t('About frameworks')}
      background="secondary"
      radius="lg"
      padding="2xl"
      gap="lg"
    >
      <Heading as="h2" size="md" variant="primary">
        {t('Sentry works with %s languages and frameworks', FRAMEWORKS.length)}
      </Heading>
      <Text size="md" variant="muted" density="comfortable">
        {t(
          'Start with whichever part of your app matters most. You can add the rest later.'
        )}
      </Text>
      <Flex as="ul" wrap="wrap" gap="sm" margin="0" padding="0">
        {APP_KINDS.map(kind => (
          <TagItem as="li" key={kind}>
            <Tag variant="muted">{kind}</Tag>
          </TagItem>
        ))}
      </Flex>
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

const TagItem = styled(Container)`
  list-style: none;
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
  /** What the task asks of the user, shown until it is done. */
  label: string;
  /** What the user picked, shown in place of the label once the task is done. */
  pick?: ReactNode;
}

function useStageTasks(stage: ChecklistStageId): StageTask[] {
  const {selections} = useChecklistSelections();
  const {availableProducts, scm} = useChecklistData();

  switch (stage) {
    case 'connect-code': {
      // Before a repo is picked, the first connected account stands in.
      const integration =
        scm.selectedIntegration ?? scm.integrationRepos[0]?.integration ?? null;
      return [
        {
          key: 'provider',
          label: t('Connect a provider'),
          pick: integration ? (
            <Flex align="center" gap="md" minWidth="0">
              <Flex flexShrink={0}>{getIntegrationIcon(integration.provider.key)}</Flex>
              <TaskPick>{integration.provider.name}</TaskPick>
            </Flex>
          ) : null,
        },
        {
          key: 'repository',
          label: t('Select a repository'),
          pick: selections.repo ? (
            <TaskPick>{selections.repo.identifier}</TaskPick>
          ) : null,
        },
      ];
    }
    case 'set-up': {
      const framework = platforms.find(p => p.id === selections.platform);
      // Every feature is on until one is turned off.
      const products = selections.products ?? availableProducts;
      return [
        {
          key: 'sdk',
          label: t('Select an SDK'),
          pick: framework ? (
            <Flex align="center" gap="md" minWidth="0">
              <Flex flexShrink={0}>
                <PlatformIcon platform={framework.id} size={16} alt="" />
              </Flex>
              <TaskPick>{framework.name}</TaskPick>
            </Flex>
          ) : null,
        },
        {
          key: 'features',
          label: t('Select features'),
          pick: products?.length ? (
            <SelectedFeatures labels={products.map(getProductLabel)} />
          ) : null,
        },
        {key: 'install', label: t('Install'), pick: <TaskPick>{t('Install')}</TaskPick>},
      ];
    }
    case 'verify':
      return [{key: 'event', label: t('Send first event')}];
    default:
      return [];
  }
}

function TaskPick({children}: {children: ReactNode}) {
  return (
    <Text size="md" density="compressed" textWrap="pretty">
      {children}
    </Text>
  );
}

/**
 * The features, separated with dots. Each dot stays with the feature before
 * it, so no line starts with one.
 */
function SelectedFeatures({labels}: {labels: string[]}) {
  return (
    // Tight lines, so the list wraps with the same 6px gap across and down.
    <Flex wrap="wrap" gap="sm" minWidth="0">
      {labels.map((label, index) => (
        <Flex key={label} align="center" gap="sm">
          <Text size="md" density="compressed">
            {label}
          </Text>
          {index < labels.length - 1 ? (
            <Text size="md" density="compressed" aria-hidden>
              ∙
            </Text>
          ) : null}
        </Flex>
      ))}
    </Flex>
  );
}

const SidebarPane = styled(Stack)`
  overflow-x: hidden;
`;

const StageItem = styled(Stack)`
  list-style: none;
`;

const TaskList = styled(Stack)`
  list-style: none;
`;

const TaskRow = styled(Flex)`
  list-style: none;

  &[data-state='current'] {
    background: ${p =>
      p.theme.tokens.interactive.transparent.accent.selected.background.rest};
  }
`;

const ProgressItem = styled(Stack)`
  list-style: none;
`;

const ProgressSegment = styled(Container)`
  background: ${p => p.theme.tokens.graphics.neutral.muted};
  &[data-filled='true'] {
    background: ${p => p.theme.tokens.background.accent.vibrant};
  }
`;

// The icons take their color from here.
const TaskIcon = styled(Flex)`
  color: ${p => p.theme.tokens.graphics.neutral.moderate};

  &[data-state='complete'],
  &[data-state='current'] {
    color: ${p => p.theme.tokens.content.accent};
  }

  &[data-state='skipped'] {
    color: ${p => p.theme.tokens.content.disabled};
  }
`;

const MutedGraphic = styled(Flex)`
  color: ${p => p.theme.tokens.graphics.neutral.muted};
`;

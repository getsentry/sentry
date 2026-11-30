import {createRef, Fragment} from 'react';
import {IconSlashForward} from '@sentry/icons/slashForward';
import {IconSliders} from '@sentry/icons/sliders';
import {QueryClient, QueryClientProvider} from '@tanstack/react-query';

import {Button} from '@sentry/scraps/button';
import {Flex} from '@sentry/scraps/layout';

import type {ContextChip} from 'sentry/views/seerExplorer/contextChips';
import type {SeerSelectionItemType} from 'sentry/views/seerExplorer/contexts/seerSelection';

import {InputSection} from './inputSection';
import {SeerContextChip} from './seerContextChips';
import {SeerSelectionPill} from './seerSelectionToggle';

const CHIPS = {
  widget: {type: 'widget', id: '1', title: 'p95 latency', data: {}},
  investigation: {type: 'investigation', id: '1', title: 'Checkout latency', data: {}},
  hypothesis: {type: 'hypothesis', id: '1', title: 'The cache is cold', data: {}},
  hypotheses: {type: 'hypothesis', id: '1:all', count: 4, data: {}},
  block: {type: 'investigation-block', id: '1', title: 'Latency query', data: {}},
  autofixStep: {
    type: 'autofix-step',
    id: 'root_cause',
    step: 'root_cause',
    title: 'Root Cause',
    data: {},
  },
} satisfies Record<string, ContextChip>;

function ComposerWithSelection({
  isIncluded,
  itemType = 'issue',
  label = '2 issues',
  countLabel,
  chips = [],
  showSelection = true,
}: {
  isIncluded: boolean;
  chips?: ContextChip[];
  countLabel?: string;
  itemType?: SeerSelectionItemType;
  label?: string;
  showSelection?: boolean;
}) {
  return (
    <QueryClientProvider client={new QueryClient()}>
      <InputSection
        composerRef={createRef()}
        enabled
        canSendMessage={false}
        inputValue={{text: '', mentions: []}}
        onInputChange={() => {}}
        onInputClick={() => {}}
        onInterrupt={() => {}}
        onKeyDown={() => {}}
        onSend={() => {}}
        repoPRStates={{}}
        leadingToolbarItems={
          <Fragment>
            <Flex align="center">
              <Button
                icon={<IconSlashForward />}
                aria-label="Commands"
                size="zero"
                variant="transparent"
              />
              <Button
                icon={<IconSliders />}
                aria-label="Seer settings"
                size="zero"
                variant="transparent"
              />
            </Flex>
            <Flex wrap="wrap" gap="xs" minWidth="0">
              {showSelection && (
                <SeerSelectionPill
                  itemType={itemType}
                  label={label}
                  countLabel={countLabel}
                  isIncluded={isIncluded}
                  onToggle={() => {}}
                />
              )}
              {chips.map(chip => (
                <SeerContextChip
                  key={`${chip.type}:${chip.id}`}
                  chip={chip}
                  onRemove={() => {}}
                />
              ))}
            </Flex>
          </Fragment>
        }
      />
    </QueryClientProvider>
  );
}

describe('Seer composer toolbar', () => {
  it.snapshot.each([320, 480])(
    'page context at %s px',
    () => <ComposerWithSelection isIncluded />,
    width => ({viewport: width})
  );

  it.snapshot('page context turned off', () => (
    <ComposerWithSelection isIncluded={false} />
  ));

  it.snapshot('replay selection', () => (
    <ComposerWithSelection isIncluded itemType="replay" label="3 replays" />
  ));

  it.snapshot('replay selection turned off', () => (
    <ComposerWithSelection isIncluded={false} itemType="replay" label="3 replays" />
  ));

  it.snapshot('all matching issues selected', () => (
    <ComposerWithSelection
      isIncluded
      label="All issues"
      countLabel="all 1,000 matching issues"
    />
  ));

  it.snapshot('all matching issues turned off', () => (
    <ComposerWithSelection
      isIncluded={false}
      label="All issues"
      countLabel="all 1,000 matching issues"
    />
  ));

  it.snapshot('monitor selection turned off', () => (
    <ComposerWithSelection isIncluded={false} itemType="monitor" label="2 monitors" />
  ));

  it.snapshot('alert selection turned off', () => (
    <ComposerWithSelection isIncluded={false} itemType="alert" label="4 alerts" />
  ));

  it.snapshot.each(Object.keys(CHIPS) as Array<keyof typeof CHIPS>)(
    '%s context chip',
    name => (
      <ComposerWithSelection isIncluded showSelection={false} chips={[CHIPS[name]]} />
    )
  );

  it.snapshot('selection with context chips', () => (
    <ComposerWithSelection isIncluded chips={[CHIPS.widget, CHIPS.hypotheses]} />
  ));

  it.snapshot(
    'selection with context chips wrapping at 320 px',
    () => (
      <ComposerWithSelection
        isIncluded
        chips={[CHIPS.widget, CHIPS.investigation, CHIPS.block]}
      />
    ),
    {viewport: 320}
  );
});

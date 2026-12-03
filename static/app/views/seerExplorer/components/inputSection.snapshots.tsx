import {createRef, Fragment} from 'react';
import {IconSlashForward} from '@sentry/icons/slashForward';
import {IconSliders} from '@sentry/icons/sliders';
import {QueryClient, QueryClientProvider} from '@tanstack/react-query';

import {Button} from '@sentry/scraps/button';
import {Flex} from '@sentry/scraps/layout';

import type {SeerSelectionItemType} from 'sentry/views/seerExplorer/contexts/seerSelection';

import {InputSection} from './inputSection';
import {SeerSelectionPill} from './seerSelectionToggle';

function ComposerWithSelection({
  isIncluded,
  itemType = 'issue',
  label = '2 issues',
  countLabel,
}: {
  isIncluded: boolean;
  countLabel?: string;
  itemType?: SeerSelectionItemType;
  label?: string;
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
            <SeerSelectionPill
              itemType={itemType}
              label={label}
              countLabel={countLabel}
              isIncluded={isIncluded}
              onToggle={() => {}}
            />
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
});

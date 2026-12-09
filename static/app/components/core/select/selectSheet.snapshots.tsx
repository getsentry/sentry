import {Fragment} from 'react';

import type {BottomSheetProps} from '@sentry/scraps/bottomSheet';
import {BottomSheetPanel} from '@sentry/scraps/bottomSheet/bottomSheet';
import {Container} from '@sentry/scraps/layout';
import {SelectControl} from '@sentry/scraps/select/select';

const options = [
  {label: 'Production', value: 'production'},
  {label: 'Staging', value: 'staging'},
  {label: 'Archived', value: 'archived', disabled: true},
];

function InlineSheet({children, isOpen, scrollContent}: BottomSheetProps) {
  return isOpen ? (
    <Fragment>
      <Container aria-hidden position="absolute" inset="0" background="backdrop" />
      <BottomSheetPanel
        position="absolute"
        bottom="0"
        width="100%"
        maxHeight="320px"
        scrollContent={scrollContent}
      >
        {children}
      </BottomSheetPanel>
    </Fragment>
  ) : null;
}

describe('Select bottom sheet', () => {
  it.snapshot.each([
    'searchable',
    'without search',
    'filtered',
    'no matches',
    'loading',
    'create',
  ] as const)(
    '%s',
    state => (
      <Container height="360px" background="primary">
        <SelectControl
          Sheet={InlineSheet}
          styles={{container: base => ({...base, height: '100%', paddingTop: 8})}}
          aria-label="Environment"
          isOpen
          options={state === 'loading' ? [] : [{label: 'Deployment', options}]}
          value="production"
          searchable={state !== 'without search'}
          inputValue={
            state === 'filtered'
              ? 'stag'
              : state === 'no matches' || state === 'create'
                ? 'Preview'
                : ''
          }
          creatable={state === 'create'}
          isLoading={state === 'loading'}
          onChange={() => {}}
        />
      </Container>
    ),
    state => ({viewport: 390, tags: {area: 'core', state}})
  );

  it.snapshot(
    'multiple selections with a scrollable list',
    () => (
      <Container height="440px" background="primary">
        <SelectControl
          Sheet={InlineSheet}
          styles={{container: base => ({...base, height: '100%', paddingTop: 8})}}
          aria-label="Environments"
          isOpen
          multiple
          options={[
            ...options,
            ...Array.from({length: 12}, (_, index) => ({
              label: `Preview ${index + 1}`,
              value: `preview-${index + 1}`,
            })),
          ]}
          value={['production', 'staging']}
          onChange={() => {}}
        />
      </Container>
    ),
    {viewport: 390, tags: {area: 'core', state: 'multiple'}}
  );
});

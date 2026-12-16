import {GroupFixture} from 'sentry-fixture/group';

import {Container} from '@sentry/scraps/layout';
import {makeClosableHeader, ModalBody, ModalFooter} from '@sentry/scraps/modal';

import {MergeIssueDialog} from './mergeIssueModal';

const issue = GroupFixture({shortId: 'WEB-1', title: 'TypeError: Failed to fetch'});
const match = GroupFixture({
  id: '42',
  shortId: 'WEB-2',
  title: 'RequestError: Failed to load the latest updates for the selected project',
  culprit: 'loadUpdates in app/components/dashboard',
});

describe('MergeIssueDialog', () => {
  it.snapshot.each(['empty', 'match', 'error'])(
    '%s',
    state => (
      <Container padding="3xl" background="primary">
        <MergeIssueDialog
          Header={makeClosableHeader(() => {})}
          Body={ModalBody}
          Footer={ModalFooter}
          closeModal={() => {}}
          issue={issue}
          input={state === 'empty' ? '' : match.shortId}
          onChange={() => {}}
          onMerge={() => {}}
          result={
            state === 'match'
              ? {match}
              : state === 'error'
                ? {error: 'Only issues in the same project can be merged.'}
                : {}
          }
        />
      </Container>
    ),
    state => ({viewport: 600, tags: {area: 'core', state}})
  );
});

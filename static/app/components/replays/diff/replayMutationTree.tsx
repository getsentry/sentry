import {Fragment} from 'react';
import {css} from '@emotion/react';
import styled from '@emotion/styled';

import {StructuredEventData} from 'sentry/components/structuredEventData';
import {
  type DiffMutation,
  useExtractDiffMutations,
} from 'sentry/utils/replays/hooks/useExtractDiffMutations';

import {useDiffCompareContext} from './diffCompareContext';
import {DiffFeedbackBanner} from './diffFeedbackBanner';

export function ReplayMutationTree() {
  const {replay, leftOffsetMs, rightOffsetMs} = useDiffCompareContext();

  const {data, isLoading} = useExtractDiffMutations({
    leftOffsetMs,
    replay,
    rightOffsetMs,
  });

  const timeIndexedMutations = Array.from(data?.values() ?? []).reduce<DiffMutation>(
    (acc, mutation) => {
      for (const [timestamp, value] of Object.entries(mutation)) {
        acc[timestamp] = value;
      }
      return acc;
    },
    {}
  );

  return (
    <Fragment>
      {!isLoading && Object.keys(timeIndexedMutations).length === 0 ? (
        <DiffFeedbackBanner />
      ) : null}
      <ScrollWrapper>
        <StructuredEventData
          key={data?.size}
          data={timeIndexedMutations}
          maxDefaultDepth={4}
          css={css`
            flex: auto 1 1;
            & > pre {
              margin: 0;
            }
          `}
        />
      </ScrollWrapper>
    </Fragment>
  );
}

const ScrollWrapper = styled('div')`
  overflow: auto;
  height: 0;
  display: flex;
  flex-grow: 1;

  & pre {
    margin: 0;
  }
`;

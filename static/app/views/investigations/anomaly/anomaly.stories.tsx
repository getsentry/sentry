import {Stack} from '@sentry/scraps/layout';
import {Heading} from '@sentry/scraps/text';

import * as Storybook from 'sentry/stories';

import {AnomalyDetails} from './anomalyDetails';
import {anomalyFixture, evaluationFixture} from './fixtures';
import {AnomalyIssueCard} from './issues';

export default Storybook.story('Investigations — Anomaly', story => {
  story('Outbound slowdown', () => {
    const evaluation = evaluationFixture();
    return (
      <Storybook.Demo resizable direction="column" align="stretch" maxHeight="none">
        <AnomalyDetails
          anomaly={{...anomalyFixture, investigationId: 'example'}}
          evaluation={evaluation}
          series={evaluation.series}
          loading={false}
          nearby={evaluation.opens
            .slice(1)
            .map((open, i) => ({
              open,
              evaluation: evaluationFixture(open.series, i === 0 ? 138 : 162, i + 2),
              loading: false,
            }))}
          issues={
            <Stack gap="lg">
              <Heading as="h2" size="xl">
                Issues during detection
              </Heading>
              <AnomalyIssueCard
                shortId="CHECKOUT-8"
                title="Payment request timed out"
                rate={122}
                previousRate={66.8}
                users={77}
                to="#issue"
              />
            </Stack>
          }
        />
      </Storybook.Demo>
    );
  });
});

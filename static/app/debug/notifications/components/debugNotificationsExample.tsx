import {Fragment} from 'react';
import styled from '@emotion/styled';

import {Button} from '@sentry/scraps/button';
import {CodeBlock} from '@sentry/scraps/codeBlock';
import {Container, Flex, Grid} from '@sentry/scraps/layout';
import {SegmentedControl} from '@sentry/scraps/segmentedControl';
import {Heading, Text} from '@sentry/scraps/text';
import {Tooltip} from '@sentry/scraps/tooltip';

import type {NotificationTemplateRegistration} from 'sentry/debug/notifications/types';
import {t} from 'sentry/locale';
import {useLocalStorageState} from 'sentry/utils/useLocalStorageState';

const enum ExampleDataFormat {
  FORMATTED = 'formatted',
  RAW = 'raw',
}

export function DebugNotificationsExample({
  registration,
}: {
  registration: NotificationTemplateRegistration;
}) {
  const [displayFormat, setDisplayFormat] = useLocalStorageState(
    'debug-notifications-example-display-format',
    ExampleDataFormat.FORMATTED
  );
  return (
    <Container padding="md" borderColor="primary" radius="md">
      <ExampleGrid columns="auto minmax(0, 1fr)" gap="lg xl">
        <Flex justify="between" column="span 2" align="center">
          <Heading as="h3">Example Data</Heading>
          <SegmentedControl
            value={displayFormat}
            onChange={setDisplayFormat}
            size="xs"
            aria-label="Change example data format"
          >
            <SegmentedControl.Item key={ExampleDataFormat.FORMATTED}>
              Formatted
            </SegmentedControl.Item>
            <SegmentedControl.Item key={ExampleDataFormat.RAW}>Raw</SegmentedControl.Item>
          </SegmentedControl>
        </Flex>
        <Text variant="success" bold>
          Subject
        </Text>
        {displayFormat === ExampleDataFormat.FORMATTED ? (
          <Text wordBreak="break-word">
            {registration.example.subject.map(block => block.text).join(' ')}
          </Text>
        ) : (
          <CodeBlock language="json">
            {JSON.stringify(registration.example.subject, null, 2)}
          </CodeBlock>
        )}
        <Text variant="success" bold>
          Body
        </Text>
        {displayFormat === ExampleDataFormat.FORMATTED ? (
          <Text wordBreak="break-word">{JSON.stringify(registration.example.body)}</Text>
        ) : (
          <CodeBlock language="javascript">
            {JSON.stringify(registration.example.body)}
          </CodeBlock>
        )}
        {registration.example.actions.length > 0 && (
          <Fragment>
            <Text variant="success" bold>
              Actions
            </Text>
            {displayFormat === ExampleDataFormat.FORMATTED ? (
              <div style={{display: 'inline'}}>
                {registration.example.actions.map((action, index) => (
                  <InlineButton
                    key={index}
                    onClick={() => {}}
                    tooltipProps={{title: action.link}}
                    size="sm"
                  >
                    {action.label}
                  </InlineButton>
                ))}
              </div>
            ) : (
              <CodeBlock language="json">
                {JSON.stringify(registration.example.actions, null, 2)}
              </CodeBlock>
            )}
          </Fragment>
        )}
        {registration.example.chart && (
          <Fragment>
            <Text variant="success" bold>
              Chart
            </Text>
            {displayFormat === ExampleDataFormat.FORMATTED ? (
              <Tooltip
                aria-label={t('Notification details')}
                title={
                  <Grid columns="1fr auto" gap="sm" align="start" justify="start">
                    <Text bold>src</Text>
                    <Text align="left">{registration.example.chart?.url}</Text>
                    <Text bold>alt</Text>
                    <Text align="left">{registration.example.chart?.alt_text}</Text>
                  </Grid>
                }
                skipWrapper
              >
                <PlaceholderChart />
              </Tooltip>
            ) : (
              <CodeBlock language="json">
                {JSON.stringify(registration.example.chart, null, 2)}
              </CodeBlock>
            )}
          </Fragment>
        )}
        {registration.example.footer && (
          <Fragment>
            <Text variant="success" bold>
              Footer
            </Text>
            <CodeBlock language="json">
              {JSON.stringify(registration.example.footer, null, 2)}
            </CodeBlock>
          </Fragment>
        )}
      </ExampleGrid>
    </Container>
  );
}

const PlaceholderChart = styled('div')`
  height: 100px;
  width: 200px;
  border: 1px solid ${p => p.theme.tokens.border.primary};
  border-radius: ${p => p.theme.radius.md};
  background: linear-gradient(
    to bottom right,
    ${p => p.theme.tokens.background.primary},
    ${p => p.theme.tokens.background.secondary},
    ${p => p.theme.tokens.background.tertiary}
  );
`;

const InlineButton = styled(Button)`
  display: inline-block;
  margin: ${p => `0 ${p.theme.space.xs} 0 0`};
`;

const ExampleGrid = styled(Grid)`
  pre,
  code {
    white-space: pre-wrap;
  }
`;

import {DataConditionFixture} from 'sentry-fixture/automations';

import {Container} from '@sentry/scraps/layout';
import {Text} from '@sentry/scraps/text';

import {IssueType} from 'sentry/types/group';
import {DataConditionType} from 'sentry/types/workflowEngine/dataConditions';
import {AutomationBuilderErrorContext} from 'sentry/views/automations/components/automationBuilderErrorContext';
import {AutomationBuilderRow} from 'sentry/views/automations/components/automationBuilderRow';
import {DataConditionNodeContext} from 'sentry/views/automations/components/dataConditionNodeContext';

import {IssueTypeNode} from './issueType';

const condition = DataConditionFixture({
  id: 'issue-type',
  type: DataConditionType.ISSUE_TYPE,
  comparison: {value: IssueType.METRIC_ISSUE, include: true},
});

describe('Issue type filter', () => {
  it.snapshot.each(['720px', '220px'] as const)('long selected label at %s', width => (
    <Container padding="md" background="primary">
      <Text as="div">
        <Container width={width}>
          <AutomationBuilderErrorContext
            value={{
              errors: {},
              mutationErrors: undefined,
              removeError: () => {},
              setErrors: () => {},
            }}
          >
            <DataConditionNodeContext
              value={{condition, condition_id: condition.id, onUpdate: () => {}}}
            >
              <AutomationBuilderRow onDelete={() => {}}>
                <IssueTypeNode />
              </AutomationBuilderRow>
            </DataConditionNodeContext>
          </AutomationBuilderErrorContext>
        </Container>
      </Text>
    </Container>
  ));
});

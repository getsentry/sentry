import {Alert} from '@sentry/scraps/alert';
import {Stack} from '@sentry/scraps/layout';
import {Text} from '@sentry/scraps/text';

export function CloseAccountInfo() {
  return (
    <Stack gap="xl">
      <Text as="p">
        Closing this account will schedule the organization for deletion per the standard
        delay (e.g. 24 hours). When the delete operation begins, the subscription will
        automatically be cancelled.
      </Text>
      <Alert variant="warning">
        Are you sure you wish to continue? Once the process begins it is NOT REVERSIBLE.
      </Alert>
      <Text as="p" size="sm">
        Note: The customer will receive an email letting them know the account closure has
        been initiated.
      </Text>
    </Stack>
  );
}

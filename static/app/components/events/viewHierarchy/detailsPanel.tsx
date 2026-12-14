import {Container, Stack} from '@sentry/scraps/layout';
import {Text} from '@sentry/scraps/text';

import {KeyValueTableCard} from 'sentry/components/tables/keyValueTable';
import {defined} from 'sentry/utils/defined';
import {omit} from 'sentry/utils/object/omit';

import type {ViewHierarchyWindow} from '.';

type DetailsPanelProps = {
  data: ViewHierarchyWindow;
  getTitle?: (data: ViewHierarchyWindow) => string;
};

function DetailsPanel({data, getTitle}: DetailsPanelProps) {
  const contentItems = Object.entries(omit(data, ['children'])).map(([key, value]) => ({
    item: {key, value, subject: key},
  }));

  return (
    <Stack gap="md" padding="lg lg 0">
      {defined(getTitle) && (
        <Container as="header">
          <Text bold>{getTitle(data)}</Text>
        </Container>
      )}
      <KeyValueTableCard contentItems={contentItems} sortAlphabetically variant="label" />
    </Stack>
  );
}

export {DetailsPanel};

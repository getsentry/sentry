import styled from '@emotion/styled';

import {KeyValueTableCard} from 'sentry/components/tables/keyValueTable';
import {defined} from 'sentry/utils/defined';

import type {ViewHierarchyWindow} from '.';

type DetailsPanelProps = {
  data: ViewHierarchyWindow;
  getTitle?: (data: ViewHierarchyWindow) => string;
};

function DetailsPanel({data, getTitle}: DetailsPanelProps) {
  const {children: _children, ...details} = data;
  const contentItems = Object.entries(details).map(([key, value]) => ({
    item: {key, value, subject: key},
  }));

  return (
    <Container>
      {defined(getTitle) && <Title>{getTitle(data)}</Title>}
      <KeyValueTableCard contentItems={contentItems} sortAlphabetically variant="label" />
    </Container>
  );
}

export {DetailsPanel};

const Title = styled('header')`
  margin-bottom: ${p => p.theme.space.md};
  font-weight: ${p => p.theme.font.weight.sans.medium};
`;

const Container = styled('div')`
  padding: ${p => p.theme.space.lg};
  padding-bottom: 0;
`;

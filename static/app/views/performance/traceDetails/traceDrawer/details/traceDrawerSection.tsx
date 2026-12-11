import {Fragment, useState} from 'react';
import styled from '@emotion/styled';

import {Disclosure} from '@sentry/scraps/disclosure';
import {Separator} from '@sentry/scraps/separator';
import {Text} from '@sentry/scraps/text';

import {ErrorBoundary} from 'sentry/components/errorBoundary';
import {useLocalStorageState} from 'sentry/utils/useLocalStorageState';

interface TraceDrawerSectionProps {
  children: React.ReactNode;
  title: NonNullable<React.ReactNode>;
  /**
   * Shown beside the title while the section is open
   */
  actions?: React.ReactNode;
  initialCollapse?: boolean;
  /**
   * Remembers whether the user collapsed the section
   */
  storageKey?: string;
}

export function TraceDrawerSection({
  children,
  title,
  actions,
  initialCollapse = false,
  storageKey,
}: TraceDrawerSectionProps) {
  const [localCollapsed, setLocalCollapsed] = useState(initialCollapse);
  const [storedCollapsed, setStoredCollapsed] = useLocalStorageState(
    `trace-drawer-section-collapse:${storageKey}`,
    initialCollapse
  );
  const collapsed = storageKey ? storedCollapsed : localCollapsed;
  const setCollapsed = storageKey ? setStoredCollapsed : setLocalCollapsed;
  const expanded = !collapsed;

  return (
    <Fragment>
      <Disclosure
        as="section"
        size="md"
        aria-label={typeof title === 'string' ? title : undefined}
        expanded={expanded}
        onExpandedChange={isExpanded => setCollapsed(!isExpanded)}
      >
        <Disclosure.Title trailingItems={expanded ? actions : undefined}>
          {typeof title === 'string' ? <Text size="lg">{title}</Text> : title}
        </Disclosure.Title>
        <Disclosure.Content>
          <ErrorBoundary mini>{expanded ? children : null}</ErrorBoundary>
        </Disclosure.Content>
      </Disclosure>
      <SectionDivider orientation="horizontal" margin="lg 0" />
    </Fragment>
  );
}

const SectionDivider = styled(Separator)`
  &:last-child {
    display: none;
  }
`;

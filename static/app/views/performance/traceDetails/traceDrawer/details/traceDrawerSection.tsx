import {Fragment, useState} from 'react';
import styled from '@emotion/styled';

import {Disclosure} from '@sentry/scraps/disclosure';
import {Separator} from '@sentry/scraps/separator';
import {Text} from '@sentry/scraps/text';

import {ErrorBoundary} from 'sentry/components/errorBoundary';
import {trackAnalytics} from 'sentry/utils/analytics';
import {useLocalStorageState} from 'sentry/utils/useLocalStorageState';
import {useOrganization} from 'sentry/utils/useOrganization';

export type TraceDrawerSectionKey =
  | 'ai-input'
  | 'ai-output'
  | 'breadcrumbs'
  | 'cache-lifecycle'
  | 'contexts'
  | 'logs'
  | 'mcp-input'
  | 'mcp-output'
  | 'no_instrumentation_profile'
  | 'server-rendering'
  | 'span-attributes'
  | 'span-links'
  | 'span_profile_details'
  | 'trace_session_replay';

interface TraceDrawerSectionProps {
  children: React.ReactNode;
  sectionKey: TraceDrawerSectionKey;
  title: NonNullable<React.ReactNode>;
  /**
   * Shown beside the title while the section is open
   */
  actions?: React.ReactNode;
  initialCollapse?: boolean;
  /**
   * Remembers whether the user collapsed the section
   */
  persistCollapse?: boolean;
}

export function TraceDrawerSection({
  children,
  sectionKey,
  title,
  actions,
  initialCollapse = false,
  persistCollapse = false,
}: TraceDrawerSectionProps) {
  const organization = useOrganization();
  const [localCollapsed, setLocalCollapsed] = useState(initialCollapse);
  const [storedCollapsed, setStoredCollapsed] = useLocalStorageState(
    `trace-drawer-section-collapse:${sectionKey}`,
    initialCollapse
  );
  const collapsed = persistCollapse ? storedCollapsed : localCollapsed;
  const setCollapsed = persistCollapse ? setStoredCollapsed : setLocalCollapsed;
  const expanded = !collapsed;

  const onExpandedChange = (isExpanded: boolean) => {
    trackAnalytics('trace.trace_drawer_details.section_fold', {
      organization,
      sectionKey,
      open: isExpanded,
    });
    setCollapsed(!isExpanded);
  };

  return (
    <Fragment>
      <Disclosure
        as="section"
        size="md"
        aria-label={typeof title === 'string' ? title : undefined}
        expanded={expanded}
        onExpandedChange={onExpandedChange}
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

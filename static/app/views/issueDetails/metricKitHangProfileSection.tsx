import styled from '@emotion/styled';

import {InfoTip} from '@sentry/scraps/info';

import {ErrorBoundary} from 'sentry/components/errorBoundary';
import {StacktraceFlamegraph} from 'sentry/components/events/interfaces/crashContent/stackTrace/flamegraph';
import {t} from 'sentry/locale';

import {SectionKey} from './context';
import {FoldSection} from './foldSection';
import type {HangProfileData} from './metricKitHangProfileData';

export function MetricKitHangProfileSection({
  data,
  initialCollapse,
}: {
  data: HangProfileData;
  initialCollapse?: boolean;
}) {
  return (
    <ErrorBoundary mini>
      <FoldSection
        initialCollapse={initialCollapse}
        disableCollapsePersistence={initialCollapse !== undefined}
        sectionKey={SectionKey.STACKTRACE_FLAMEGRAPH}
        title={
          <span>
            {t('Hang Profile')}
            &nbsp;
            <InfoTip
              position="bottom"
              size="sm"
              title={t('This profile was reported by MetricKit during the app hang.')}
            />
          </span>
        }
      >
        {data.exceptionValue && <StyledPre>{data.exceptionValue}</StyledPre>}
        <StacktraceFlamegraph frames={data.frames} />
      </FoldSection>
    </ErrorBoundary>
  );
}

const StyledPre = styled('pre')`
  padding: 0;
  margin: 0 0 ${p => p.theme.space.md} 0;
  word-wrap: break-word;
  white-space: pre-wrap;
  background-color: inherit;
`;

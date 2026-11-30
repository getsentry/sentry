import {Activity, useRef} from 'react';
import styled from '@emotion/styled';

import {Container, Grid} from '@sentry/scraps/layout';
import {Text} from '@sentry/scraps/text';

import {Assembly} from 'sentry/components/events/interfaces/frame/assembly';
import {FrameRegisters} from 'sentry/components/events/interfaces/frame/frameRegisters';
import {usePrismTokensSourceContext} from 'sentry/components/events/interfaces/frame/usePrismTokensSourceContext';
import {
  hasAssembly,
  hasContextRegisters,
} from 'sentry/components/events/interfaces/frame/utils';
import {parseAssembly} from 'sentry/components/events/interfaces/utils';
import {LoadingIndicator} from 'sentry/components/loadingIndicator';
import {
  useStackTraceContext,
  useStackTraceFrameContext,
} from 'sentry/components/stackTrace/stackTraceContext';
import {t} from 'sentry/locale';
import {getFileExtension} from 'sentry/utils/fileExtension';
import {useOrganization} from 'sentry/utils/useOrganization';

import {FrameVariablesGrid} from './frameVariablesGrid';

interface FrameContentProps {
  effectiveContext?: Array<[number, string | null]>;
  isLoadingSourceContext?: boolean;
}

export function FrameContent({
  effectiveContext,
  isLoadingSourceContext,
}: FrameContentProps) {
  const {event, frame, frameContextId, frameIndex, isExpanded, platform} =
    useStackTraceFrameContext();
  const {frames, lastFrameIndex, meta, stacktrace} = useStackTraceContext();
  const organization = useOrganization({allowNull: true});

  // Lazy: don't mount until first expanded, then preserve via Activity.
  // A ref is sufficient — the re-render is already triggered by isExpanded changing.
  const hasBeenExpandedRef = useRef(isExpanded);
  if (isExpanded) {
    // oxlint-disable-next-line react/refs
    hasBeenExpandedRef.current = true;
  }

  const contextLines = isExpanded ? (effectiveContext ?? frame.context ?? []) : [];
  const fileExtension = isExpanded ? (getFileExtension(frame.filename ?? '') ?? '') : '';
  const prismLines = usePrismTokensSourceContext({
    contextLines,
    lineNo: frame.lineNo,
    fileExtension,
  });
  const frameRegisters = frameIndex === frames.length - 1 ? stacktrace.registers : null;
  const expandedFrameRegisters =
    frameRegisters && hasContextRegisters(frameRegisters) ? frameRegisters : null;
  const frameVariables = frame.vars;
  const hasFrameAssembly = hasAssembly(frame, platform);
  const hasSourceContext = contextLines.length > 0;
  const hasFrameVariables = !!frameVariables && Object.keys(frameVariables).length > 0;
  const hasFrameRegisters = !!expandedFrameRegisters;
  // Extracted variables answer most of what the registers are read for.
  const collapseRegisters =
    hasFrameVariables && !!organization?.features.includes('native-variable-extraction');
  const hasAnyFrameDetails =
    hasSourceContext ||
    isLoadingSourceContext ||
    hasFrameVariables ||
    hasFrameRegisters ||
    hasFrameAssembly;
  const shouldShowNoDetails =
    frameIndex === lastFrameIndex && frameIndex === 0 && !hasAnyFrameDetails;

  // oxlint-disable-next-line react/refs
  if (!hasBeenExpandedRef.current) {
    return null;
  }

  return (
    <Activity mode={isExpanded ? 'visible' : 'hidden'}>
      <Container
        id={frameContextId}
        background="primary"
        overflowX="hidden"
        data-test-id="core-stacktrace-frame-context"
      >
        {isLoadingSourceContext ? (
          <Container padding="sm md">
            <LoadingIndicator mini size={16} />
            {t('Loading source context…')}
          </Container>
        ) : hasSourceContext ? (
          <Grid width="100%" minWidth="0" columns="minmax(min-content, max-content) 1fr">
            {contextLines.map(([lineNumber, lineValue], lineIndex) => (
              <FrameSourceRow
                key={`${lineNumber}-${lineIndex}`}
                isActive={lineNumber === frame.lineNo}
              >
                <FrameSourceLineNumber
                  aria-label={`Line ${lineNumber}`}
                  isActive={lineNumber === frame.lineNo}
                >
                  {lineNumber}
                </FrameSourceLineNumber>
                <FrameSourceCode
                  className={fileExtension ? `language-${fileExtension}` : undefined}
                >
                  {(
                    prismLines[lineIndex] ?? [
                      {children: lineValue ?? '', className: 'token'},
                    ]
                  ).map((token, tokenIndex) => (
                    <span key={tokenIndex} className={token.className}>
                      {token.children}
                    </span>
                  ))}
                </FrameSourceCode>
              </FrameSourceRow>
            ))}
          </Grid>
        ) : shouldShowNoDetails ? (
          <Container padding="sm md">
            <Text size="xs" variant="muted">
              {t('No additional details are available for this frame.')}
            </Text>
          </Container>
        ) : null}
        {hasFrameVariables ? (
          <FrameVariablesGrid
            platform={platform}
            data={frameVariables}
            meta={meta?.frames?.[frameIndex]?.vars}
          />
        ) : null}
        {hasFrameRegisters ? (
          <Container borderTopColor="primary">
            <FrameRegisters
              registers={expandedFrameRegisters}
              collapsedByDefault={collapseRegisters}
              meta={meta?.registers}
              deviceArch={event.contexts?.device?.arch}
            />
          </Container>
        ) : null}
        {hasFrameAssembly ? (
          <Container borderTopColor="primary">
            <Assembly {...parseAssembly(frame.package ?? null)} />
          </Container>
        ) : null}
      </Container>
    </Activity>
  );
}

const FrameSourceRow = styled('div')<{isActive: boolean}>`
  display: grid;
  grid-column: 1 / -1;
  grid-template-columns: subgrid;
  align-items: start;
  min-width: 0;
  background: ${p => (p.isActive ? p.theme.tokens.background.secondary : 'transparent')};
`;

const FrameSourceLineNumber = styled('div')<{isActive: boolean}>`
  display: flex;
  align-items: center;
  justify-content: flex-end;
  min-height: 1.8em;
  font-family: ${p => p.theme.font.family.mono};
  font-size: ${p => p.theme.font.size.sm};
  color: ${p => p.theme.tokens.content.secondary};
  line-height: 1.8;
  text-align: right;
  user-select: none;
  padding-inline: 1ch;
  border-right: 3px solid transparent;
`;

// overrides code[class*='language-'] in global.tsx
const FrameSourceCode = styled('code')`
  color: ${p => p.theme.tokens.content.primary};
  font-family: ${p => p.theme.font.family.mono};
  font-size: ${p => p.theme.font.size.sm};
  line-height: 1.8;
  display: block;
  min-width: 0;
  padding-inline: 1ch;
  background: transparent;
  padding-block: 0;
  border-radius: 0;

  && {
    white-space: pre-wrap;
    overflow-wrap: anywhere;
    word-break: break-word;
    background: transparent;
  }
`;

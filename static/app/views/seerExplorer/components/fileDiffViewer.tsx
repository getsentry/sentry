import {Fragment, useMemo, useState} from 'react';
import {css} from '@emotion/react';
import styled from '@emotion/styled';
import {IconChevron} from '@sentry/icons/chevron';

import {getPrismLanguage} from '@sentry/scraps/codeBlock';
import {Container, Flex} from '@sentry/scraps/layout';
import {Text} from '@sentry/scraps/text';

import {
  DiffFileType,
  DiffLineType,
  type DiffLine,
  type FilePatch,
} from 'sentry/components/events/autofix/types';
import {InteractionStateLayer} from 'sentry/components/interactionStateLayer/interactionStateLayer';
import {DIFF_COLORS} from 'sentry/components/splitDiff';
import {t} from 'sentry/locale';
import {usePrismTokens} from 'sentry/utils/usePrismTokens';

import {OpenFileButton} from './openFileButton';

interface FileDiffViewerProps {
  patch: FilePatch;
  /**
   * Whether the file diff can be collapsed/expanded by clicking the header.
   * Default: false
   */
  collapsible?: boolean;
  /**
   * Whether the file diff should be expanded by default when collapsible is true.
   * Default: false (collapsed by default)
   */
  defaultExpanded?: boolean;
  /**
   * Web URL for the file in its source repository. When set, the header shows a
   * button that opens it.
   */
  fileUrl?: string | null;
  /**
   * Hides the built-in header (path + added/removed) for consumers that render
   * their own. Default: false
   */
  hideHeader?: boolean;
  /**
   * Hides the line number gutter and the hunk headers, for a diff whose position
   * in the file is unknown. Default: false
   */
  hideLineNumbers?: boolean;
  /**
   * Optional repo name to display in the file header.
   * If provided, will show as "repoName:filePath", otherwise just "filePath"
   */
  repoName?: string;
  /**
   * Whether to show border and border-radius on the wrapper.
   * Default: false
   */
  showBorder?: boolean;
  /**
   * Whether to use Flex component for deleted file message.
   * Default: false (uses styled div)
   */
  useFlexForDeleted?: boolean;
}

function detectLanguageFromPath(filePath: string): string {
  if (!filePath) {
    return 'plaintext';
  }
  const extension = filePath.split('.').pop()?.toLowerCase();
  if (!extension) {
    return 'plaintext';
  }

  const language = getPrismLanguage(extension);
  return language || 'plaintext';
}

function DiffLineContent({line, fileName}: {line: DiffLine; fileName?: string}) {
  const language = useMemo(
    () => (fileName ? detectLanguageFromPath(fileName) : 'plaintext'),
    [fileName]
  );

  const tokens = usePrismTokens({code: line.value, language});

  return (
    <SyntaxHighlightedCode>
      <pre className={`language-${language}`}>
        <code>
          {tokens.map((lineTokens, i) => (
            <Fragment key={i}>
              {lineTokens.map((token, j) => (
                <span key={j} className={token.className}>
                  {token.children}
                </span>
              ))}
            </Fragment>
          ))}
        </code>
      </pre>
    </SyntaxHighlightedCode>
  );
}

function HunkHeader({
  sectionHeader,
  sourceLength,
  sourceStart,
  targetLength,
  targetStart,
}: {
  sectionHeader: string;
  sourceLength: number;
  sourceStart: number;
  targetLength: number;
  targetStart: number;
}) {
  return (
    <HunkHeaderContent>{`@@ -${sourceStart},${sourceLength} +${targetStart},${targetLength} @@ ${sectionHeader ? ' ' + sectionHeader : ''}`}</HunkHeaderContent>
  );
}

export function FileDiffViewer({
  patch,
  fileUrl,
  repoName,
  showBorder = false,
  useFlexForDeleted = false,
  collapsible = false,
  defaultExpanded = false,
  hideHeader = false,
  hideLineNumbers = false,
}: FileDiffViewerProps) {
  const [isExpanded, setIsExpanded] = useState(collapsible ? defaultExpanded : true);
  const isDelete = patch.type === DiffFileType.DELETED;
  const filePath = repoName ? `${repoName}:${patch.path}` : patch.path;

  return (
    <FileDiffWrapper showBorder={showBorder}>
      {!hideHeader && (
        <FileHeader
          collapsible={collapsible}
          onClick={collapsible ? () => setIsExpanded(value => !value) : undefined}
        >
          {collapsible && <InteractionStateLayer />}
          <Flex align="center" gap="md">
            <FileAdded>+{patch.added}</FileAdded>
            <FileRemoved>-{patch.removed}</FileRemoved>
          </Flex>
          <Flex align="center" gap="xs" minWidth="0">
            <FilePathName title={filePath}>{filePath}</FilePathName>
            <OpenFileButton fileUrl={fileUrl} />
          </Flex>
          {collapsible && (
            <IconChevron size="xs" direction={isExpanded ? 'up' : 'down'} />
          )}
        </FileHeader>
      )}
      {isExpanded && (
        <Fragment>
          {isDelete ? (
            useFlexForDeleted ? (
              <Flex align="center" justify="center" padding="3xl">
                <Text variant="muted">{t('This file will be deleted.')}</Text>
              </Flex>
            ) : (
              <DeletedFileMessage>{t('This file will be deleted.')}</DeletedFileMessage>
            )
          ) : (
            <DiffContainer
              hasTopBorder={!(hideHeader && showBorder)}
              hideLineNumbers={hideLineNumbers}
            >
              {patch.hunks.map((hunk, hunkIndex) => (
                <Fragment key={hunkIndex}>
                  {!hideLineNumbers && (
                    <Fragment>
                      <Container background="secondary" column="1 / 3" />
                      <HunkHeader
                        sourceStart={hunk.source_start}
                        sourceLength={hunk.source_length}
                        targetStart={hunk.target_start}
                        targetLength={hunk.target_length}
                        sectionHeader={hunk.section_header}
                      />
                    </Fragment>
                  )}
                  {hunk.lines.map((line, lineIndex) => (
                    <Fragment key={`${hunkIndex}-${lineIndex}`}>
                      {!hideLineNumbers && (
                        <Fragment>
                          <LineNumber lineType={line.line_type}>
                            {line.source_line_no}
                          </LineNumber>
                          <LineNumber lineType={line.line_type}>
                            {line.target_line_no}
                          </LineNumber>
                        </Fragment>
                      )}
                      <DiffContent lineType={line.line_type}>
                        <DiffLineContent line={line} fileName={patch.path} />
                      </DiffContent>
                    </Fragment>
                  ))}
                </Fragment>
              ))}
            </DiffContainer>
          )}
        </Fragment>
      )}
    </FileDiffWrapper>
  );
}

const SyntaxHighlightedCode = styled('div')`
  font-family: ${p => p.theme.font.family.mono};
  white-space: pre;

  && pre,
  && code {
    margin: 0;
    padding: 0;
    background: transparent;
  }
`;

const FileDiffWrapper = styled('div')<{showBorder?: boolean}>`
  font-family: ${p => p.theme.font.family.mono};
  font-size: ${p => p.theme.font.size.sm};
  line-height: 20px;
  vertical-align: middle;
  overflow: hidden;
  background-color: ${p => p.theme.tokens.background.primary};
  ${p =>
    p.showBorder
      ? css`
          border: 1px solid ${p.theme.tokens.border.primary};
        `
      : ''}
  ${p =>
    p.showBorder
      ? css`
          border-radius: ${p.theme.radius.md};
        `
      : ''}
`;

const FileHeader = styled('div')<{collapsible?: boolean}>`
  position: relative;
  display: grid;
  align-items: center;
  grid-template-columns: minmax(60px, auto) 1fr ${p => (p.collapsible ? 'auto' : '')};
  gap: ${p => p.theme.space.xl};
  background-color: ${p => p.theme.tokens.background.secondary};
  padding: ${p => p.theme.space.md} ${p => p.theme.space.xl};
  ${p => (p.collapsible ? 'cursor: pointer;' : '')}
`;

const FileAdded = styled('div')`
  color: ${p => p.theme.tokens.content.success};
`;

const FileRemoved = styled('div')`
  color: ${p => p.theme.tokens.content.danger};
`;

const FilePathName = styled('div')`
  text-overflow: ellipsis;
  overflow: hidden;
  white-space: nowrap;
  direction: rtl;
  text-align: left;
`;

const DeletedFileMessage = styled('div')`
  display: flex;
  align-items: center;
  justify-content: center;
  padding: ${p => p.theme.space['2xl']};
  color: ${p => p.theme.tokens.content.secondary};
`;

const DiffContainer = styled('div')<{hasTopBorder: boolean; hideLineNumbers: boolean}>`
  border-top: ${p =>
    p.hasTopBorder ? `1px solid ${p.theme.tokens.border.secondary}` : 'none'};
  display: grid;
  grid-template-columns: ${p => (p.hideLineNumbers ? '1fr' : 'auto auto 1fr')};
  overflow-x: auto;
`;

const HunkHeaderContent = styled('div')`
  grid-column: 3 / -1;
  background-color: ${p => p.theme.tokens.background.secondary};
  color: ${p => p.theme.tokens.content.secondary};
  padding: ${p => p.theme.space.sm} ${p => p.theme.space.md} ${p => p.theme.space.sm}
    ${p => p.theme.space['3xl']};
  white-space: pre-wrap;
`;

const LineNumber = styled('div')<{lineType: DiffLineType}>`
  display: flex;
  padding: ${p => p.theme.space['2xs']} ${p => p.theme.space.md};
  user-select: none;
  background-color: ${p => p.theme.tokens.background.secondary};
  color: ${p => p.theme.tokens.content.secondary};

  ${p =>
    p.lineType === DiffLineType.ADDED &&
    css`
      background-color: ${DIFF_COLORS.added};
      color: ${p.theme.tokens.content.primary};
    `}
  ${p =>
    p.lineType === DiffLineType.REMOVED &&
    css`
      background-color: ${DIFF_COLORS.removed};
      color: ${p.theme.tokens.content.primary};
    `}

  & + & {
    padding-left: 0;
  }
`;

const DiffContent = styled('div')<{lineType: DiffLineType}>`
  position: relative;
  min-height: 1lh;
  padding-left: ${p => p.theme.space['3xl']};
  padding-right: ${p => p.theme.space['3xl']};
  white-space: pre-wrap;
  word-break: break-all;
  word-wrap: break-word;
  overflow: visible;

  ${p =>
    p.lineType === DiffLineType.ADDED &&
    css`
      background-color: ${DIFF_COLORS.addedRow};
      color: ${p.theme.tokens.content.primary};
    `}
  ${p =>
    p.lineType === DiffLineType.REMOVED &&
    css`
      background-color: ${DIFF_COLORS.removedRow};
      color: ${p.theme.tokens.content.primary};
    `}

  &::before {
    content: ${p =>
      p.lineType === DiffLineType.ADDED
        ? "'+'"
        : p.lineType === DiffLineType.REMOVED
          ? "'-'"
          : "''"};
    position: absolute;
    top: 1px;
    left: ${p => p.theme.space.md};
  }
`;

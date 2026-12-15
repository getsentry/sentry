import {useMemo, type ReactNode} from 'react';
import styled from '@emotion/styled';

import {CopyToClipboardButton} from '@sentry/scraps/clipboard';
import {Container, Stack} from '@sentry/scraps/layout';

import {t} from 'sentry/locale';
import {FileDiffViewer} from 'sentry/views/seerExplorer/components/fileDiffViewer';

import {parseDiff} from './parseDiff';

export function isDiffLanguage(lang: string | undefined): boolean {
  return /^(diff|patch)\b/i.test(lang ?? '');
}

interface DiffCodeBlockProps {
  diff: string;
  /** Rendered when the block doesn't hold a diff. */
  fallback: ReactNode;
}

export function DiffCodeBlock({diff, fallback}: DiffCodeBlockProps) {
  const sections = useMemo(() => parseDiff(diff), [diff]);

  if (sections.length === 0) {
    return fallback;
  }

  return (
    <HoverArea position="relative" minWidth="0" data-test-id="seer-diff-code-block">
      <Stack gap="md">
        {sections.map(({patch, hasLineNumbers}, index) => (
          <FileDiffViewer
            key={index}
            patch={patch}
            hideHeader={!patch.path}
            hideLineNumbers={!hasLineNumbers}
            showBorder
          />
        ))}
      </Stack>
      <Container data-copy-diff position="absolute" top="0" right="0" padding="xs">
        <CopyToClipboardButton aria-label={t('Copy diff')} size="xs" text={diff} />
      </Container>
    </HoverArea>
  );
}

const HoverArea = styled(Container)`
  & > [data-copy-diff] {
    opacity: 0;
    transition: opacity 0.1s ease-out;
  }

  &:hover > [data-copy-diff],
  & > [data-copy-diff]:focus-within {
    opacity: 1;
  }
`;

import {Fragment, useCallback} from 'react';
import {createPortal} from 'react-dom';
import styled from '@emotion/styled';

import {ListBox} from '@sentry/scraps/compactSelect';
import type {SelectOptionOrSectionWithKey} from '@sentry/scraps/compactSelect';
import {Container} from '@sentry/scraps/layout';
import {ExternalLink} from '@sentry/scraps/link';
import {Overlay} from '@sentry/scraps/overlay';

import {LoadingIndicator} from 'sentry/components/loadingIndicator';
import {useSearchQueryBuilderLayout} from 'sentry/components/searchQueryBuilder/context';
import type {CustomComboboxMenuProps} from 'sentry/components/searchQueryBuilder/tokens/combobox';
import {itemIsSection} from 'sentry/components/searchQueryBuilder/tokens/utils';
import {type Token, type TokenResult} from 'sentry/components/searchSyntax/parser';
import {isRegexOperator, isWildcardOperator} from 'sentry/components/searchSyntax/utils';
import {t, tct} from 'sentry/locale';

interface ConstrainAndAlignListBoxArgs {
  popoverRef: React.RefObject<HTMLElement | null>;
  referenceRef: React.RefObject<HTMLElement | null>;
  refsToSync: Array<React.RefObject<HTMLElement | null>>;
}

function constrainAndAlignListBox({
  popoverRef,
  referenceRef,
  refsToSync,
}: ConstrainAndAlignListBoxArgs) {
  if (!referenceRef.current || !popoverRef.current) {
    return;
  }

  const referenceRect = referenceRef.current.getBoundingClientRect();
  const popoverRect = popoverRef.current.getBoundingClientRect();

  refsToSync.forEach(ref => {
    if (!ref.current) {
      return;
    }
    ref.current.style.maxWidth = `${referenceRect.width}px`;
  });

  // Align popover position when it's width is constrained
  if (popoverRect.width === referenceRect.width) {
    const parentOfTarget = popoverRef.current.offsetParent || document.documentElement;
    const parentRect = parentOfTarget.getBoundingClientRect();

    const sourceCenterViewport = referenceRect.left + referenceRect.width / 2;
    const desiredTargetLeftViewport = sourceCenterViewport - popoverRect.width / 2;
    const newX = desiredTargetLeftViewport - parentRect.left;

    popoverRef.current.style.left = `${newX}px`;
  } else {
    popoverRef.current.style.left = 'auto';

    // Defer horizontal position to Floating UI, then pull the menu back inside
    // the viewport if a far-right anchor (e.g. a long, scrolled list of chips)
    // pushed it off the right edge.
    const viewportMargin = 8;
    const rect = popoverRef.current.getBoundingClientRect();
    const rightOverflow =
      rect.right - (document.documentElement.clientWidth - viewportMargin);
    if (rightOverflow > 0) {
      popoverRef.current.style.left = `-${rightOverflow}px`;
    }
  }
}

function WildcardFooter({
  canUseWildcard,
  token,
  valueHint,
}: {
  canUseWildcard: boolean;
  token: TokenResult<Token.FILTER>;
  valueHint: string | undefined;
}) {
  if (valueHint) {
    return <Container>{valueHint}</Container>;
  }

  if (isRegexOperator(token.operator)) {
    return (
      <Container>
        {tct(
          'Regular expression ([link:RE2 syntax]). Patterns match anywhere in the value. Write [code:^(pattern)$] to match the whole value.',
          {
            link: (
              <ExternalLink
                href="https://docs.sentry.io/concepts/search/#regular-expressions-logs-only"
                onMouseDown={e => e.preventDefault()}
              />
            ),
            code: <code />,
          }
        )}
      </Container>
    );
  }

  if (isWildcardOperator(token.operator)) {
    return (
      <Container>{t('Switch to "is" operator to use wildcard (*) matching')}</Container>
    );
  }

  if (canUseWildcard) {
    return <Container>{t('Wildcard (*) matching allowed')}</Container>;
  }

  return null;
}

interface ValueListBoxProps<T> extends CustomComboboxMenuProps<T> {
  canUseWildcard: boolean;
  isLoading: boolean;
  isMultiSelect: boolean;
  items: T[];
  token: TokenResult<Token.FILTER>;
  valueHint: string | undefined;
  wrapperRef: React.RefObject<HTMLDivElement | null>;
  portalTarget?: HTMLElement | null;
}

function Footer({
  isMultiSelect,
  canUseWildcard,
  token,
  valueHint,
}: {
  canUseWildcard: boolean;
  isMultiSelect: boolean;
  token: TokenResult<Token.FILTER>;
  valueHint: string | undefined;
}) {
  if (
    !isMultiSelect &&
    !canUseWildcard &&
    !valueHint &&
    !isRegexOperator(token.operator)
  ) {
    return null;
  }

  return (
    <FooterContainer>
      {isMultiSelect ? (
        <Container>{t('Use the checkboxes to select multiple')}</Container>
      ) : null}
      <WildcardFooter
        canUseWildcard={canUseWildcard}
        token={token}
        valueHint={valueHint}
      />
    </FooterContainer>
  );
}

export function ValueListBox<T extends SelectOptionOrSectionWithKey<string>>({
  hiddenOptions,
  isOpen,
  isLoading,
  listBoxProps,
  listBoxRef,
  popoverRef,
  state,
  overlayProps,
  filterValue,
  isMultiSelect,
  items,
  canUseWildcard,
  portalTarget,
  token,
  valueHint,
  wrapperRef,
}: ValueListBoxProps<T>) {
  const {menuPresentation} = useSearchQueryBuilderLayout();
  const totalOptions = items.reduce(
    (acc, item) => acc + (itemIsSection(item) ? item.options.length : 1),
    0
  );
  const anyItemsShowing = totalOptions > hiddenOptions.size;

  const listBoxRefCallback = useCallback(
    (element: HTMLUListElement | null) => {
      listBoxRef.current = element;

      if (!element || menuPresentation === 'panel') {
        return;
      }

      const refsToSync = [listBoxRef, popoverRef];

      constrainAndAlignListBox({popoverRef, refsToSync, referenceRef: wrapperRef});

      const observer = new ResizeObserver(() => {
        constrainAndAlignListBox({popoverRef, refsToSync, referenceRef: wrapperRef});
      });

      observer.observe(element);

      return () => {
        observer.disconnect();
      };
    },
    [listBoxRef, menuPresentation, popoverRef, wrapperRef]
  );

  // A field with a value hint shows it even while there is nothing to suggest.
  if (
    !isOpen ||
    (!anyItemsShowing && !isLoading && !isRegexOperator(token.operator) && !valueHint)
  ) {
    return null;
  }

  const valueListBoxContent = (
    <StyledPositionWrapper {...overlayProps} visible={isOpen}>
      <SectionedOverlay ref={popoverRef}>
        {isLoading && hiddenOptions.size >= totalOptions ? (
          <LoadingWrapper>
            <LoadingIndicator size={24} />
          </LoadingWrapper>
        ) : (
          <Fragment>
            <StyledListBox
              {...listBoxProps}
              fullWidth={menuPresentation === 'panel'}
              ref={listBoxRefCallback}
              listState={state}
              hasSearch={!!filterValue}
              hiddenOptions={hiddenOptions}
              overlayIsOpen={isOpen}
              showSectionHeaders={!filterValue}
              size="sm"
              style={{maxWidth: overlayProps.style!.maxWidth}}
            />
            {isLoading && anyItemsShowing ? (
              <LoadingWrapper height="32px" width="100%">
                <LoadingIndicator size={24} />
              </LoadingWrapper>
            ) : null}
            <Footer
              isMultiSelect={isMultiSelect}
              canUseWildcard={canUseWildcard}
              token={token}
              valueHint={valueHint}
            />
          </Fragment>
        )}
      </SectionedOverlay>
    </StyledPositionWrapper>
  );

  if (portalTarget) {
    return createPortal(valueListBoxContent, portalTarget);
  }

  return valueListBoxContent;
}

const SectionedOverlay = styled(Overlay)`
  display: grid;
  grid-template-rows: 1fr auto;
  overflow: hidden;
  max-height: 340px;
  width: min-content;
`;

const StyledListBox = styled(ListBox, {shouldForwardProp: prop => prop !== 'fullWidth'})<{
  fullWidth: boolean;
}>`
  width: ${p => (p.fullWidth ? '100%' : 'min-content')};
  min-width: ${p => (p.fullWidth ? '0' : '200px')};
`;

const StyledPositionWrapper = styled('div')<{visible?: boolean}>`
  display: ${p => (p.visible ? 'block' : 'none')};
  z-index: ${p => p.theme.zIndex.tooltip};
`;

const FooterContainer = styled('div')`
  padding: ${p => p.theme.space.md} ${p => p.theme.space.xl};
  color: ${p => p.theme.tokens.content.secondary};
  border-top: 1px solid ${p => p.theme.tokens.border.secondary};
  font-size: ${p => p.theme.font.size.sm};
  display: flex;
  flex-direction: column;
  gap: ${p => p.theme.space.xs};
`;

const LoadingWrapper = styled('div')<{height?: string; width?: string}>`
  display: flex;
  justify-content: center;
  align-items: center;
  height: ${p => p.height ?? '140px'};
  width: ${p => p.width ?? '200px'};
`;

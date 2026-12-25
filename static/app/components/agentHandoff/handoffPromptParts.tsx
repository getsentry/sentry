import {useState, type PointerEventHandler, type ReactNode} from 'react';
import {css, ThemeProvider, type Theme} from '@emotion/react';
import styled from '@emotion/styled';

import {Alert} from '@sentry/scraps/alert';
import {InfoText} from '@sentry/scraps/info';
import {Container} from '@sentry/scraps/layout';
import {ExternalLink} from '@sentry/scraps/link';
import {Text} from '@sentry/scraps/text';
import {darkTheme} from '@sentry/scraps/theme';

import {t} from 'sentry/locale';

import {getHandoffGuideUrl, getHandoffPrompt} from './handoffPrompt';
import {AgentHandoffFlow, type AgentHandoffContext} from './types';
import {useHandoffPromptInteractions} from './useHandoffPromptInteractions';

interface HandoffPromptErrorProps {
  /**
   * False while the context is still loading. A retry then fails with the same
   * error, so the button is hidden until a copy can succeed.
   */
  canRetry: boolean;
  error: Error | null;
  isRetrying: boolean;
  onRetry: () => void;
}

export function HandoffPromptError({
  canRetry,
  error,
  isRetrying,
  onRetry,
}: HandoffPromptErrorProps) {
  if (!error) {
    return null;
  }
  return (
    <Alert
      variant="danger"
      trailingItems={
        canRetry && (
          <Alert.Button busy={isRetrying} variant="secondary" onClick={onRetry}>
            {t('Retry')}
          </Alert.Button>
        )
      }
    >
      {error.message}
    </Alert>
  );
}

interface HandoffPromptBoxProps<Flow extends AgentHandoffFlow> {
  context: AgentHandoffContext<Flow> | null;
  flow: Flow;
  onCopyPrompt: () => void;
  /**
   * Squares the bottom corners, for a button attached right under the box.
   */
  attached?: boolean;
  onSelect?: () => void;
  /** `md` sets the prompt in larger, looser monospace text with roomier vertical padding. */
  size?: 'sm' | 'md';
  /**
   * The text around the masked code. Defaults to the agent prompt.
   */
  text?: (code: ReactNode) => ReactNode;
}

export function HandoffPromptBox<Flow extends AgentHandoffFlow>({
  attached = false,
  context,
  flow,
  onCopyPrompt,
  onSelect,
  size = 'sm',
  text,
}: HandoffPromptBoxProps<Flow>) {
  const [isPromptSelected, setIsPromptSelected] = useState(false);
  const guideUrl = getHandoffGuideUrl();

  const {
    promptProps: {onCopy, onPointerDown, ref: promptRef, tabIndex},
  } = useHandoffPromptInteractions(onCopyPrompt);

  const handlePointerDown: PointerEventHandler<HTMLDivElement> = event => {
    onPointerDown(event);
    if (event.button === 0) {
      setIsPromptSelected(true);
      onSelect?.();
    }
  };

  const maskedCode = (
    <MaskedCode
      data-selected={isPromptSelected || undefined}
      monospace
      variant="warning"
      title={t('The secret code authorizes your agent on your behalf')}
    >
      sntryh_****
    </MaskedCode>
  );

  return (
    <ThemeProvider theme={darkTheme}>
      <Container
        background="primary"
        borderColor="primary"
        radius={attached ? 'md md 0 0' : 'md'}
        padding={size === 'md' ? 'lg xl' : 'md xl'}
      >
        {promptBoxProps => (
          <PromptBox {...promptBoxProps} onCopy={onCopy}>
            <PromptText
              ref={promptRef}
              as="div"
              monospace
              size={size}
              density={size === 'md' ? 'comfortable' : undefined}
              tabIndex={tabIndex}
              textWrap="wrap"
              onBlur={() => setIsPromptSelected(false)}
              onPointerDown={handlePointerDown}
            >
              {text
                ? text(maskedCode)
                : getHandoffPrompt(flow, context, {
                    url: (
                      // Stop the prompt from selecting itself so the click opens the link.
                      <ExternalLink
                        href={guideUrl}
                        onPointerDown={event => event.stopPropagation()}
                      >
                        {guideUrl}
                      </ExternalLink>
                    ),
                    code: maskedCode,
                  })}
            </PromptText>
          </PromptBox>
        )}
      </Container>
    </ThemeProvider>
  );
}

const PromptBox = styled('div')`
  box-shadow: inset 0 1px 0
    ${p => p.theme.tokens.interactive.chonky.debossed.neutral.chonk};
`;

const accentSelection = (p: {theme: Theme}) => css`
  &::selection {
    background: ${p.theme.tokens.background.accent.vibrant};
    color: ${p.theme.tokens.content.onVibrant.light};
  }
`;

const PromptText = styled(Text)`
  ${accentSelection}
  user-select: all;

  /* Focus is only set programmatically to select the prompt; it is not tabbable. */
  &:focus {
    outline: none;
  }
`;

const MaskedCode = styled(InfoText)`
  position: relative;
  isolation: isolate;
  text-decoration: none;
  ${accentSelection}

  &::before {
    content: '';
    position: absolute;
    inset: 0 calc(-1 * ${p => p.theme.space.xs});
    z-index: -1;
    background: ${p => p.theme.tokens.background.transparent.warning.muted};
    border-radius: ${p => p.theme.radius.xs};
    pointer-events: none;
  }

  &[data-selected]::before {
    display: none;
  }
`;

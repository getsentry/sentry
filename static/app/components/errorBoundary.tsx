import {Component, Fragment, lazy, Suspense} from 'react';
import styled from '@emotion/styled';
import {IconClose} from '@sentry/icons/close';
import * as Sentry from '@sentry/react';

import {Alert} from '@sentry/scraps/alert';
import {Button} from '@sentry/scraps/button';
import {Flex} from '@sentry/scraps/layout';
import {Heading} from '@sentry/scraps/text';

import {t} from 'sentry/locale';

type StaticErrorMessageProps = {heading: React.ReactNode; message?: React.ReactNode};

function StaticErrorMessage({heading, message}: StaticErrorMessageProps) {
  return (
    <div>
      <Heading as="h4">{heading}</Heading>
      {message}
    </div>
  );
}

// This loads while the app is failing, maybe from a stale deploy or outage that breaks it too.
const DetailedError = lazy(() =>
  import('./errors/detailedError')
    .then(m => ({default: m.DetailedError}))
    .catch(() => ({default: StaticErrorMessage}))
);

type DefaultProps = {mini: boolean};

type CustomComponentRenderProps = {error: Error | null};

type Props = DefaultProps & {
  // allow the error message to be dismissable, which allows the
  // component that errored to be able to render again. this
  // allows a component like GlobalDrawer to be openable again, otherwise if
  // you hit an error in drawer, you'll need to refresh to see
  // it again. this is because GlobalDrawer is rendered high up
  // in the tree and does not get unmounted, so error state will
  // never change.
  allowDismiss?: boolean;
  children?: React.ReactNode;
  // To add context for better UX
  className?: string;
  customComponent?: ((props: CustomComponentRenderProps) => React.ReactNode) | null;
  /** Content displayed above the mini error fallback. */
  header?: React.ReactNode;
  message?: React.ReactNode;
  /** Overrides dismissal. By default, dismissing retries the children. */
  onDismiss?: () => void;
  /** Clears a caught error when changed, without remounting healthy children. */
  resetKey?: React.Key;
};

type State = {error: Error | null; resetKey: Props['resetKey']};

const exclamation = ['Raspberries', 'Snap', 'Frig', 'Welp', 'Uhhhh', 'Hmmm'] as const;

function getExclamation() {
  return exclamation[Math.floor(Math.random() * exclamation.length)];
}

export class ErrorBoundary extends Component<Props, State> {
  static defaultProps: DefaultProps = {mini: false};

  state: State = {error: null, resetKey: this.props.resetKey};

  static getDerivedStateFromProps(props: Props, state: State): Partial<State> | null {
    if (!Object.is(props.resetKey, state.resetKey)) {
      return {error: null, resetKey: props.resetKey};
    }
    return null;
  }

  componentDidMount(): void {
    // Reset error state on HMR (Hot Module Replacement) in development
    // This ensures that when React Fast Refresh occurs, the error boundary
    // doesn't persist stale error state after code fixes
    if (process.env.NODE_ENV === 'development') {
      if (typeof module !== 'undefined' && module.hot) {
        module.hot.accept(this.handleClose);
      }
    }
  }

  componentDidCatch(_error: Error | string, errorInfo: React.ErrorInfo) {
    const error = typeof _error === 'string' ? new Error(_error) : _error;

    this.setState({error});
    Sentry.withScope(scope => {
      try {
        // Based on https://github.com/getsentry/sentry-javascript/blob/6f4ad562c469f546f1098136b65583309d03487b/packages/react/src/errorboundary.tsx#L75-L85
        const errorBoundaryError = new Error(error.message);
        errorBoundaryError.name = `React ErrorBoundary ${errorBoundaryError.name}`;
        errorBoundaryError.stack = errorInfo.componentStack!;

        error.cause = errorBoundaryError;
      } catch {
        // Some browsers won't let you write to Error instance
        scope.setExtra('errorInfo', errorInfo);
      } finally {
        Sentry.captureException(error);
      }
    });
  }

  componentWillUnmount(): void {
    // Clean up HMR listeners to prevent memory leaks
    if (process.env.NODE_ENV === 'development') {
      if (typeof module !== 'undefined' && module.hot) {
        module.hot.dispose(this.handleClose);
      }
    }
  }

  handleClose = () => {
    this.setState({error: null});
  };

  handleDismiss = () => {
    if (this.props.onDismiss) {
      this.props.onDismiss();
    } else {
      this.handleClose();
    }
  };

  render() {
    const {error} = this.state;

    if (!error) {
      // when there's not an error, render children untouched
      return this.props.children;
    }

    const {customComponent, mini, message, className, header} = this.props;

    if (customComponent === null) {
      return null;
    }

    if (customComponent) {
      return customComponent({error: this.state.error});
    }

    if (mini) {
      return (
        <Fragment>
          {header}
          <Alert variant="danger" role="alert" className={className}>
            <Flex align="center" justify="between" gap="md">
              {message || t('There was a problem rendering this component')}
              {this.props.allowDismiss && (
                <Button
                  aria-label={t('Dismiss error')}
                  icon={<IconClose size="xs" />}
                  size="zero"
                  variant="transparent"
                  onClick={this.handleDismiss}
                />
              )}
            </Flex>
          </Alert>
        </Fragment>
      );
    }

    const heading = getExclamation();
    const detailedMessage = t(
      `Something went horribly wrong rendering this page.
We use a decent error reporting service so this will probably be fixed soon. Unless our error reporting service is also broken. That would be awkward.
Anyway, we apologize for the inconvenience.`
    );

    return (
      <Wrapper data-test-id="error-boundary">
        <Suspense
          fallback={<StaticErrorMessage heading={heading} message={detailedMessage} />}
        >
          <DetailedError heading={heading} message={detailedMessage} />
        </Suspense>
        <StackTrace>{error.toString()}</StackTrace>
      </Wrapper>
    );
  }
}

const Wrapper = styled('div')`
  color: ${p => p.theme.tokens.content.primary};
  padding: ${p => p.theme.space['2xl']};
  max-width: 1000px;
  margin: auto;
`;

const StackTrace = styled('pre')`
  white-space: pre-wrap;
  margin: ${p => p.theme.space['3xl']};
  margin-left: 85px;
  margin-right: 18px;
`;

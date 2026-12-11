import {render, screen} from 'sentry-test/reactTestingLibrary';

import {RequestError} from 'sentry/utils/requestError/requestError';

import type {TraceQueryResult} from './traceApi/useTrace';
import {TraceWaterfallState} from './traceWaterfallState';

const mockUseFeedbackForm = jest.fn();

jest.mock('sentry/utils/useFeedbackForm', () => ({
  get useFeedbackForm() {
    return mockUseFeedbackForm;
  },
}));

const mockUseTraceQueryParamsMock = jest.fn();

jest.mock('sentry/views/performance/traceDetails/useTraceQueryParams', () => ({
  get useTraceQueryParams() {
    return mockUseTraceQueryParamsMock;
  },
}));

function createTraceQuery(overrides: Partial<{timestamp: number | undefined}>) {
  return {
    start: undefined,
    end: undefined,
    statsPeriod: undefined,
    timestamp: undefined,
    ...overrides,
  };
}

function createTraceResult(partial: Partial<TraceQueryResult>) {
  return {failureCount: 0, ...partial} as TraceQueryResult;
}

function createRequestError(status: number, detail?: string) {
  const error = new RequestError('GET', '/trace/', new Error('Failed to load trace'));
  error.status = status;
  error.responseJSON = {detail};
  return error;
}

describe('TraceWaterfallState', () => {
  beforeEach(() => {
    jest.clearAllMocks();
    mockUseFeedbackForm.mockReturnValue(jest.fn());
    mockUseTraceQueryParamsMock.mockReturnValue(createTraceQuery({}));
  });

  describe('Loading', () => {
    it('shows assembling message when the trace has no failures', () => {
      const trace = createTraceResult({failureCount: 0});

      render(<TraceWaterfallState.Loading trace={trace} />);

      expect(screen.getByText('Assembling the trace')).toBeInTheDocument();
    });

    it('shows retry message when the trace has failures', () => {
      const trace = createTraceResult({failureCount: 1});

      render(<TraceWaterfallState.Loading trace={trace} />);

      expect(
        screen.getByText('Failed to load the trace, trying again')
      ).toBeInTheDocument();
    });
  });

  describe('Error', () => {
    it.each([400, 500])(
      'shows invalid-request copy when the error status is %s',
      status => {
        const trace = createTraceResult({error: createRequestError(status)});

        render(<TraceWaterfallState.Error trace={trace} />);

        expect(screen.getByText(/The request was invalid/i)).toBeInTheDocument();
      }
    );

    it.each([
      [100_000, '100K'],
      [244_121, '244K'],
    ])(
      'shows too-many-spans copy when the error status is 500 and the trace has %s spans',
      (spansCount, formatted) => {
        const trace = createTraceResult({error: createRequestError(500)});

        render(<TraceWaterfallState.Error trace={trace} spansCount={spansCount} />);

        expect(
          screen.getByText(
            `This trace has ${formatted} spans, which is likely too many to load in time.`,
            {exact: false}
          )
        ).toBeInTheDocument();
        expect(screen.queryByText(/The request was invalid/i)).not.toBeInTheDocument();
      }
    );

    it('shows too-many-spans copy when the error status is 504 and the trace is large', () => {
      const trace = createTraceResult({error: createRequestError(504)});

      render(<TraceWaterfallState.Error trace={trace} spansCount={244_121} />);

      expect(screen.getByText(/too many to load in time/i)).toBeInTheDocument();
      expect(screen.queryByText(/Query timed out/i)).not.toBeInTheDocument();
    });

    it('shows too-many-spans copy when a large trace query times out with a 400', () => {
      const trace = createTraceResult({
        error: createRequestError(
          400,
          '\nQuery timeout. Please try again. If the problem persists try a smaller date range or fewer projects.\n'
        ),
      });

      render(<TraceWaterfallState.Error trace={trace} spansCount={244_121} />);

      expect(screen.getByText(/too many to load in time/i)).toBeInTheDocument();
    });

    it('shows invalid-request copy when the error status is 500 and the trace is small', () => {
      const trace = createTraceResult({error: createRequestError(500)});

      render(<TraceWaterfallState.Error trace={trace} spansCount={99_999} />);

      expect(screen.getByText(/The request was invalid/i)).toBeInTheDocument();
    });

    it('shows invalid-request copy when a large trace fails with a 400 that is not a timeout', () => {
      const trace = createTraceResult({
        error: createRequestError(400, 'eventId: abc needs to be a valid uuid'),
      });

      render(<TraceWaterfallState.Error trace={trace} spansCount={244_121} />);

      expect(screen.getByText(/The request was invalid/i)).toBeInTheDocument();
    });

    it('shows retention copy when the backend rejects the trace for retention', () => {
      const trace = createTraceResult({
        error: createRequestError(
          400,
          'Query dates our outside of retention, try again with a date within retention'
        ),
      });

      render(<TraceWaterfallState.Error trace={trace} />);

      expect(screen.getByText(/data retention period/i)).toBeInTheDocument();
      expect(screen.queryByText(/The request was invalid/i)).not.toBeInTheDocument();
    });

    it('shows invalid-request copy when a 400 is not about retention', () => {
      const trace = createTraceResult({
        error: createRequestError(400, 'eventId: abc needs to be a valid uuid'),
      });

      render(<TraceWaterfallState.Error trace={trace} />);

      expect(screen.getByText(/The request was invalid/i)).toBeInTheDocument();
      expect(screen.queryByText(/data retention period/i)).not.toBeInTheDocument();
    });

    it('shows not-found copy when the error status is 404', () => {
      const trace = createTraceResult({error: createRequestError(404)});

      render(<TraceWaterfallState.Error trace={trace} />);

      expect(screen.getByText(/Couldn't find this trace/i)).toBeInTheDocument();
    });

    it.each([429, 504])('shows timeout copy when the error status is %s', status => {
      const trace = createTraceResult({error: createRequestError(status)});

      render(<TraceWaterfallState.Error trace={trace} />);

      expect(screen.getByText(/Query timed out/i)).toBeInTheDocument();
    });

    it('shows generic copy when the error status is not handled specially', () => {
      const trace = createTraceResult({error: createRequestError(418)});

      render(<TraceWaterfallState.Error trace={trace} />);

      expect(screen.getByText('Woof, we failed to load your trace')).toBeInTheDocument();
      expect(screen.getByText(/Seeing this often/i)).toBeInTheDocument();
    });

    it('uses a mailto feedback link when the feedback form is unavailable', () => {
      mockUseFeedbackForm.mockReturnValue(null);
      const trace = createTraceResult({error: createRequestError(418)});

      render(<TraceWaterfallState.Error trace={trace} />);

      expect(screen.getByRole('link', {name: 'Send us feedback'})).toHaveAttribute(
        'href',
        'mailto:support@sentry.io?subject=Trace%20fails%20to%20load'
      );
    });

    it('uses an in-app feedback link when the feedback form is available', () => {
      mockUseFeedbackForm.mockReturnValue(jest.fn());
      const trace = createTraceResult({error: createRequestError(418)});

      render(<TraceWaterfallState.Error trace={trace} />);

      expect(screen.getByRole('link', {name: 'Send us feedback'})).toHaveAttribute(
        'href',
        '#'
      );
    });
  });

  describe('Empty', () => {
    beforeEach(() => {
      jest.useFakeTimers();
    });

    afterEach(() => {
      jest.useRealTimers();
    });

    it('shows processing message when the trace timestamp is within the last ten minutes', () => {
      const timestamp = Math.floor((Date.now() - 5 * 60 * 1000) / 1000);
      mockUseTraceQueryParamsMock.mockReturnValue(createTraceQuery({timestamp}));

      render(<TraceWaterfallState.Empty />);

      expect(screen.getByText(/still processing this trace/i)).toBeInTheDocument();
    });

    it('shows no-spans message when the trace timestamp is older than ten minutes', () => {
      const timestamp = Math.floor((Date.now() - 11 * 60 * 1000) / 1000);
      mockUseTraceQueryParamsMock.mockReturnValue(createTraceQuery({timestamp}));

      render(<TraceWaterfallState.Empty />);

      expect(screen.getByText(/may not have been sampled/i)).toBeInTheDocument();
      expect(screen.queryByText(/Logs or Application Metrics/i)).not.toBeInTheDocument();
    });

    it('shows no-spans message when there is no timestamp', () => {
      mockUseTraceQueryParamsMock.mockReturnValue(
        createTraceQuery({timestamp: undefined})
      );

      render(<TraceWaterfallState.Empty />);

      expect(screen.getByText(/may not have been sampled/i)).toBeInTheDocument();
    });

    it('explains Logs and Application Metrics sampling on the trace page', () => {
      mockUseTraceQueryParamsMock.mockReturnValue(
        createTraceQuery({timestamp: undefined})
      );

      render(<TraceWaterfallState.Empty showCrossEventHelp />);

      expect(screen.getByText(/Logs or Application Metrics/i)).toBeInTheDocument();
    });
  });
});

import fetchMock from 'jest-fetch-mock';

import {openInPerfetto} from './openInPerfetto';

const PERFETTO_ORIGIN = 'https://ui.perfetto.dev';
const TRACE = {fileName: 'trace.perfetto', url: '/api/0/trace/?download=1'};

function makePerfettoWindow() {
  return {closed: false, close: jest.fn(), postMessage: jest.fn()};
}

function sendMessage(source: unknown, {data = 'PONG', origin = PERFETTO_ORIGIN} = {}) {
  const event = new MessageEvent('message', {data, origin});
  Object.defineProperty(event, 'source', {value: source});
  window.dispatchEvent(event);
}

describe('openInPerfetto', () => {
  let perfettoWindow: ReturnType<typeof makePerfettoWindow>;
  let openSpy: jest.SpyInstance;

  function getSentTraces() {
    return perfettoWindow.postMessage.mock.calls.filter(([data]) => data !== 'PING');
  }

  function getFetchSignal() {
    return fetchMock.mock.calls[0]![1]!.signal!;
  }

  beforeEach(() => {
    jest.useFakeTimers();
    perfettoWindow = makePerfettoWindow();
    openSpy = jest
      .spyOn(window, 'open')
      .mockReturnValue(perfettoWindow as unknown as Window);
    fetchMock.mockImplementation(() =>
      Promise.resolve(fetchMock.Response(new Uint8Array([1, 2, 3])))
    );
  });

  afterEach(() => {
    try {
      jest.runOnlyPendingTimers();
    } finally {
      jest.useRealTimers();
      fetchMock.resetMocks();
      openSpy.mockRestore();
    }
  });

  it('sends the trace once Perfetto is ready', async () => {
    const result = openInPerfetto(TRACE);
    expect(openSpy).toHaveBeenCalledWith(PERFETTO_ORIGIN, '_blank');
    expect(perfettoWindow.postMessage).toHaveBeenCalledWith('PING', PERFETTO_ORIGIN);

    await jest.advanceTimersByTimeAsync(1000);
    expect(perfettoWindow.postMessage.mock.calls.length).toBeGreaterThan(2);
    expect(getSentTraces()).toHaveLength(0);

    sendMessage(perfettoWindow);
    await expect(result).resolves.toBe('opened');

    const [[message, origin, transfer]] = getSentTraces() as [[any, string, unknown[]]];
    expect(message).toEqual({
      perfetto: {
        buffer: expect.anything(),
        title: 'trace.perfetto',
        fileName: 'trace.perfetto',
        downloadable: true,
        shareable: false,
      },
    });
    expect([...new Uint8Array(message.perfetto.buffer)]).toEqual([1, 2, 3]);
    expect(origin).toBe(PERFETTO_ORIGIN);
    expect(transfer).toEqual([message.perfetto.buffer]);
    expect(perfettoWindow.close).not.toHaveBeenCalled();
    expect(fetchMock).toHaveBeenCalledWith(
      TRACE.url,
      expect.objectContaining({credentials: 'include'})
    );
  });

  it('waits for a download that is slower than the handshake timeout', async () => {
    fetchMock.mockImplementation(
      () =>
        new Promise(resolve =>
          setTimeout(() => resolve(fetchMock.Response(new Uint8Array([1]))), 60_000)
        )
    );

    const result = openInPerfetto(TRACE);
    sendMessage(perfettoWindow);
    await jest.advanceTimersByTimeAsync(60_000);

    await expect(result).resolves.toBe('opened');
    expect(getSentTraces()).toHaveLength(1);
  });

  it('sends the trace one time when Perfetto answers more than once', async () => {
    const result = openInPerfetto(TRACE);
    sendMessage(perfettoWindow);
    sendMessage(perfettoWindow);

    await expect(result).resolves.toBe('opened');
    expect(getSentTraces()).toHaveLength(1);
  });

  it('stops the handshake after it sends the trace', async () => {
    const listenerSpy = jest.spyOn(window, 'addEventListener');
    const result = openInPerfetto(TRACE);
    sendMessage(perfettoWindow);
    await result;
    const messageCount = perfettoWindow.postMessage.mock.calls.length;
    const listenerOptions = listenerSpy.mock.calls.find(
      ([type]) => type === 'message'
    )![2] as AddEventListenerOptions;
    listenerSpy.mockRestore();

    expect(listenerOptions.signal!.aborted).toBe(true);
    await jest.advanceTimersByTimeAsync(1000);

    expect(perfettoWindow.postMessage).toHaveBeenCalledTimes(messageCount);
    expect(jest.getTimerCount()).toBe(0);
  });

  it('ignores messages from other origins and windows', async () => {
    const result = openInPerfetto(TRACE);
    sendMessage(perfettoWindow, {origin: 'https://example.com'});
    sendMessage(window);
    sendMessage(perfettoWindow, {data: 'OTHER'});
    await jest.advanceTimersByTimeAsync(1000);
    expect(getSentTraces()).toHaveLength(0);

    sendMessage(perfettoWindow);
    await expect(result).resolves.toBe('opened');
  });

  it('does not download the trace when the popup is blocked', async () => {
    openSpy.mockReturnValue(null);

    await expect(openInPerfetto(TRACE)).resolves.toBe('blocked');
    expect(fetchMock).not.toHaveBeenCalled();
  });

  it('aborts the download when the user closes the tab', async () => {
    fetchMock.mockImplementation(() => new Promise(() => {}));

    const result = openInPerfetto(TRACE);
    sendMessage(perfettoWindow);
    perfettoWindow.closed = true;
    await jest.advanceTimersByTimeAsync(1000);

    await expect(result).resolves.toBe('closed');
    expect(jest.getTimerCount()).toBe(0);
    expect(getFetchSignal().aborted).toBe(true);
    expect(getSentTraces()).toHaveLength(0);
  });

  it('does not reject when the download fails after the user closes the tab', async () => {
    fetchMock.mockImplementation(() => {
      perfettoWindow.closed = true;
      return Promise.reject(new Error('Network error'));
    });

    await expect(openInPerfetto(TRACE)).resolves.toBe('closed');
  });

  it('closes the tab and rejects when the download fails', async () => {
    fetchMock.mockImplementation(() =>
      Promise.resolve(fetchMock.Response('', {status: 404}))
    );

    await expect(openInPerfetto(TRACE)).rejects.toMatchObject({status: 404});
    expect(jest.getTimerCount()).toBe(0);
    expect(perfettoWindow.close).toHaveBeenCalled();
  });

  it('closes the tab and rejects when the trace is empty', async () => {
    fetchMock.mockImplementation(() =>
      Promise.resolve(fetchMock.Response(new Uint8Array()))
    );

    await expect(openInPerfetto(TRACE)).rejects.toThrow('Trace is empty');
    expect(perfettoWindow.close).toHaveBeenCalled();
  });

  it('closes the tab and rejects when Perfetto does not answer', async () => {
    const result = openInPerfetto(TRACE);
    await Promise.all([
      expect(result).rejects.toThrow('Perfetto did not respond'),
      jest.advanceTimersByTimeAsync(30_000),
    ]);

    expect(jest.getTimerCount()).toBe(0);
    expect(perfettoWindow.close).toHaveBeenCalled();
    expect(getFetchSignal().aborted).toBe(true);
    expect(getSentTraces()).toHaveLength(0);
  });
});

import {ReplayRecordFixture} from 'sentry-fixture/replayRecord';

import {render, screen} from 'sentry-test/reactTestingLibrary';

import {Provider as ReplayContextProvider} from 'sentry/components/replays/replayContext';
import {ReplayReaderProvider} from 'sentry/utils/replays/playback/providers/replayReaderProvider';
import {ReplayReader} from 'sentry/utils/replays/replayReader';
import {NetworkList} from 'sentry/views/explore/replays/detail/network';

function makeFlutterReplay({isVideoReplay}: {isVideoReplay: boolean}) {
  const replay = ReplayReader.factory({
    replayRecord: ReplayRecordFixture({
      sdk: {name: 'sentry.dart.flutter', version: '9.6.0'},
    }),
    errors: [],
    fetching: false,
    attachments: [],
  })!;
  jest.spyOn(replay, 'isVideoReplay').mockReturnValue(isVideoReplay);
  return replay;
}

function renderNetworkList(replay: ReplayReader) {
  return render(
    <ReplayReaderProvider replay={replay}>
      <ReplayContextProvider analyticsContext="" isFetching={false} replay={replay}>
        <NetworkList />
      </ReplayContextProvider>
    </ReplayReaderProvider>
  );
}

describe('NetworkList', () => {
  it('suggests the Dart HTTP integrations for Flutter mobile replays with no requests', async () => {
    renderNetworkList(makeFlutterReplay({isVideoReplay: true}));

    expect(await screen.findByText(/Make sure you are using either/)).toBeInTheDocument();
  });

  it('does not suggest the Dart HTTP integrations for Flutter web replays', async () => {
    renderNetworkList(makeFlutterReplay({isVideoReplay: false}));

    expect(await screen.findByText('No network requests recorded')).toBeInTheDocument();
    expect(screen.queryByText(/Make sure you are using either/)).not.toBeInTheDocument();
  });
});

import {ReplayRecordFixture} from 'sentry-fixture/replayRecord';

import {render, screen} from 'sentry-test/reactTestingLibrary';

import {Provider as ReplayContextProvider} from 'sentry/components/replays/replayContext';
import {ReplayReaderProvider} from 'sentry/utils/replays/playback/providers/replayReaderProvider';
import {ReplayReader} from 'sentry/utils/replays/replayReader';
import {TagPanel} from 'sentry/views/explore/replays/detail/tagPanel';

const mockReplay = ReplayReader.factory({
  replayRecord: ReplayRecordFixture({
    browser: {name: 'Chrome', version: '110.0.0'},
    tags: {foo: ['bar', 'baz'], my_custom_tag: ['a wordy value']},
  }),
  errors: [],
  fetching: false,
  attachments: [],
});

function ExampleTagPanel({replay}: {replay: ReplayReader | null}) {
  return (
    <ReplayReaderProvider replay={replay}>
      <ReplayContextProvider analyticsContext="" isFetching={false} replay={replay}>
        <TagPanel />
      </ReplayContextProvider>
    </ReplayReaderProvider>
  );
}

describe('TagPanel', () => {
  it("should show a placeholder if there's no replay record", () => {
    render(<ExampleTagPanel replay={null} />);

    expect(screen.getByTestId('replay-tags-loading-placeholder')).toBeInTheDocument();
  });

  it('should snapshot empty state', () => {
    render(<ExampleTagPanel replay={null} />);
  });

  it('should show the tags correctly inside ReplayTagsTableRow component with single item array', () => {
    render(<ExampleTagPanel replay={mockReplay} />);

    expect(screen.getByText('browser.name')).toBeInTheDocument();
    expect(screen.getByText('Chrome')).toBeInTheDocument();
  });

  it('should show the tags correctly inside ReplayTagsTableRow component with multiple items array', () => {
    render(<ExampleTagPanel replay={mockReplay} />);

    expect(screen.getByText('foo')).toBeInTheDocument();
    expect(screen.getByText('bar')).toBeInTheDocument();
    expect(screen.getByText('baz')).toBeInTheDocument();
  });

  it('should link known tags to their proper field names and a valid search query', () => {
    render(<ExampleTagPanel replay={mockReplay} />);

    expect(screen.getByText('bar').closest('a')).toHaveAttribute(
      'href',
      '/organizations/org-slug/explore/replays/?project=6273278&query=foo%3A%22bar%22'
    );
    expect(screen.getByText('baz').closest('a')).toHaveAttribute(
      'href',
      '/organizations/org-slug/explore/replays/?project=6273278&query=foo%3A%22baz%22'
    );
  });

  it('should link user-submitted tags to a valid search query', () => {
    render(<ExampleTagPanel replay={mockReplay} />);

    expect(screen.getByText('a wordy value').closest('a')).toHaveAttribute(
      'href',
      '/organizations/org-slug/explore/replays/?project=6273278&query=my_custom_tag%3A%22a%20wordy%20value%22'
    );
  });

  it('should snapshot state with tags', () => {
    render(<ExampleTagPanel replay={mockReplay} />);
  });

  it('should show not found message when no tags are found', () => {
    mockReplay!.getReplay = jest.fn().mockReturnValue({tags: {}});

    render(<ExampleTagPanel replay={mockReplay} />);

    expect(screen.getByText('No tags for this replay were found.')).toBeInTheDocument();
  });
});

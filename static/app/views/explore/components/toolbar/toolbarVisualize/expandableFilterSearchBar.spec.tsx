import {act, render, screen, userEvent} from 'sentry-test/reactTestingLibrary';

import {SearchQueryBuilder} from 'sentry/components/searchQueryBuilder';

import {ExpandableFilterSearchBar} from './expandableFilterSearchBar';

const LINE_HEIGHT = 28;

/**
 * jsdom has no layout, so place each row on the line named by its `data-line`. The
 * field and everything else sit at the top of the page.
 */
function mockLines() {
  jest.spyOn(Element.prototype, 'getBoundingClientRect').mockImplementation(function (
    this: Element
  ) {
    const top = Number(this.getAttribute('data-line') ?? 0) * LINE_HEIGHT;
    return {top, bottom: top + 24, left: 0, right: 0, width: 0, height: 24} as DOMRect;
  });
}

/** Blur waits a frame for focus to settle before it collapses the field. */
async function flushAnimationFrame() {
  await act(async () => {
    await new Promise(resolve => requestAnimationFrame(resolve));
  });
}

function SearchBarStub() {
  return (
    <ExpandableFilterSearchBar>
      <div data-test-id="search-query-builder">
        <div role="grid">
          <div role="row" data-line={0}>
            span.op:db
          </div>
          <div role="row" data-line={1}>
            environment:production
          </div>
          <div role="row" data-line={1}>
            release:frontend@1.0.0
          </div>
          <div role="row" data-line={1}>
            <input data-test-id="query-builder-input" />
          </div>
        </div>
      </div>
    </ExpandableFilterSearchBar>
  );
}

function isOpen(element: HTMLElement) {
  return Boolean(element.closest('[data-open]'));
}

describe('ExpandableFilterSearchBar', () => {
  afterEach(() => {
    jest.restoreAllMocks();
  });

  it('counts the tokens below the first line while collapsed', () => {
    mockLines();
    render(<SearchBarStub />);

    // The empty free text row is not a token the user added.
    expect(screen.getByTestId('hidden-token-count')).toHaveTextContent('+2');
  });

  it('counts a function token once, not once per argument', () => {
    mockLines();
    render(
      <ExpandableFilterSearchBar>
        <div data-test-id="arithmetic-builder">
          <div role="grid">
            <div role="row" data-line={0}>
              count()
            </div>
            <div role="row" data-line={1}>
              avg_if(
              <div role="grid">
                <div role="row" data-line={1}>
                  span.duration
                </div>
                <div role="row" data-line={1}>
                  span.op
                </div>
              </div>
              )
            </div>
          </div>
        </div>
      </ExpandableFilterSearchBar>
    );

    expect(screen.getByTestId('hidden-token-count')).toHaveTextContent('+1');
  });

  it('hides the count while focused and shows it again after blur', async () => {
    mockLines();
    render(<SearchBarStub />);

    const input = screen.getByTestId('query-builder-input');
    await userEvent.click(input);
    expect(isOpen(input)).toBe(true);
    expect(screen.queryByTestId('hidden-token-count')).not.toBeInTheDocument();

    await userEvent.click(document.body);
    await flushAnimationFrame();
    expect(isOpen(input)).toBe(false);
    expect(screen.getByTestId('hidden-token-count')).toHaveTextContent('+2');
  });

  it('opens the field at the end of the query when the count is clicked', async () => {
    mockLines();
    render(<SearchBarStub />);

    await userEvent.click(screen.getByRole('button', {name: 'Show 2 more filters'}));

    const input = screen.getByTestId('query-builder-input');
    expect(input).toHaveFocus();
    expect(isOpen(input)).toBe(true);
    expect(screen.queryByTestId('hidden-token-count')).not.toBeInTheDocument();
  });

  it('stays open after Enter so the next filter can be typed', async () => {
    render(<SearchBarStub />);

    const input = screen.getByTestId('query-builder-input');
    await userEvent.click(input);
    await userEvent.keyboard('{Enter}');
    await flushAnimationFrame();

    expect(input).toHaveFocus();
    expect(isOpen(input)).toBe(true);
  });

  it.each([
    [1000, '460px'],
    [300, '284px'],
  ])(
    'sizes the suggestions to the filter key menu width within a %ipx page',
    async (pageWidth, menuWidth) => {
      jest.spyOn(Element.prototype, 'clientWidth', 'get').mockReturnValue(pageWidth);
      render(<SearchBarStub />);

      const input = screen.getByTestId('query-builder-input');
      await userEvent.click(input);

      expect(
        input
          .closest<HTMLElement>('[data-open]')!
          .style.getPropertyValue('--series-filter-menu-width')
      ).toBe(menuWidth);
    }
  );

  it('edits the clicked filter on the first click', async () => {
    render(
      <ExpandableFilterSearchBar>
        <SearchQueryBuilder
          initialQuery="span.op:db browser.name:Chrome"
          menuPresentation="panel"
          searchSource="explore-conditional-aggregate"
          getTagValues={() => Promise.resolve([])}
          filterKeys={{
            'span.op': {key: 'span.op', name: 'span.op'},
            'browser.name': {
              key: 'browser.name',
              name: 'browser.name',
              predefined: true,
              values: ['Chrome', 'Firefox'],
            },
          }}
        />
      </ExpandableFilterSearchBar>
    );

    await userEvent.click(screen.getByLabelText('Edit value for filter: browser.name'));

    expect(
      await screen.findByRole('combobox', {name: 'Edit filter value'})
    ).toHaveFocus();
  });

  it('opens a clipped value below its key and edits a value that fits in place', async () => {
    const shortFilter = 'span.op:db';
    const longFilter = 'span.description:*api/0/organizations/sentry/issues/details*';
    render(
      <ExpandableFilterSearchBar>
        <SearchQueryBuilder
          initialQuery={`${shortFilter} ${longFilter}`}
          menuPresentation="panel"
          searchSource="explore-conditional-aggregate"
          getTagValues={() => Promise.resolve([])}
          filterKeys={{
            'span.op': {key: 'span.op', name: 'span.op'},
            'span.description': {key: 'span.description', name: 'span.description'},
          }}
        />
      </ExpandableFilterSearchBar>
    );

    await userEvent.click(screen.getByLabelText('Edit value for filter: span.op'));
    expect(screen.getByRole('row', {name: shortFilter})).not.toHaveAttribute(
      'data-expanded-value'
    );

    await userEvent.click(
      screen.getByLabelText('Edit value for filter: span.description')
    );
    expect(screen.getByRole('row', {name: longFilter})).toHaveAttribute(
      'data-expanded-value'
    );
    expect(
      await screen.findByRole('combobox', {name: 'Edit filter value'})
    ).toHaveFocus();
  });
});

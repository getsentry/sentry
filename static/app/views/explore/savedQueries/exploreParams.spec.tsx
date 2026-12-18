import {render, screen} from 'sentry-test/reactTestingLibrary';
import {textWithMarkupMatcher} from 'sentry-test/utils';

import * as useDimensions from '@sentry/scraps/useDimensions';

import {ExploreParams} from './exploreParams';

describe('ExploreParams', () => {
  it('should render', () => {
    jest
      .spyOn(useDimensions, 'useDimensions')
      .mockReturnValue({ref: jest.fn(), width: 900, height: 100});
    render(<ExploreParams query="test" visualizes={[]} groupBys={[]} />);
    expect(screen.getByText('test')).toBeInTheDocument();
  });

  it('should render overflow indicator when dimensions are small', () => {
    jest
      .spyOn(useDimensions, 'useDimensions')
      .mockReturnValue({ref: jest.fn(), width: 36, height: 100});
    render(<ExploreParams query="test" visualizes={[]} groupBys={[]} />);
    expect(screen.getByText('+1')).toBeInTheDocument();
  });

  it('should render regex filters as matches regex when regex operators are allowed', async () => {
    jest
      .spyOn(useDimensions, 'useDimensions')
      .mockReturnValue({ref: jest.fn(), width: 900, height: 100});
    render(
      <ExploreParams
        allowRegexOperators
        query="message://foo//"
        visualizes={[]}
        groupBys={[]}
      />
    );
    expect(
      await screen.findByText(textWithMarkupMatcher('message matches regex /foo/'))
    ).toBeInTheDocument();
  });

  it('should render regex filters as plain values when regex operators are not allowed', () => {
    jest
      .spyOn(useDimensions, 'useDimensions')
      .mockReturnValue({ref: jest.fn(), width: 900, height: 100});
    render(<ExploreParams query="message://foo//" visualizes={[]} groupBys={[]} />);
    expect(
      screen.getByText(textWithMarkupMatcher('message is //foo//'))
    ).toBeInTheDocument();
  });

  it('should render cross-attribute filters as filters when cross-attribute search is allowed', async () => {
    jest
      .spyOn(useDimensions, 'useDimensions')
      .mockReturnValue({ref: jest.fn(), width: 900, height: 100});
    render(
      <ExploreParams
        allowCrossAttribute
        query='*:"*foo bar*"'
        visualizes={[]}
        groupBys={[]}
      />
    );
    expect(
      await screen.findByText(textWithMarkupMatcher('* is *foo bar*'))
    ).toBeInTheDocument();
  });

  it('should render cross-attribute filters as plain text when cross-attribute search is not allowed', () => {
    jest
      .spyOn(useDimensions, 'useDimensions')
      .mockReturnValue({ref: jest.fn(), width: 900, height: 100});
    render(<ExploreParams query="*:*foo*" visualizes={[]} groupBys={[]} />);
    expect(screen.getByText('*:*foo*')).toBeInTheDocument();
  });

  it('should render the errors only filter', () => {
    jest
      .spyOn(useDimensions, 'useDimensions')
      .mockReturnValue({ref: jest.fn(), width: 900, height: 100});
    render(<ExploreParams query="" visualizes={[]} groupBys={[]} errorsOnly />);
    expect(screen.getByText('Errors only')).toBeInTheDocument();
  });
});

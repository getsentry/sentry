import {render, screen} from 'sentry-test/reactTestingLibrary';

import {BaseChart} from './baseChart';

jest.mock('echarts-for-react/lib/core', () => {
  // We need to do this because `jest.mock` gets hoisted before imports and `React` is not
  // guaranteed to be in scope
  const ReactActual = require('react');

  // We need a class component here because `BaseChart` passes `ref` which will
  // error if we return a stateless/functional component
  return class extends ReactActual.Component {
    render() {
      // ReactEchartsCore accepts a style prop that determines height
      return <div style={{...this.props.style, background: 'green'}}>echarts mock</div>;
    }
  };
});

function TestContainer({children}: {children: React.ReactNode}) {
  return (
    <div style={{height: '500px', background: 'yellow', padding: '20px'}}>{children}</div>
  );
}

describe('BaseChart', () => {
  it('can scale to full parent height when given autoHeightResize', async () => {
    render(
      <TestContainer>
        <BaseChart autoHeightResize />
      </TestContainer>
    );

    expect(await screen.findByText('echarts mock')).toBeInTheDocument();
  });

  it('renders with default height when autoHeightResize not provided', async () => {
    render(
      <TestContainer>
        <BaseChart />
      </TestContainer>
    );

    expect(await screen.findByText('echarts mock')).toBeInTheDocument();
  });
});

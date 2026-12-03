import {useState} from 'react';
import {OrganizationFixture} from 'sentry-fixture/organization';

import {render, screen, userEvent, within} from 'sentry-test/reactTestingLibrary';

import {trackAnalytics} from 'sentry/utils/analytics';
import {TraceItemDataset} from 'sentry/views/explore/types';

import {
  AddTransformationButton,
  VisualizeTransformationRows,
} from './visualizeTransformations';

jest.mock('sentry/utils/analytics');

function Example({initial = []}: {initial?: string[]}) {
  const [transformations, setTransformations] = useState<readonly string[]>(initial);
  return (
    <div>
      <VisualizeTransformationRows
        traceItemDataset={TraceItemDataset.SPANS}
        transformations={transformations}
        onChange={setTransformations}
        layout="inline"
      />
      <AddTransformationButton
        traceItemDataset={TraceItemDataset.SPANS}
        transformations={transformations}
        onChange={setTransformations}
      />
      <output>{JSON.stringify(transformations)}</output>
    </div>
  );
}

describe('VisualizeTransformations', () => {
  const organization = OrganizationFixture({
    features: ['explore-interpolation-and-smoothing'],
  });

  it('explains the transformation types before adding one', async () => {
    render(<Example />, {organization});

    await userEvent.click(screen.getByRole('button', {name: 'Add Transformation'}));

    expect(screen.getByRole('option', {name: 'Fill'})).toHaveAccessibleDescription(
      /fill gaps in the chart/i
    );
    expect(screen.getByRole('option', {name: 'Smooth'})).toHaveAccessibleDescription(
      /average chart values over time/i
    );
  });

  it('explains the selected method and its settings', async () => {
    render(<Example initial={['smooth(ema,4,0.75)']} />, {organization});

    await userEvent.hover(screen.getByRole('button', {name: 'Smoothing method'}));
    expect(
      await screen.findByText(/blends each new value with the previous average/i)
    ).toBeVisible();
    await userEvent.unhover(screen.getByRole('button', {name: 'Smoothing method'}));

    const [windowTip, weightTip] = screen.getAllByRole('img', {name: 'More information'});
    await userEvent.hover(windowTip!);
    expect(
      await screen.findByText(/applies when smoothing weight is auto/i)
    ).toBeVisible();
    await userEvent.unhover(windowTip!);

    await userEvent.hover(weightTip!);
    expect(
      await screen.findByText(/auto uses window size to set the weight/i)
    ).toBeVisible();
  });

  it('reports Explore as the analytics source by default', async () => {
    render(<Example />, {organization});

    await userEvent.click(screen.getByRole('button', {name: 'Add Transformation'}));
    await userEvent.click(screen.getByRole('option', {name: 'Fill'}));

    expect(trackAnalytics).toHaveBeenCalledWith(
      'explore.visualize.transformation.added',
      expect.objectContaining({source: 'explore', transformation_type: 'fill'})
    );
  });

  it('swaps through either type select without changing settings', async () => {
    render(<Example initial={['fill(linear)', 'smooth(ema, 4, 0.75)']} />, {
      organization,
    });

    const firstRow = screen.getByRole('group', {name: 'Transformation 1'});
    await userEvent.click(
      within(firstRow).getByRole('button', {name: 'Transformation type'})
    );
    await userEvent.click(screen.getByRole('option', {name: 'Smooth'}));
    expect(screen.getByRole('status')).toHaveTextContent(
      '["smooth(ema, 4, 0.75)","fill(linear)"]'
    );

    const secondRow = screen.getByRole('group', {name: 'Transformation 2'});
    await userEvent.click(
      within(secondRow).getByRole('button', {name: 'Transformation type'})
    );
    await userEvent.click(screen.getByRole('option', {name: 'Smooth'}));
    expect(screen.getByRole('status')).toHaveTextContent(
      '["fill(linear)","smooth(ema, 4, 0.75)"]'
    );
  });

  it.each([
    {initial: 'fill(linear)', type: 'Smooth', result: 'smooth(sma,3)'},
    {initial: 'smooth(sma,4)', type: 'Fill', result: 'fill(zero)'},
  ])('replaces a lone transformation with $type', async ({initial, type, result}) => {
    render(<Example initial={[initial]} />, {organization});
    await userEvent.click(screen.getByRole('button', {name: 'Transformation type'}));
    await userEvent.click(screen.getByRole('option', {name: type}));
    expect(screen.getByRole('status')).toHaveTextContent(JSON.stringify([result]));
  });

  it.each([
    {
      initial: 'fill(zero)',
      existing: 'Fill',
      available: 'Smooth',
      added: 'smooth(sma,3)',
    },
    {
      initial: 'smooth(sma,3)',
      existing: 'Smooth',
      available: 'Fill',
      added: 'fill(zero)',
    },
  ])(
    'allows one $existing and one $available',
    async ({initial, existing, available, added}) => {
      render(<Example initial={[initial]} />, {organization});
      await userEvent.click(screen.getByRole('button', {name: 'Add Transformation'}));
      expect(screen.getByRole('option', {name: existing})).toHaveAttribute(
        'aria-disabled',
        'true'
      );
      await userEvent.click(screen.getByRole('option', {name: available}));
      expect(screen.getByRole('button', {name: 'Add Transformation'})).toBeDisabled();

      const firstRow = screen.getByRole('group', {name: 'Transformation 1'});
      await userEvent.click(
        within(firstRow).getByRole('button', {name: 'Remove transformation'})
      );
      await userEvent.click(screen.getByRole('button', {name: 'Add Transformation'}));
      await userEvent.click(screen.getByRole('option', {name: existing}));
      expect(screen.getByRole('status')).toHaveTextContent(
        JSON.stringify([added, initial])
      );
    }
  );

  it('counts unsupported settings toward function uniqueness', async () => {
    render(<Example initial={['smooth(sma,20)']} />, {organization});
    await userEvent.click(screen.getByRole('button', {name: 'Add Transformation'}));
    expect(screen.getByRole('option', {name: 'Smooth'})).toHaveAttribute(
      'aria-disabled',
      'true'
    );
    await userEvent.click(screen.getByRole('option', {name: 'Fill'}));
    expect(screen.getByRole('status')).toHaveTextContent(
      '["smooth(sma,20)","fill(zero)"]'
    );
  });

  it('configures Fill and smoothing settings independently', async () => {
    render(<Example />, {organization});
    await userEvent.click(screen.getByRole('button', {name: 'Add Transformation'}));
    await userEvent.click(screen.getByRole('option', {name: 'Fill'}));
    await userEvent.click(screen.getByRole('button', {name: 'Fill method'}));
    await userEvent.click(screen.getByRole('option', {name: 'LOCF'}));
    await userEvent.click(screen.getByRole('button', {name: 'Add Transformation'}));
    await userEvent.click(screen.getByRole('option', {name: 'Smooth'}));
    await userEvent.click(screen.getByRole('button', {name: 'Window Size'}));
    await userEvent.click(screen.getByRole('option', {name: '1'}));
    expect(screen.getByRole('status')).toHaveTextContent(
      '["fill(locf)","smooth(sma,1)"]'
    );

    await userEvent.click(screen.getByRole('button', {name: 'Smoothing method'}));
    await userEvent.click(screen.getByRole('option', {name: 'EMA'}));
    expect(screen.getByRole('status')).toHaveTextContent(
      '["fill(locf)","smooth(ema,1)"]'
    );
    await userEvent.click(screen.getByRole('button', {name: 'Smoothing Weight'}));
    await userEvent.click(screen.getByRole('option', {name: '75%'}));
    expect(screen.getByRole('status')).toHaveTextContent(
      '["fill(locf)","smooth(ema,1,0.75)"]'
    );
    const windowSize = screen.getByRole('button', {name: 'Window Size'});
    expect(windowSize).toHaveAttribute('aria-disabled', 'true');
    await userEvent.hover(windowSize);
    expect(
      await screen.findByText(/manual smoothing weight overrides window size/i)
    ).toHaveTextContent('Clear the weight to return to Auto.');
    await userEvent.click(windowSize);
    expect(windowSize).toHaveFocus();
    await userEvent.keyboard('{ArrowDown}');
    expect(windowSize).toHaveAttribute('aria-expanded', 'false');

    await userEvent.click(screen.getByRole('button', {name: 'Smoothing Weight'}));
    await userEvent.click(screen.getByRole('button', {name: 'Clear'}));
    expect(screen.getByRole('button', {name: 'Smoothing Weight'})).toHaveTextContent(
      'Auto'
    );
    expect(screen.getByRole('button', {name: 'Window Size'})).toHaveAttribute(
      'aria-disabled',
      'false'
    );
    expect(screen.getByRole('status')).toHaveTextContent(
      '["fill(locf)","smooth(ema,1)"]'
    );

    await userEvent.click(screen.getByRole('button', {name: 'Smoothing method'}));
    await userEvent.click(screen.getByRole('option', {name: 'SMA'}));
    expect(screen.getByRole('status')).toHaveTextContent(
      '["fill(locf)","smooth(sma,1)"]'
    );

    await userEvent.click(screen.getByRole('button', {name: 'Smoothing method'}));
    await userEvent.click(screen.getByRole('option', {name: 'ASAP'}));
    expect(screen.getByRole('button', {name: 'Max Window Size'})).toHaveTextContent(
      'Auto'
    );
    expect(
      screen.queryByRole('button', {name: 'Smoothing Weight'})
    ).not.toBeInTheDocument();
    await userEvent.click(screen.getByRole('button', {name: 'Max Window Size'}));
    await userEvent.click(screen.getByRole('option', {name: '7'}));
    expect(screen.getByRole('status')).toHaveTextContent(
      '["fill(locf)","smooth(asap,7)"]'
    );

    await userEvent.click(screen.getByRole('button', {name: 'Smoothing method'}));
    await userEvent.click(screen.getByRole('option', {name: 'SMA'}));
    expect(screen.getByRole('status')).toHaveTextContent(
      '["fill(locf)","smooth(sma,3)"]'
    );
  });

  it.each(['future(x)', 'smooth(sma,20)'])(
    'preserves %s and omitted EMA parameters while editing a sibling',
    async raw => {
      render(<Example initial={[raw, 'smooth(ema,5)']} />, {organization});
      await userEvent.click(screen.getByRole('button', {name: 'Window Size'}));
      await userEvent.click(screen.getByRole('option', {name: '6'}));
      expect(screen.getByRole('status')).toHaveTextContent(
        JSON.stringify([raw, 'smooth(ema,6)'])
      );
    }
  );

  it('allows setting an ASAP maximum and returning to Auto', async () => {
    render(<Example initial={['smooth(asap)']} />, {organization});
    expect(screen.getByRole('button', {name: 'Max Window Size'})).toHaveTextContent(
      'Auto'
    );
    await userEvent.click(screen.getByRole('button', {name: 'Max Window Size'}));
    await userEvent.click(screen.getByRole('option', {name: '3'}));
    expect(screen.getByRole('status')).toHaveTextContent('["smooth(asap,3)"]');

    await userEvent.click(screen.getByRole('button', {name: 'Max Window Size'}));
    await userEvent.click(screen.getByRole('button', {name: 'Clear'}));
    expect(screen.getByRole('status')).toHaveTextContent('["smooth(asap)"]');
  });
});

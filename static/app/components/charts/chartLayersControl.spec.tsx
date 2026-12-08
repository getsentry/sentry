import {render, screen, userEvent, within} from 'sentry-test/reactTestingLibrary';

import {ChartLayersControl, type ChartLayer} from './chartLayersControl';

const RELEASES: ChartLayer = {value: 'releases', label: 'Releases', selected: true};
const CONFIDENCE: ChartLayer = {
  value: 'confidence',
  label: 'Confidence',
  selected: false,
};

describe('ChartLayersControl', () => {
  it('reports the layer that was toggled', async () => {
    const onChange = jest.fn();
    render(<ChartLayersControl layers={[RELEASES, CONFIDENCE]} onChange={onChange} />);

    await userEvent.click(screen.getByRole('button', {name: 'Chart layers'}));
    await userEvent.click(screen.getByRole('option', {name: 'Releases'}));
    expect(onChange).toHaveBeenLastCalledWith('releases', false);

    await userEvent.click(screen.getByRole('option', {name: 'Confidence'}));
    expect(onChange).toHaveBeenLastCalledWith('confidence', true);
  });

  it('disables a layer and explains why', async () => {
    const onChange = jest.fn();
    render(
      <ChartLayersControl
        layers={[
          {
            ...CONFIDENCE,
            disabled: true,
            tooltip: 'No low-confidence data in this chart',
          },
        ]}
        onChange={onChange}
      />
    );

    await userEvent.click(screen.getByRole('button', {name: 'Chart layers'}));
    const option = screen.getByRole('option', {name: 'Confidence'});
    expect(option).toHaveAttribute('aria-disabled', 'true');

    await userEvent.hover(within(option).getByText('Confidence'));
    expect(
      await screen.findByText('No low-confidence data in this chart')
    ).toBeInTheDocument();

    await userEvent.click(option);
    expect(onChange).not.toHaveBeenCalled();
  });

  it('names the selected layer in the trigger, or shows a placeholder', () => {
    const {rerender} = render(
      <ChartLayersControl layers={[RELEASES, CONFIDENCE]} onChange={jest.fn()} />
    );
    expect(screen.getByRole('button', {name: 'Chart layers'})).toHaveTextContent(
      'Releases'
    );

    rerender(
      <ChartLayersControl
        layers={[{...RELEASES, selected: false}, CONFIDENCE]}
        onChange={jest.fn()}
      />
    );
    expect(screen.getByRole('button', {name: 'Chart layers'})).toHaveTextContent(
      'Layers'
    );
  });

  it('always shows "Layers" with the title trigger', () => {
    render(
      <ChartLayersControl
        triggerLabel="title"
        layers={[RELEASES, CONFIDENCE]}
        onChange={jest.fn()}
      />
    );

    expect(screen.getByRole('button', {name: 'Chart layers'})).toHaveTextContent(
      /^Layers$/
    );
  });

  it('shows only the icon with the icon trigger', () => {
    render(
      <ChartLayersControl
        triggerLabel="icon"
        layers={[RELEASES, CONFIDENCE]}
        onChange={jest.fn()}
      />
    );

    expect(screen.getByRole('button', {name: 'Chart layers'})).toHaveTextContent(/^$/);
  });
});

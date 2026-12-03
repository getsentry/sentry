import {SeerChatModelsFixture} from 'sentry-fixture/seerChatModels';

import {render, screen, userEvent, within} from 'sentry-test/reactTestingLibrary';

import {ChatModelPicker} from './chatModelPicker';

const SONNET_MEDIUM = {model: 'sonnet-5.5', reasoning_effort: 'medium'} as const;
const MODELS = SeerChatModelsFixture().models;

describe('ChatModelPicker', () => {
  it('shows the model and effort in one button', () => {
    render(
      <ChatModelPicker
        selection={{model: 'opus-5.5', reasoning_effort: 'medium'}}
        defaultSelection={SONNET_MEDIUM}
        followsDefault={false}
        models={MODELS}
        onChange={jest.fn()}
        readOnly={false}
      />
    );

    const button = screen.getByRole('button', {name: 'Model: Opus 5.5, effort: Medium'});
    expect(within(button).getByText('Opus 5.5')).toBeInTheDocument();
    expect(within(button).getByText('Medium')).toBeInTheDocument();
  });

  it("starts a newly picked model on that model's default effort", async () => {
    const onChange = jest.fn();
    render(
      <ChatModelPicker
        selection={{model: 'opus-5.5', reasoning_effort: 'max'}}
        defaultSelection={SONNET_MEDIUM}
        followsDefault={false}
        models={MODELS}
        onChange={onChange}
        readOnly={false}
      />
    );

    await userEvent.click(screen.getByRole('button', {name: /Model: Opus 5.5/}));
    await userEvent.click(screen.getByRole('option', {name: 'Haiku 5.5'}));

    expect(onChange).toHaveBeenCalledWith({
      model: 'haiku-5.5',
      reasoning_effort: 'medium',
    });
  });

  it('keeps the model when picking an effort', async () => {
    const onChange = jest.fn();
    render(
      <ChatModelPicker
        selection={SONNET_MEDIUM}
        defaultSelection={SONNET_MEDIUM}
        followsDefault={false}
        models={MODELS}
        onChange={onChange}
        readOnly={false}
      />
    );

    await userEvent.click(screen.getByRole('button', {name: /Model: Sonnet 5.5/}));
    await userEvent.click(screen.getByRole('option', {name: 'Extra high'}));

    expect(onChange).toHaveBeenCalledWith({
      model: 'sonnet-5.5',
      reasoning_effort: 'xhigh',
    });
  });

  it('offers the default with its current value', async () => {
    const onChange = jest.fn();
    render(
      <ChatModelPicker
        selection={{model: 'opus-5.5', reasoning_effort: 'high'}}
        defaultSelection={SONNET_MEDIUM}
        followsDefault={false}
        models={MODELS}
        onChange={onChange}
        readOnly={false}
      />
    );

    await userEvent.click(screen.getByRole('button', {name: /Model: Opus 5.5/}));
    const defaultOption = screen.getByRole('option', {name: /Org default/});
    expect(defaultOption).toHaveTextContent('Sonnet 5.5 · Medium');
    await userEvent.click(defaultOption);

    expect(onChange).toHaveBeenCalledWith(null);
  });

  it("shows a started chat's model without letting the user change it", async () => {
    render(
      <ChatModelPicker
        selection={{model: 'opus-5.5', reasoning_effort: 'high'}}
        defaultSelection={SONNET_MEDIUM}
        followsDefault={false}
        models={MODELS}
        onChange={jest.fn()}
        readOnly
      />
    );

    const button = screen.getByRole('button', {name: 'Model: Opus 5.5, effort: High'});
    expect(button).toHaveAttribute('aria-disabled', 'true');
    await userEvent.click(button);
    expect(screen.queryByRole('listbox')).not.toBeInTheDocument();
  });

  it('disables the default until its value loads', async () => {
    render(
      <ChatModelPicker
        selection={{model: 'opus-5.5', reasoning_effort: 'high'}}
        defaultSelection={undefined}
        followsDefault={false}
        models={MODELS}
        onChange={jest.fn()}
        readOnly={false}
      />
    );

    await userEvent.click(screen.getByRole('button', {name: /Model: Opus 5.5/}));

    expect(screen.getByRole('option', {name: /Org default/})).toHaveAttribute(
      'aria-disabled',
      'true'
    );
  });

  it('marks the default as chosen while the user follows it', async () => {
    render(
      <ChatModelPicker
        selection={SONNET_MEDIUM}
        defaultSelection={SONNET_MEDIUM}
        followsDefault
        models={MODELS}
        onChange={jest.fn()}
        readOnly={false}
      />
    );

    await userEvent.click(screen.getByRole('button', {name: /Model: Sonnet 5.5/}));

    const models = within(screen.getByRole('listbox', {name: 'Model'}));
    expect(models.getByRole('option', {name: /Org default/})).toHaveAttribute(
      'aria-selected',
      'true'
    );
    expect(models.getByRole('option', {name: 'Sonnet 5.5'})).toHaveAttribute(
      'aria-selected',
      'false'
    );
  });

  it('ignores a click on the chosen model', async () => {
    const onChange = jest.fn();
    render(
      <ChatModelPicker
        selection={{model: 'opus-5.5', reasoning_effort: 'high'}}
        defaultSelection={SONNET_MEDIUM}
        followsDefault={false}
        models={MODELS}
        onChange={onChange}
        readOnly={false}
      />
    );

    await userEvent.click(screen.getByRole('button', {name: /Model: Opus 5.5/}));
    await userEvent.click(screen.getByRole('option', {name: 'Opus 5.5'}));

    expect(onChange).not.toHaveBeenCalled();
  });

  it('ignores a click on the chosen effort', async () => {
    const onChange = jest.fn();
    render(
      <ChatModelPicker
        selection={SONNET_MEDIUM}
        defaultSelection={SONNET_MEDIUM}
        followsDefault
        models={MODELS}
        onChange={onChange}
        readOnly={false}
      />
    );

    await userEvent.click(screen.getByRole('button', {name: /Model: Sonnet 5.5/}));
    await userEvent.click(screen.getByRole('option', {name: 'Medium'}));

    expect(onChange).not.toHaveBeenCalled();
  });

  it('ignores a click on the default while the user follows it', async () => {
    const onChange = jest.fn();
    render(
      <ChatModelPicker
        selection={SONNET_MEDIUM}
        defaultSelection={SONNET_MEDIUM}
        followsDefault
        models={MODELS}
        onChange={onChange}
        readOnly={false}
      />
    );

    await userEvent.click(screen.getByRole('button', {name: /Model: Sonnet 5.5/}));
    await userEvent.click(screen.getByRole('option', {name: /Org default/}));

    expect(onChange).not.toHaveBeenCalled();
  });

  it('offers the efforts the picked model supports', async () => {
    render(
      <ChatModelPicker
        selection={{model: 'haiku-5.5', reasoning_effort: 'low'}}
        defaultSelection={SONNET_MEDIUM}
        followsDefault={false}
        models={MODELS}
        onChange={jest.fn()}
        readOnly={false}
      />
    );

    await userEvent.click(screen.getByRole('button', {name: /Model: Haiku 5.5/}));

    const efforts = within(screen.getByRole('listbox', {name: 'Effort'}));
    expect(efforts.getAllByRole('option').map(option => option.textContent)).toEqual([
      'Low',
      'Medium',
      'High',
      'Extra high',
      'Max',
    ]);
    expect(efforts.getByRole('option', {name: 'Low'})).toHaveAttribute(
      'aria-selected',
      'true'
    );
  });

  it('offers only the models and efforts it gets', async () => {
    const onChange = jest.fn();
    render(
      <ChatModelPicker
        selection={{model: 'opus-6', reasoning_effort: 'high'}}
        defaultSelection={{model: 'opus-6', reasoning_effort: 'high'}}
        followsDefault={false}
        models={[
          {
            alias: 'opus-6',
            label: 'Opus 6',
            efforts: ['medium', 'high'],
            default_effort: 'high',
          },
          {alias: 'tiny-1', label: 'Tiny 1', efforts: ['low'], default_effort: 'low'},
        ]}
        onChange={onChange}
        readOnly={false}
      />
    );

    await userEvent.click(screen.getByRole('button', {name: /Model: Opus 6/}));

    const models = within(screen.getByRole('listbox', {name: 'Model'}));
    expect(models.getAllByRole('option').map(option => option.textContent)).toEqual([
      expect.stringContaining('Org default'),
      'Opus 6',
      'Tiny 1',
    ]);
    const efforts = within(screen.getByRole('listbox', {name: 'Effort'}));
    expect(efforts.getAllByRole('option').map(option => option.textContent)).toEqual([
      'Medium',
      'High',
    ]);
    await userEvent.click(models.getByRole('option', {name: 'Tiny 1'}));
    expect(onChange).toHaveBeenCalledWith({model: 'tiny-1', reasoning_effort: 'low'});
  });
});

import {render, screen, userEvent, within} from 'sentry-test/reactTestingLibrary';

import {getChatModel} from 'sentry/views/seerExplorer/chatModels';

import {ChatModelPicker} from './chatModelPicker';

describe('ChatModelPicker', () => {
  it('shows the picked model and effort', () => {
    render(
      <ChatModelPicker
        selection={{model: 'sonnet-5.5', reasoning_effort: 'medium'}}
        onChange={jest.fn()}
      />
    );

    expect(
      screen.getByRole('button', {name: 'Model: Sonnet 5.5, effort: Medium'})
    ).toHaveTextContent('Sonnet 5.5 · Medium');
  });

  it("starts a newly picked model on that model's default effort", async () => {
    const onChange = jest.fn();
    render(
      <ChatModelPicker
        selection={{model: 'opus-5.5', reasoning_effort: 'max'}}
        onChange={onChange}
      />
    );

    await userEvent.click(screen.getByRole('button', {name: /Model: Opus 5.5/}));
    await userEvent.click(screen.getByRole('option', {name: 'Haiku 5.5'}));

    expect(onChange).toHaveBeenCalledWith({
      model: 'haiku-5.5',
      reasoning_effort: getChatModel('haiku-5.5')!.defaultEffort,
    });
  });

  it('keeps the model when picking an effort', async () => {
    const onChange = jest.fn();
    render(
      <ChatModelPicker
        selection={{model: 'sonnet-5.5', reasoning_effort: 'medium'}}
        onChange={onChange}
      />
    );

    await userEvent.click(screen.getByRole('button', {name: /Model: Sonnet 5.5/}));
    await userEvent.click(screen.getByRole('option', {name: 'Extra high'}));

    expect(onChange).toHaveBeenCalledWith({
      model: 'sonnet-5.5',
      reasoning_effort: 'xhigh',
    });
  });

  it('offers the efforts the picked model supports', async () => {
    render(
      <ChatModelPicker
        selection={{model: 'haiku-5.5', reasoning_effort: 'low'}}
        onChange={jest.fn()}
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
});

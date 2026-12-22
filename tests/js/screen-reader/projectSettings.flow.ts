/* eslint-disable testing-library/prefer-screen-queries -- Playwright, not Testing Library */
import {expect, test} from './transcript';

test('fix an invalid form', async ({transcript: {press, text}}) => {
  await press('Tab', 'to the name field');
  await press('Tab', 'to the alerts switch');
  await press('Space', 'to turn alerts on');
  await press('Tab', 'to the submit button');
  await press('Enter', 'to submit without a name');

  expect(text()).toMatchSnapshot('fix-an-invalid-form.txt');
});

test('delete a project', async ({page, screenReader, transcript: {press, text}}) => {
  // `capture` waits for the speech this causes, so it stays out of the transcript.
  await screenReader.capture(() =>
    page.getByRole('button', {name: 'Save changes'}).focus()
  );
  await press('Tab', 'to the delete button');
  await press('Enter', 'to open the dialog');
  await press('Escape', 'to back out');
  await press('Enter', 'to open the dialog again');
  await press('Enter', 'to confirm');

  expect(text()).toMatchSnapshot('delete-a-project.txt');
});

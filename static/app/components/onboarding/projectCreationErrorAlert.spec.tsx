import {render, screen} from 'sentry-test/reactTestingLibrary';

import {RequestError} from 'sentry/utils/requestError/requestError';

import {ProjectCreationErrorAlert} from './projectCreationErrorAlert';

describe('ProjectCreationErrorAlert', () => {
  it('explains that Sentry could not be reached when there was no response', () => {
    const error = new RequestError('POST', '/projects/', new Error('Failed to fetch'));

    render(<ProjectCreationErrorAlert error={error} />);

    expect(screen.getByRole('alert')).toHaveTextContent("We couldn't reach Sentry");
  });
});

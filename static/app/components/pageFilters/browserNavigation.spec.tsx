import {createRoot} from 'react-dom/client';
import {createBrowserRouter, useNavigate} from 'react-router';
import {RouterProvider} from 'react-router/dom';

import {act, screen, userEvent, waitFor} from 'sentry-test/reactTestingLibrary';

import {updateDateTime, updateEnvironments, updateProjects} from './actions';
import {useGetPageFilterLocation} from './useGetPageFilterLocation';

function Filters() {
  const getLocation = useGetPageFilterLocation();
  const navigate = useNavigate();

  return (
    <button
      type="button"
      onClick={async () => {
        updateProjects([2, 3], getLocation, navigate, {environments: []});
        updateDateTime({period: '24h'}, getLocation, navigate, {replace: true});
        await tick();
        updateEnvironments(['prod'], getLocation, navigate, {replace: true});
      }}
    >
      Apply filters
    </button>
  );
}

it('keeps stacked changes across a deferred environment update in browser history', async () => {
  const initialUrl = window.location.href;
  window.history.replaceState(null, '', '/test/?project=1&statsPeriod=7d');
  const router = createBrowserRouter([{path: '/test/', element: <Filters />}]);
  const container = document.createElement('div');
  document.body.append(container);
  const root = createRoot(container);

  try {
    act(() => root.render(<RouterProvider router={router} useTransitions={false} />));
    await userEvent.click(screen.getByRole('button', {name: 'Apply filters'}));
    await waitFor(() => {
      const query = new URLSearchParams(window.location.search);
      expect(query.get('environment')).toBe('prod');
      expect(query.getAll('project')).toEqual(['2', '3']);
      expect(query.get('statsPeriod')).toBe('24h');
    });

    act(() => window.history.back());
    await waitFor(() => expect(window.location.search).toBe('?project=1&statsPeriod=7d'));
  } finally {
    act(() => root.unmount());
    router.dispose();
    container.remove();
    window.history.replaceState(null, '', initialUrl);
  }
});

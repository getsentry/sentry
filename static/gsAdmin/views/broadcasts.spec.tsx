import {ConfigFixture} from 'sentry-fixture/config';
import {UserFixture} from 'sentry-fixture/user';

import {render, screen, userEvent, waitFor} from 'sentry-test/reactTestingLibrary';
import {renderGlobalModal} from 'sentry-test/renderGlobalModal';

import {ConfigStore} from 'sentry/stores/configStore';

import {Broadcasts} from 'admin/views/broadcasts';

function renderMockRequests() {
  MockApiClient.addMockResponse({url: '/broadcasts/?show=all', body: []});
}

describe('Broadcasts', () => {
  const mockUser = UserFixture({permissions: new Set(['broadcasts.admin'])});

  afterEach(() => {
    MockApiClient.clearMockResponses();
  });

  it('renders', async () => {
    ConfigStore.loadInitialData(ConfigFixture({user: mockUser}));

    renderMockRequests();

    render(<Broadcasts />);

    renderGlobalModal();

    await userEvent.click(screen.getByText('New Broadcast'));

    expect(await screen.findByRole('textbox', {name: 'Image URL'})).toBeInTheDocument();
    expect(screen.getByRole('combobox', {name: 'Category'})).toBeInTheDocument();
    expect(screen.getByRole('combobox', {name: 'Product'})).toBeInTheDocument();
    expect(screen.queryByRole('textbox', {name: 'CTA'})).not.toBeInTheDocument();
  });

  it('omits cleared optional fields when creating a broadcast', async () => {
    ConfigStore.loadInitialData(ConfigFixture({user: mockUser}));
    renderMockRequests();
    const createRequest = MockApiClient.addMockResponse({
      url: '/broadcasts/',
      method: 'POST',
      body: {id: '1'},
    });

    render(<Broadcasts />);
    renderGlobalModal();

    await userEvent.click(screen.getByRole('button', {name: 'New Broadcast'}));
    await userEvent.type(screen.getByRole('textbox', {name: 'Title'}), 'Test broadcast');
    await userEvent.type(screen.getByRole('textbox', {name: 'Message'}), 'Test message');
    await userEvent.type(
      screen.getByRole('textbox', {name: 'Link'}),
      'https://example.com'
    );
    await userEvent.click(screen.getByRole('combobox', {name: 'Category'}));
    await userEvent.click(screen.getByText('Announcement'));
    await userEvent.click(screen.getByLabelText('Clear choices'));
    await userEvent.click(screen.getByRole('combobox', {name: 'Region'}));
    await userEvent.click(screen.getByText('US'));
    await userEvent.click(screen.getByLabelText('Clear choices'));
    await userEvent.clear(screen.getByLabelText('Expires At'));
    await userEvent.click(screen.getByRole('button', {name: 'Save'}));

    await waitFor(() => expect(createRequest).toHaveBeenCalled());
    const requestData = createRequest.mock.calls[0]?.[1]?.data;
    expect(JSON.parse(JSON.stringify(requestData))).not.toHaveProperty('organizations');
    expect(JSON.parse(JSON.stringify(requestData))).not.toHaveProperty('category');
    expect(JSON.parse(JSON.stringify(requestData))).not.toHaveProperty('region');
    expect(requestData.dateExpires).toBeNull();
  });

  it('rejects URLs that are not http or https', async () => {
    ConfigStore.loadInitialData(ConfigFixture({user: mockUser}));
    renderMockRequests();
    const createRequest = MockApiClient.addMockResponse({
      url: '/broadcasts/',
      method: 'POST',
      body: {id: '1'},
    });

    render(<Broadcasts />);
    renderGlobalModal();

    await userEvent.click(screen.getByRole('button', {name: 'New Broadcast'}));
    await userEvent.type(screen.getByRole('textbox', {name: 'Title'}), 'Test broadcast');
    await userEvent.type(screen.getByRole('textbox', {name: 'Message'}), 'Test message');
    await userEvent.type(
      screen.getByRole('textbox', {name: 'Link'}),
      'ttp://example.com'
    );
    await userEvent.type(
      screen.getByRole('textbox', {name: 'Image URL'}),
      'ttp://example.com'
    );
    await userEvent.click(screen.getByRole('button', {name: 'Save'}));

    expect(await screen.findByText('Invalid URL')).toBeInTheDocument();
    expect(screen.getByText('Invalid image URL')).toBeInTheDocument();
    expect(createRequest).not.toHaveBeenCalled();
  });
});

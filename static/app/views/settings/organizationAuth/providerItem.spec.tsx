import {AuthProvidersFixture} from 'sentry-fixture/authProviders';
import {OrganizationFixture} from 'sentry-fixture/organization';

import {render, screen, userEvent} from 'sentry-test/reactTestingLibrary';

import {descopeFeatureName} from 'sentry/utils';

import {ProviderItem} from './providerItem';

describe('ProviderItem', () => {
  const provider = AuthProvidersFixture()[0]!;
  const org = OrganizationFixture({
    features: [descopeFeatureName(provider.requiredFeature)],
  });

  it('renders', () => {
    render(<ProviderItem active={false} provider={provider} />, {organization: org});

    expect(
      screen.getByText('Enable your organization to sign in with Dummy.')
    ).toBeInTheDocument();
  });

  it('enables Configure for owners', () => {
    render(<ProviderItem active={false} provider={provider} />, {organization: org});

    expect(screen.getByRole('button', {name: 'Configure'})).toBeEnabled();
  });

  it('disables Configure for managers', async () => {
    const managerOrg = OrganizationFixture({
      features: [descopeFeatureName(provider.requiredFeature)],
      access: ['org:read', 'org:write', 'member:read', 'member:write'],
    });
    const onSubmit = jest.fn(e => e.preventDefault());
    render(
      <form onSubmit={onSubmit}>
        <ProviderItem active={false} provider={provider} />
      </form>,
      {organization: managerOrg}
    );

    // A disabled button with a tooltip uses aria-disabled so the tooltip can show.
    const button = screen.getByRole('button', {name: 'Configure'});
    expect(button).toHaveAttribute('aria-disabled', 'true');

    await userEvent.click(button);
    expect(onSubmit).not.toHaveBeenCalled();

    await userEvent.hover(button);
    expect(
      await screen.findByText('Only organization owners can set up SSO.')
    ).toBeInTheDocument();
  });

  it('renders a disabled Tag when disabled', () => {
    render(<ProviderItem active={false} provider={provider} />, {
      organization: OrganizationFixture(),
    });

    expect(screen.getByRole('status')).toHaveTextContent('disabled');
  });
});

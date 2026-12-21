import {createRef} from 'react';

import {render} from 'sentry-test/reactTestingLibrary';

import {IdentityIcon} from './identityIcon';

describe('IdentityIcon', () => {
  it('forwards its ref to the icon container', () => {
    const ref = createRef<HTMLDivElement>();

    const {container} = render(<IdentityIcon ref={ref} providerId="saml2" />);

    expect(ref.current).toBe(container.firstElementChild);
    expect(ref.current?.children).toHaveLength(1);
  });

  it('forwards its class name to the icon container', () => {
    const {container} = render(
      <IdentityIcon className="custom-icon" providerId="saml2" />
    );

    expect(container.firstElementChild).toHaveClass('custom-icon');
  });

  it('uses the provider icon URL instead of the bundled logo', () => {
    const {container} = render(
      <IdentityIcon providerId="saml2" iconUrl="https://example.com/logo.svg" />
    );
    const icon = container.firstElementChild?.firstElementChild;

    // The global getComputedStyle stub only reads inline styles, so read the
    // background from the generated rules that match the icon.
    const backgroundImages = Array.from(document.styleSheets)
      .flatMap(sheet => Array.from(sheet.cssRules))
      .filter(
        (rule): rule is CSSStyleRule =>
          rule instanceof CSSStyleRule && icon?.matches(rule.selectorText) === true
      )
      .map(rule => rule.style.getPropertyValue('background-image'))
      .filter(Boolean);

    expect(backgroundImages).toEqual(['url("https://example.com/logo.svg")']);
  });
});

import {RuleTester} from 'oxlint/plugins-dev';

import {noDirectTooltip} from './noDirectTooltip';

const ruleTester = new RuleTester({languageOptions: {parserOptions: {lang: 'tsx'}}});

ruleTester.run('no-direct-tooltip', noDirectTooltip, {
  valid: [
    {
      name: 'Tooltip from a different package',
      code: `
        import {Tooltip} from 'other-package';
        const x = <Tooltip title="help"><IconInfo /></Tooltip>;
      `,
    },
    {
      name: 'InfoText',
      code: `
        import {InfoText} from '@sentry/scraps/info';
        const x = <InfoText title="reason">Not sent</InfoText>;
      `,
    },
    {
      name: 'InfoTip',
      code: `
        import {InfoTip} from '@sentry/scraps/info';
        const x = <InfoTip title="help" />;
      `,
    },
    {
      name: 'tooltipProps on a component',
      code: `
        import {Button} from '@sentry/scraps/button';
        const x = <Button tooltipProps={{title: 'help'}}>Save</Button>;
      `,
    },
    {
      name: 'Other exports from the tooltip module',
      code: `
        import {TooltipContext, useDisabledTooltip} from '@sentry/scraps/tooltip';
        const x = <TooltipContext value={{}}><Child /></TooltipContext>;
      `,
    },
    {
      name: 'Styled component from a different package',
      code: `
        import styled from '@emotion/styled';
        import {Tooltip} from 'other-package';
        const StyledTooltip = styled(Tooltip)\`display: flex;\`;
      `,
    },
    {
      name: 'Shadowed Tooltip',
      code: `
        import {Tooltip} from '@sentry/scraps/tooltip';
        function Example({Tooltip}) {
          return <Tooltip title="help"><IconInfo /></Tooltip>;
        }
      `,
    },
    {
      name: 'Type-only import',
      code: `
        import type {Tooltip} from '@sentry/scraps/tooltip';
        type Props = React.ComponentProps<typeof Tooltip>;
      `,
    },
  ],
  invalid: [
    {
      name: 'Direct use',
      code: `
        import {Tooltip} from '@sentry/scraps/tooltip';
        const x = <Tooltip title="help"><IconInfo /></Tooltip>;
      `,
      errors: [{messageId: 'forbidden'}],
    },
    {
      name: 'Self-closing Tooltip',
      code: `
        import {Tooltip} from '@sentry/scraps/tooltip';
        const x = <Tooltip title="help" />;
      `,
      errors: [{messageId: 'forbidden'}],
    },
    {
      name: 'Aliased import',
      code: `
        import {Tooltip as ScrapsTooltip} from '@sentry/scraps/tooltip';
        const x = <ScrapsTooltip title="help"><IconInfo /></ScrapsTooltip>;
      `,
      errors: [{messageId: 'forbidden'}],
    },
    {
      name: 'Styled Tooltip',
      code: `
        import styled from '@emotion/styled';
        import {Tooltip} from '@sentry/scraps/tooltip';
        const StyledTooltip = styled(Tooltip)\`display: flex;\`;
        const x = <StyledTooltip title="help"><IconInfo /></StyledTooltip>;
      `,
      errors: [{messageId: 'forbidden'}],
    },
    {
      name: 'Styled aliased Tooltip with object styles',
      code: `
        import styled from '@emotion/styled';
        import {Tooltip as ScrapsTooltip} from '@sentry/scraps/tooltip';
        const StyledTooltip = styled(ScrapsTooltip)({display: 'flex'});
      `,
      errors: [{messageId: 'forbidden'}],
    },
    {
      name: 'Text-only children are also reported',
      code: `
        import {Tooltip} from '@sentry/scraps/tooltip';
        const x = <Tooltip title="help">Not sent</Tooltip>;
      `,
      errors: [{messageId: 'forbidden'}],
    },
  ],
});

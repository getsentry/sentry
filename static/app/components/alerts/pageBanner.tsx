import type {CSSProperties, ReactNode} from 'react';
import styled from '@emotion/styled';

import {Stack} from '@sentry/scraps/layout';

import {Panel} from 'sentry/components/panels/panel';

interface Props {
  description: ReactNode;
  heading: ReactNode;
  icon: ReactNode;
  image: any;
  title: ReactNode;
  button?: ReactNode;
  className?: string;
  style?: CSSProperties;
}

export function PageBanner({
  button,
  className,
  description,
  heading,
  icon,
  image,
  style,
  title,
}: Props) {
  return (
    <Wrapper className={className} style={style}>
      <Background image={image} />
      <Stack justify="between" gap="md" maxWidth="50%">
        <TypeText>
          {icon}
          {title}
        </TypeText>
        <TextContainer>
          <h4>{heading}</h4>
          <SubText>{description}</SubText>
        </TextContainer>
      </Stack>
      {button}
    </Wrapper>
  );
}

const Wrapper = styled(Panel)`
  display: flex;
  padding: ${p => p.theme.space.xl};
  min-height: 100px;
  justify-content: space-between;
  align-items: center;
  margin: 0;
`;

const Background = styled('div')<{image: any}>`
  display: flex;
  justify-self: flex-end;
  position: absolute;
  top: 0px;
  right: 0px;
  height: 100%;
  width: 50%;
  /* Prevent the image from going behind the text, keep text readable */
  max-width: 500px;
  background-image: url(${p => p.image});
  background-repeat: no-repeat;
  background-size: cover;
`;

const TextContainer = styled('div')`
  display: flex;
  flex-direction: column;
  justify-content: space-between;
  z-index: 1;
  h4 {
    margin-bottom: ${p => p.theme.space.xs};
  }
`;

const SubText = styled('div')`
  color: ${p => p.theme.tokens.content.secondary};
  font-size: ${p => p.theme.font.size.md};
  line-height: ${p => p.theme.font.lineHeight.comfortable};
`;

const TypeText = styled(SubText)`
  align-items: center;
  display: flex;
  font-weight: ${p => p.theme.font.weight.sans.regular};
  gap: ${p => p.theme.space.xs};
  text-transform: uppercase;
`;

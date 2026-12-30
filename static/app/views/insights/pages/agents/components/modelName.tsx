import styled from '@emotion/styled';
import {PlatformIcon} from 'platformicons';

import {Flex} from '@sentry/scraps/layout';
import type {SpaceSize} from '@sentry/scraps/theme';

import {t} from 'sentry/locale';

interface ModelNameProps {
  modelId: string | null;
  gap?: SpaceSize;
  size?: number;
}

export function ModelName({modelId, size = 16, gap = 'md'}: ModelNameProps) {
  const platform = getModelPlatform(modelId);

  return (
    <Flex gap={gap}>
      <IconWrapper>
        <PlatformIcon platform={platform ?? 'unknown'} size={size} />
      </IconWrapper>
      <NameWrapper>
        {!modelId || modelId === 'null' ? t('(no value)') : modelId}
      </NameWrapper>
    </Flex>
  );
}

const IconWrapper = styled('div')`
  flex-shrink: 0;
`;

const NameWrapper = styled('div')`
  display: block;
  width: 100%;
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
  min-width: 0;
`;

export function getModelPlatform(modelId: string | null) {
  if (!modelId) {
    return null;
  }

  const lowerCaseModelId = modelId.toLowerCase();

  // Too short to match anywhere in the ID: `solar-pro4` contains `o4`.
  if (/\bo[134]/.test(lowerCaseModelId)) {
    return 'openai';
  }

  const providerMap = [
    {keywords: ['text-embedding-00'], platform: 'google'},
    {
      keywords: ['openai', 'gpt', 'text-embedding-3', 'text-embedding-ada'],
      platform: 'openai',
    },
    {keywords: ['gemma', 'gemini'], platform: 'gemini'},
    {keywords: ['claude'], platform: 'anthropic-claude'},
    {keywords: ['cohere', 'command-r', 'command-a'], platform: 'cohere'},
    {keywords: ['deepseek'], platform: 'deepseek'},
    {keywords: ['grok'], platform: 'grok'},
    {keywords: ['groq'], platform: 'groq'},
    {keywords: ['huggingface'], platform: 'huggingface'},
    {
      keywords: [
        'mistral',
        'ministral',
        'magistral',
        'mixtral',
        'codestral',
        'devstral',
        'pixtral',
        'voxtral',
      ],
      platform: 'mistral',
    },
    {keywords: ['nemotron', 'nvidia'], platform: 'nvidia'},
    {keywords: ['perplexity', 'sonar'], platform: 'perplexity'},
    {
      // Not a bare `nova`, which is also Deepgram's `nova-3` and SenseTime's `sensenova`.
      keywords: [
        'amazon.',
        'amazon/',
        'nova-lite',
        'nova-micro',
        'nova-pro',
        'nova-premier',
        'nova-2-lite',
        'nova-2-pro',
      ],
      platform: 'amazon',
    },
    {keywords: ['typesafe', 'jev-'], platform: 'typesafe-ai'},
    {keywords: ['cloudflare', 'clef', 'clairic'], platform: 'cloudflare'},
  ];

  const matchedProvider = providerMap.find(({keywords}) =>
    keywords.some(keyword => lowerCaseModelId.includes(keyword))
  );

  if (matchedProvider) {
    return matchedProvider.platform;
  }

  return null;
}

import {useLayoutEffect, useRef, useState, type ReactNode} from 'react';
import {useResizeObserver} from '@react-aria/utils';

import {Button, LinkButton} from '@sentry/scraps/button';
import {Disclosure} from '@sentry/scraps/disclosure';
import {InfoTip} from '@sentry/scraps/info';
import {Container, Flex, Grid, Stack} from '@sentry/scraps/layout';
import {Heading, Text} from '@sentry/scraps/text';
import {useResolvedTheme} from '@sentry/scraps/theme';

import {Placeholder} from 'sentry/components/placeholder';
import {t, tn} from 'sentry/locale';
import {useOrganization} from 'sentry/utils/useOrganization';
import {getTraceDetailsUrl} from 'sentry/views/performance/traceDetails/traceUrl';

import {useServiceMesh, type ServiceMeshData} from './serviceMeshData';
import type {Anomaly} from './types';

export function ServiceMesh({
  anomaly,
  children,
}: {
  anomaly: Anomaly;
  children?: ReactNode;
}) {
  const {mesh, failed, loading} = useServiceMesh(anomaly);
  if (loading) {
    return <Placeholder height="150px" />;
  }
  if (!mesh) {
    if (!failed) {
      return children;
    }
    return (
      <Stack gap="sm">
        <Flex align="center" gap="sm">
          <Text variant="muted" size="sm">
            {t('Could not load the service mesh.')}
          </Text>
          <Button size="xs" onClick={() => failed.refetch()}>
            {t('Retry')}
          </Button>
        </Flex>
        {children}
      </Stack>
    );
  }
  return (
    <Stack gap="md" minWidth={0}>
      <MeshDiagram key={anomaly.investigationId} mesh={mesh} />
      {children && (
        <Disclosure size="sm">
          <Disclosure.Title>{t('Outbound metrics')}</Disclosure.Title>
          <Disclosure.Content>{children}</Disclosure.Content>
        </Disclosure>
      )}
    </Stack>
  );
}

function MeshDiagram({mesh}: {mesh: ServiceMeshData}) {
  const organization = useOrganization();
  const {nodes, columns, root, traceCount} = mesh;
  const [selection, setSelection] = useState<string>();
  const selected = nodes.get(selection ?? root) ?? nodes.get(root)!;
  const theme = useResolvedTheme();
  const container = useRef<HTMLDivElement>(null);
  const canvas = useRef<HTMLCanvasElement>(null);

  // Only the connectors are painted. Service labels and navigation stay native
  // keyboard controls, and their positions determine the ends of each arrow.
  function draw() {
    const area = container.current;
    const surface = canvas.current;
    if (!area || !surface || !area.clientWidth || !area.clientHeight) {
      return;
    }
    const {width, height, left, top} = area.getBoundingClientRect();
    const scale = Math.min(window.devicePixelRatio, 8192 / width, 8192 / height);
    surface.width = width * scale;
    surface.height = height * scale;
    const context = surface.getContext('2d');
    if (!context) {
      return;
    }
    context.scale(scale, scale);
    const boxes = new Map<string, DOMRect>();
    for (const el of area.querySelectorAll<HTMLElement>('[data-service]')) {
      boxes.set(el.dataset.service!, el.getBoundingClientRect());
    }
    for (const node of nodes.values()) {
      const a = boxes.get(node.id)!;
      for (const target of node.calls) {
        const b = boxes.get(target)!;
        const peer = a.left === b.left;
        const sign = a.left <= b.left ? 1 : -1;
        const x1 = (sign > 0 ? a.right : a.left) - left;
        const x2 = (sign > 0 && !peer ? b.left : b.right) - left;
        // Separate the two directions of a reciprocal call.
        const offset = node.callers.has(target) ? (node.id < target ? -5 : 5) : 0;
        const y1 = a.top - top + a.height / 2 + offset;
        const y2 = b.top - top + b.height / 2 + offset;
        const bend = peer ? (offset < 0 ? 25 : 46) : (x2 - x1) / 2;
        const direction = peer ? -1 : sign;
        const active = selection && (selected.id === node.id || selected.id === target);
        const color = active
          ? theme.tokens.content.accent
          : theme.tokens.content.secondary;
        context.globalAlpha = active ? 1 : selection ? 0.18 : 0.55;
        context.lineWidth = active ? 2 : 1.25;
        context.strokeStyle = context.fillStyle = color;
        context.beginPath();
        context.moveTo(x1, y1);
        context.bezierCurveTo(x1 + bend, y1, peer ? x2 + bend : x2 - bend, y2, x2, y2);
        context.stroke();
        context.beginPath();
        context.moveTo(x2, y2);
        context.lineTo(x2 - direction * 6, y2 - 3.5);
        context.lineTo(x2 - direction * 6, y2 + 3.5);
        context.fill();
      }
    }
  }
  useResizeObserver({ref: container, onResize: draw});
  useLayoutEffect(draw);

  const names = (ids: Set<string>) =>
    Array.from(ids, id => nodes.get(id)!.name).join(', ');
  return (
    <Stack gap="md" minWidth={0}>
      <Flex align="center" gap="sm" wrap="wrap">
        <Heading as="h3" size="md">
          {t('Service mesh')}
        </Heading>
        <InfoTip
          title={t(
            'Arrows connect parent and child spans in sampled traces for this anomaly. Missing spans or project access can hide connections.'
          )}
        />
        <Text variant="muted" size="sm">
          {tn('%s service', '%s services', nodes.size)} ·{' '}
          {tn('%s trace', '%s traces', traceCount)}
        </Text>
      </Flex>
      <Stack radius="md" borderColor="primary" overflow="hidden" minWidth={0}>
        <Container overflow="auto" maxHeight="540px">
          <Grid
            ref={container}
            position="relative"
            columns={`repeat(${columns.length}, minmax(0, 1fr))`}
            minWidth={`${columns.length * 202}px`}
            padding="lg 0"
          >
            <canvas
              aria-hidden
              ref={canvas}
              style={{
                position: 'absolute',
                width: '100%',
                height: '100%',
                pointerEvents: 'none',
              }}
            />
            {columns.map(column => (
              <Stack
                key={column[0]!.id}
                align="center"
                justify="around"
                gap="lg"
                position="relative"
              >
                {column.map(node => (
                  <Stack
                    key={node.id}
                    data-service={node.id}
                    width="144px"
                    borderColor={
                      node.trigger
                        ? 'warning.vibrant'
                        : selected.id === node.id && selection
                          ? 'accent.vibrant'
                          : 'none'
                    }
                    radius="md"
                  >
                    <Button
                      size="sm"
                      variant={node.id === root ? 'primary' : 'secondary'}
                      aria-pressed={selection === node.id}
                      onClick={() =>
                        setSelection(selection === node.id ? undefined : node.id)
                      }
                      tooltipProps={{
                        title: node.environment
                          ? `${node.name}/${node.environment}`
                          : node.name,
                      }}
                    >
                      <Container maxWidth="116px">
                        <Text size="sm" variant="inherit" ellipsis>
                          {node.name}
                        </Text>
                      </Container>
                    </Button>
                  </Stack>
                ))}
              </Stack>
            ))}
          </Grid>
        </Container>
        <Stack gap="xs" background="secondary" borderTopColor="primary" padding="md">
          <Flex align="center" justify="between" gap="sm" wrap="wrap">
            <Text size="sm" bold wordBreak="break-word">
              {selected.name}
              {selected.environment && ` / ${selected.environment}`}
              {selected.id === root && ` · ${t('Affected service')}`}
              {selected.trigger && ` · ${t('Trigger')}`}
            </Text>
            <LinkButton
              size="xs"
              to={getTraceDetailsUrl({
                organization,
                location: {pathname: '', query: {project: '-1'}},
                traceSlug: selected.trace,
                timestamp: selected.timestamp,
              })}
            >
              {t('View trace')}
            </LinkButton>
          </Flex>
          {selected.callers.size > 0 && (
            <Text size="sm" wordBreak="break-word">
              {t('Called by: %s', names(selected.callers))}
            </Text>
          )}
          {selected.calls.size > 0 && (
            <Text size="sm" wordBreak="break-word">
              {t('Calls: %s', names(selected.calls))}
            </Text>
          )}
        </Stack>
      </Stack>
      {mesh.truncated && (
        <Text size="sm" variant="muted">
          {t('The span limit was reached. Some connections may be missing.')}
        </Text>
      )}
    </Stack>
  );
}

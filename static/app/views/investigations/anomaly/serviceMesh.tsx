import {useLayoutEffect, useRef, useState, type ReactNode} from 'react';
import {useResizeObserver} from '@react-aria/utils';
import {IconWarning} from '@sentry/icons/warning';

import {Button} from '@sentry/scraps/button';
import {InfoTip} from '@sentry/scraps/info';
import {Container, Flex, Grid, Stack} from '@sentry/scraps/layout';
import {Heading, Text} from '@sentry/scraps/text';
import {useResolvedTheme} from '@sentry/scraps/theme';

import {Placeholder} from 'sentry/components/placeholder';
import {t, tn} from 'sentry/locale';

import {useServiceMesh, type ServiceMeshData, type ServiceNode} from './serviceMeshData';
import type {Anomaly} from './types';

export type OutboundCall = {
  chart: ReactNode;
  dimension: string;
  label: string;
  origin: boolean;
  shown?: boolean;
};
type OutboundCalls = ReadonlyMap<string, OutboundCall>;

function matchingCall(node: ServiceNode, calls: OutboundCalls) {
  if (!node.inboundDomains) {
    return;
  }
  let concurrent: OutboundCall | undefined;
  for (const domain of node.inboundDomains) {
    const call = calls.get(`outbound_http:${domain}`);
    if (call?.origin) {
      return call;
    }
    concurrent ??= call;
  }
  return concurrent;
}

export function ServiceMesh({
  anomaly,
  calls,
  onSelect,
}: {
  anomaly: Anomaly;
  calls: OutboundCalls;
  onSelect: (node: ServiceNode, call: OutboundCall | undefined, isRoot: boolean) => void;
}) {
  const {mesh, failed, loading} = useServiceMesh(anomaly);
  if (loading) {
    return <Placeholder height="150px" />;
  }
  if (!mesh) {
    return failed ? (
      <Flex align="center" gap="sm">
        <Text variant="muted" size="sm">
          {t('Could not load the service mesh.')}
        </Text>
        <Button size="xs" onClick={() => failed.refetch()}>
          {t('Retry')}
        </Button>
      </Flex>
    ) : null;
  }
  return <MeshDiagram mesh={mesh} calls={calls} onSelect={onSelect} />;
}

function MeshDiagram({
  mesh,
  calls,
  onSelect,
}: {
  calls: OutboundCalls;
  mesh: ServiceMeshData;
  onSelect: (node: ServiceNode, call: OutboundCall | undefined, isRoot: boolean) => void;
}) {
  const {nodes, columns, root, traceCount} = mesh;
  const [selection, setSelection] = useState<string>();
  const selected = nodes.get(selection ?? root) ?? nodes.get(root)!;
  const selectedCall = matchingCall(selected, calls);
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
            'Arrows show calls in sampled traces. Trigger and concurrent markers identify anomalous calls from the affected service, not confirmed faults in the destination.'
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
            role="group"
            aria-label={t('Services')}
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
                gap="md"
                position="relative"
              >
                {column.map(node => {
                  const call = matchingCall(node, calls);
                  const status =
                    node.id === root
                      ? t('Affected service')
                      : call?.origin
                        ? t('Trigger')
                        : call
                          ? t('Concurrent')
                          : undefined;
                  const service = node.environment
                    ? `${node.name}/${node.environment}`
                    : node.name;
                  const detail = call ? `${call.dimension} · ${call.label}` : undefined;
                  return (
                    <Stack
                      key={node.id}
                      data-service={node.id}
                      width="148px"
                      borderColor={
                        selection === node.id
                          ? 'accent.vibrant'
                          : call?.origin
                            ? 'danger.moderate'
                            : call
                              ? 'warning.moderate'
                              : 'none'
                      }
                      background={
                        call?.origin
                          ? 'transparent.danger.muted'
                          : call
                            ? 'transparent.warning.muted'
                            : node.id === root
                              ? 'transparent.accent.muted'
                              : undefined
                      }
                      radius="md"
                    >
                      <Button
                        size="sm"
                        variant={node.id === root ? 'primary' : 'secondary'}
                        aria-pressed={selection === node.id}
                        aria-description={detail ? `${status} · ${detail}` : status}
                        onClick={() => {
                          const next = selection === node.id ? undefined : node.id;
                          setSelection(next);
                          if (next) {
                            onSelect(node, call, node.id === root);
                          }
                        }}
                        tooltipProps={{
                          title: detail ? `${service} · ${detail}` : service,
                        }}
                      >
                        <Container maxWidth="116px">
                          <Text size="sm" variant="inherit" ellipsis>
                            {node.name}
                          </Text>
                        </Container>
                      </Button>
                      {status && (
                        <Flex
                          align="center"
                          justify="center"
                          gap="xs"
                          padding="2xs xs"
                          aria-hidden
                        >
                          {call && (
                            <IconWarning
                              size="xs"
                              variant={call.origin ? 'danger' : 'warning'}
                            />
                          )}
                          <Text
                            size="xs"
                            bold
                            variant={
                              call ? (call.origin ? 'danger' : 'warning') : 'accent'
                            }
                          >
                            {status}
                          </Text>
                        </Flex>
                      )}
                    </Stack>
                  );
                })}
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
              {selectedCall &&
                ` · ${selectedCall.origin ? t('Trigger') : t('Concurrent')}`}
            </Text>
          </Flex>
          {selectedCall && (
            <Text size="sm" wordBreak="break-word">
              {t('Calls to %s: %s', selectedCall.dimension, selectedCall.label)}
            </Text>
          )}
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

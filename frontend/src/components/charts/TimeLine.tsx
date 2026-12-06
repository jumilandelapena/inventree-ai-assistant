import { Box, Text } from '@mantine/core';
import { type KeyboardEvent, type PointerEvent, useState } from 'react';

import type { ReportRow } from '../../api';
import {
  compact,
  full,
  niceTicks,
  SURFACE,
  scaleFormat,
  useChartTheme,
  useWidth
} from './theme';

const PLOT_HEIGHT = 220;
const MARGIN = { top: 16, right: 64, bottom: 28, left: 52 };
const HEIGHT = MARGIN.top + PLOT_HEIGHT + MARGIN.bottom;

/**
 * One number over time: a thin line on a zero baseline, with the latest
 * value written at its end. Moving the pointer (or the arrow keys) along the
 * chart reads off any other step.
 */
export function TimeLine({
  rows,
  name,
  format,
  table = true
}: Readonly<{
  rows: ReportRow[];
  name: string;
  /** How a value is written out, when it is not a plain number (money). */
  format?: (value: number) => string;
  /** False when no table with every value follows the chart. */
  table?: boolean;
}>) {
  const theme = useChartTheme();
  const [ref, measured] = useWidth<HTMLDivElement>();
  const [active, setActive] = useState<number | null>(null);

  const width = Math.max(measured, 320);
  const plotWidth = width - MARGIN.left - MARGIN.right;
  const count = rows.length;
  const values = rows.map((row) => Math.max(row.value, 0));
  const whole = values.every((value) => Number.isInteger(value));
  const ticks = niceTicks(Math.max(...values, 0), whole);
  const top = ticks[ticks.length - 1];
  const baseline = MARGIN.top + PLOT_HEIGHT;

  const x = (index: number) =>
    MARGIN.left + (count > 1 ? (index * plotWidth) / (count - 1) : 0);
  const y = (value: number) => baseline - (value / top) * PLOT_HEIGHT;
  const points = values.map((value, index) => `${x(index)},${y(value)}`);
  const line = `M${points.join('L')}`;
  const area = `${line}L${x(count - 1)},${baseline}L${x(0)},${baseline}Z`;

  // As many dates under the axis as fit, counted back from the newest.
  const room = Math.max(1, Math.floor(plotWidth / 76));
  const every = Math.max(1, Math.ceil(count / room));
  const tick = format ?? scaleFormat(top);

  const nearest = (event: PointerEvent<SVGRectElement>) => {
    const box = event.currentTarget.getBoundingClientRect();
    const position = (event.clientX - box.left) / Math.max(box.width, 1);
    setActive(Math.round(position * (count - 1)));
  };
  const step = (event: KeyboardEvent<SVGSVGElement>) => {
    const move = { ArrowLeft: -1, ArrowRight: 1 }[event.key];
    if (move === undefined) {
      return;
    }
    event.preventDefault();
    setActive((now) =>
      Math.min(Math.max((now ?? count - 1) + move, 0), count - 1)
    );
  };

  const last = count - 1;
  const shown = active ?? last;
  return (
    <Box
      ref={ref}
      data-testid='ai-chart-line'
      style={{ position: 'relative', maxWidth: 900 }}
    >
      <svg
        width={width}
        height={HEIGHT}
        role='img'
        aria-label={`${name}, ${count} steps from ${rows[0].label} to ${rows[last].label}. Use the arrow keys to read a step.${table ? ' The table below has every value.' : ''}`}
        // biome-ignore lint/a11y/noNoninteractiveTabindex: the arrow keys read the chart
        tabIndex={0}
        onKeyDown={step}
        onFocus={() => setActive((now) => now ?? last)}
        onBlur={() => setActive(null)}
        style={{ display: 'block', outlineOffset: 2 }}
      >
        {ticks.map((value) => (
          <g key={value}>
            <line
              x1={MARGIN.left}
              x2={MARGIN.left + plotWidth}
              y1={y(value)}
              y2={y(value)}
              stroke={value === 0 ? theme.axis : theme.grid}
              strokeWidth={1}
            />
            <text
              x={MARGIN.left - 8}
              y={y(value)}
              dy='0.32em'
              textAnchor='end'
              fontSize={12}
              fill={theme.inkSoft}
              style={{ fontVariantNumeric: 'tabular-nums' }}
            >
              {tick(value)}
            </text>
          </g>
        ))}
        {rows.map(
          (row, index) =>
            (last - index) % every === 0 && (
              <text
                key={row.label}
                x={x(index)}
                y={baseline + 18}
                textAnchor='middle'
                fontSize={12}
                fill={theme.inkSoft}
              >
                {row.label}
              </text>
            )
        )}
        <path d={area} fill={theme.series[0]} fillOpacity={0.1} />
        <path
          d={line}
          fill='none'
          stroke={theme.series[0]}
          strokeWidth={2}
          strokeLinejoin='round'
          strokeLinecap='round'
        />
        {active !== null && (
          <line
            x1={x(active)}
            x2={x(active)}
            y1={MARGIN.top}
            y2={baseline}
            stroke={theme.axis}
            strokeWidth={1}
          />
        )}
        {/* The dot sits on the step being read: the newest one by default. */}
        <circle
          cx={x(shown)}
          cy={y(values[shown])}
          r={4}
          fill={theme.series[0]}
          strokeWidth={2}
          style={{ stroke: SURFACE }}
        />
        {active === null && (
          <text
            x={x(last) + 10}
            y={y(values[last])}
            dy='0.32em'
            fontSize={12}
            fontWeight={600}
            fill={theme.ink}
          >
            {(format ?? compact)(rows[last].value)}
          </text>
        )}
        <rect
          x={MARGIN.left}
          y={MARGIN.top}
          width={plotWidth}
          height={PLOT_HEIGHT}
          fill='transparent'
          onPointerMove={nearest}
          onPointerDown={nearest}
          onPointerLeave={() => setActive(null)}
        />
      </svg>
      {active !== null && (
        <Box
          data-testid='ai-chart-tip'
          style={{
            position: 'absolute',
            top: 0,
            left: Math.min(Math.max(x(active), 70), width - 70),
            transform: 'translateX(-50%)',
            pointerEvents: 'none',
            background: SURFACE,
            border: `1px solid ${theme.grid}`,
            borderRadius: 6,
            padding: '4px 10px',
            textAlign: 'center',
            whiteSpace: 'nowrap',
            boxShadow: '0 2px 8px rgba(0, 0, 0, 0.12)'
          }}
        >
          <Text size='sm' fw={600}>
            {(format ?? full)(rows[active].value)}
          </Text>
          <Text size='xs' c='dimmed'>
            {rows[active].label}
          </Text>
        </Box>
      )}
    </Box>
  );
}

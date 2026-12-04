import { Box, Text, Tooltip } from '@mantine/core';
import { useState } from 'react';

import type { ReportRow } from '../../api';
import { full, scaleFormat, share, useChartTheme } from './theme';

/** Room kept at the end of a bar for the number at its tip. */
const TIP_ROOM = 72;

/**
 * Groups compared by size: one thin bar per group on a shared baseline, with
 * its number at the tip. Every bar has the same colour, because the groups
 * are told apart by their names, not by colour.
 */
export function BarList({
  rows,
  total,
  tip = 'value'
}: Readonly<{
  rows: ReportRow[];
  /** The whole the bars are parts of, when there is one. */
  total?: number;
  /** What is printed at the tip: the amount, or its share of the whole. */
  tip?: 'value' | 'share';
}>) {
  const theme = useChartTheme();
  const [lit, setLit] = useState<string | null>(null);
  const largest = Math.max(...rows.map((row) => row.value), 0);
  const whole = total !== undefined && total > 0 ? total : 0;
  const short = scaleFormat(largest);

  return (
    <Box
      data-testid='ai-chart-bars'
      style={{
        display: 'grid',
        gridTemplateColumns: 'minmax(96px, max-content) minmax(0, 1fr)',
        columnGap: 12,
        rowGap: 2,
        maxWidth: 820
      }}
    >
      {rows.map((row) => {
        const ratio = largest > 0 ? Math.max(row.value, 0) / largest : 0;
        const part = whole ? share(row.value, whole) : '';
        const label = tip === 'share' && part ? part : short(row.value);
        const detail = part
          ? `${full(row.value)} · ${part} of ${full(whole)}`
          : full(row.value);
        return (
          <Tooltip
            key={row.label}
            position='top-start'
            offset={2}
            events={{ hover: true, focus: true, touch: true }}
            label={
              <span>
                <b>{detail}</b>
                <br />
                {row.label}
              </span>
            }
          >
            <Box
              tabIndex={0}
              data-testid='ai-chart-bar'
              onPointerEnter={() => setLit(row.label)}
              onPointerLeave={() => setLit(null)}
              style={{
                display: 'grid',
                gridTemplateColumns: 'subgrid',
                gridColumn: '1 / -1',
                alignItems: 'center',
                padding: '2px 0',
                borderRadius: 4
              }}
            >
              <Text
                size='sm'
                ta='right'
                truncate
                title={row.label}
                style={{ maxWidth: 260 }}
              >
                {row.label}
              </Text>
              <Box
                style={{
                  display: 'flex',
                  alignItems: 'center',
                  gap: 8,
                  minWidth: 0,
                  borderLeft: `1px solid ${theme.axis}`
                }}
              >
                <Box
                  style={{
                    height: 16,
                    width: `calc((100% - ${TIP_ROOM}px) * ${ratio})`,
                    minWidth: row.value > 0 ? 2 : 0,
                    background: theme.series[0],
                    borderRadius: '0 4px 4px 0',
                    filter: lit === row.label ? 'brightness(1.15)' : undefined
                  }}
                />
                <Text
                  size='sm'
                  fw={500}
                  style={{ fontVariantNumeric: 'tabular-nums' }}
                >
                  {label}
                </Text>
              </Box>
            </Box>
          </Tooltip>
        );
      })}
    </Box>
  );
}

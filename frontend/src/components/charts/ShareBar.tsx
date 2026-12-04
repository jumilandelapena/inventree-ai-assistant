import { Box, Group, Text, Tooltip } from '@mantine/core';

import type { ReportRow } from '../../api';
import { full, SURFACE, share, useChartTheme, useWidth } from './theme';

/** At most this many parts are drawn. More are folded into "Other". */
export const MAX_PARTS = 6;
const OTHER = 'Other';

type Part = { label: string; value: number; color: string; ink: string };

/**
 * One whole split into a few parts: a single bar whose blocks are as wide as
 * their share. Each block prints its share where it fits. The legend under
 * the bar names the blocks and gives their amounts.
 */
export function ShareBar({
  rows,
  total
}: Readonly<{ rows: ReportRow[]; total: number }>) {
  const theme = useChartTheme();
  const [ref, width] = useWidth<HTMLDivElement>();

  const ranked = rows.filter((row) => row.value > 0);
  const kept =
    ranked.length > MAX_PARTS ? ranked.slice(0, MAX_PARTS - 1) : ranked;
  const parts: Part[] = kept.map((row, index) => ({
    label: row.label,
    value: row.value,
    color: theme.series[index],
    ink: theme.seriesInk[index]
  }));
  // Whatever is not drawn on its own is still part of the whole.
  const rest = total - kept.reduce((sum, row) => sum + row.value, 0);
  if (rest > total * 1e-9) {
    parts.push({
      label: OTHER,
      value: rest,
      color: theme.other,
      ink: theme.otherInk
    });
  }
  const gaps = 2 * Math.max(parts.length - 1, 0);

  return (
    <Box data-testid='ai-chart-share' style={{ maxWidth: 820 }}>
      <Box ref={ref} style={{ display: 'flex', gap: 2, height: 28 }}>
        {parts.map((part) => {
          const percent = share(part.value, total);
          const room = ((width - gaps) * part.value) / total;
          // The number is only printed where it fits with air on both sides.
          const fits = room >= percent.length * 7.5 + 14;
          return (
            <Tooltip
              key={part.label}
              events={{ hover: true, focus: true, touch: true }}
              label={
                <span>
                  <b>
                    {full(part.value)} · {percent}
                  </b>
                  <br />
                  {part.label}
                </span>
              }
            >
              <Box
                tabIndex={0}
                data-testid='ai-chart-part'
                aria-label={`${part.label}: ${full(part.value)}, ${percent}`}
                style={{
                  flex: `${part.value} 1 0px`,
                  minWidth: 3,
                  background: part.color,
                  borderRadius: 4,
                  display: 'flex',
                  alignItems: 'center',
                  paddingLeft: fits ? 7 : 0,
                  outlineColor: SURFACE
                }}
              >
                {fits && (
                  <span
                    style={{
                      color: part.ink,
                      fontSize: 12,
                      fontWeight: 600,
                      lineHeight: 1
                    }}
                  >
                    {percent}
                  </span>
                )}
              </Box>
            </Tooltip>
          );
        })}
      </Box>
      <Group gap='md' mt='xs' data-testid='ai-chart-legend'>
        {parts.map((part) => (
          <Group key={part.label} gap={6} wrap='nowrap'>
            <Box
              style={{
                width: 10,
                height: 10,
                borderRadius: 2,
                background: part.color,
                flexShrink: 0
              }}
            />
            <Text size='sm'>{part.label}</Text>
            <Text size='sm' c='dimmed'>
              {full(part.value)}
            </Text>
          </Group>
        ))}
      </Group>
    </Box>
  );
}

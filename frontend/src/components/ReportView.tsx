import {
  Anchor,
  Collapse,
  Group,
  Paper,
  Stack,
  Table,
  Text,
  Title
} from '@mantine/core';
import { IconInfoCircle } from '@tabler/icons-react';
import { useState } from 'react';

import type { ReportAnswer } from '../api';
import { BarList } from './charts/BarList';
import { MAX_PARTS, ShareBar } from './charts/ShareBar';
import { TimeLine } from './charts/TimeLine';
import { full, share } from './charts/theme';

/** A line needs a few points before it shows a course. */
const MIN_LINE_POINTS = 3;

type Form = 'stat' | 'line' | 'share' | 'bars' | 'table';

/**
 * How a report is drawn. The form follows what the numbers are for: one
 * number is shown as a number, a course over time as a line, a whole split
 * into a few parts as one bar, and everything else as bars to compare.
 */
function pickForm(report: ReportAnswer): Form {
  const rows = report.rows ?? [];
  if (!report.group) {
    return 'stat';
  }
  if (report.chart === 'table' || rows.every((row) => row.value <= 0)) {
    return 'table';
  }
  if (report.chart === 'line' && rows.length >= MIN_LINE_POINTS) {
    return 'line';
  }
  const whole = report.total ?? 0;
  if (report.chart === 'share' && whole > 0) {
    // A few parts read at a glance in one bar. Many parts are easier to
    // compare side by side.
    return (report.groups ?? rows.length) <= MAX_PARTS ? 'share' : 'bars';
  }
  return 'bars';
}

/** A report: its title, the chart that fits it, and every number in a table. */
export function ReportView({ report }: Readonly<{ report: ReportAnswer }>) {
  const [tableOpen, setTableOpen] = useState(false);
  const rows = report.rows ?? [];
  const form = pickForm(report);
  const whole = report.total ?? 0;
  const groups = report.groups ?? rows.length;
  const overTime = report.chart === 'line';
  // Shares only mean something for parts that add up to a whole.
  const withShare = whole > 0 && !overTime && form !== 'stat';
  const measure = report.measure ?? 'Value';

  return (
    <Paper withBorder p='md' data-testid='ai-report' data-form={form}>
      <Stack gap='md'>
        <Stack gap={0}>
          <Title order={4}>{report.title || measure}</Title>
          <Text size='sm' c='dimmed'>
            From {full(report.records ?? 0)}{' '}
            {report.records === 1 ? 'record' : 'records'}
          </Text>
        </Stack>

        {form === 'stat' && (
          <Text
            fw={600}
            lh={1.1}
            style={{ fontSize: 48 }}
            data-testid='ai-report-stat'
          >
            {full(rows[0]?.value ?? 0)}
          </Text>
        )}
        {form === 'line' && <TimeLine rows={rows} name={measure} />}
        {form === 'share' && <ShareBar rows={rows} total={whole} />}
        {form === 'bars' && (
          <BarList
            rows={rows}
            total={withShare ? whole : undefined}
            tip={report.chart === 'share' ? 'share' : 'value'}
          />
        )}

        {!overTime && groups > rows.length && (
          <Text size='xs' c='dimmed' data-testid='ai-report-cut'>
            Showing {rows.length} of {full(groups)} groups.
          </Text>
        )}
        {report.cut && (
          <Text size='xs' c='dimmed' data-testid='ai-report-cut'>
            Showing the newest {rows.length} {report.steps ?? 'step'}s. Ask for
            a period, such as "in the last 365 days", to see another stretch.
          </Text>
        )}
        {report.caution && (
          <Group gap={6} wrap='nowrap' align='flex-start'>
            <IconInfoCircle size={16} style={{ flexShrink: 0, marginTop: 2 }} />
            <Text size='xs' c='dimmed' data-testid='ai-report-caution'>
              {report.caution}
            </Text>
          </Group>
        )}

        {form !== 'stat' && form !== 'table' && (
          <Anchor
            component='button'
            type='button'
            size='sm'
            style={{ alignSelf: 'flex-start' }}
            aria-expanded={tableOpen}
            onClick={() => setTableOpen((open) => !open)}
          >
            {tableOpen ? 'Hide the table' : 'Show the numbers as a table'}
          </Anchor>
        )}
        {form !== 'stat' && (
          <Collapse expanded={tableOpen || form === 'table'}>
            <Table
              verticalSpacing={4}
              data-testid='ai-report-table'
              style={{ maxWidth: 560 }}
            >
              <Table.Thead>
                <Table.Tr>
                  <Table.Th>{report.group}</Table.Th>
                  <Table.Th style={{ textAlign: 'right' }}>{measure}</Table.Th>
                  {withShare && (
                    <Table.Th style={{ textAlign: 'right' }}>Share</Table.Th>
                  )}
                </Table.Tr>
              </Table.Thead>
              <Table.Tbody>
                {rows.map((row) => (
                  <Table.Tr key={row.label} data-testid='ai-report-row'>
                    <Table.Td>{row.label}</Table.Td>
                    <Table.Td
                      style={{
                        textAlign: 'right',
                        fontVariantNumeric: 'tabular-nums'
                      }}
                    >
                      {full(row.value)}
                    </Table.Td>
                    {withShare && (
                      <Table.Td
                        style={{
                          textAlign: 'right',
                          fontVariantNumeric: 'tabular-nums'
                        }}
                      >
                        {share(row.value, whole)}
                      </Table.Td>
                    )}
                  </Table.Tr>
                ))}
              </Table.Tbody>
              {report.total !== undefined && (
                <Table.Tfoot>
                  <Table.Tr>
                    <Table.Th>
                      {report.cut
                        ? 'Total, all time'
                        : groups > rows.length && !overTime
                          ? 'Total, all groups'
                          : 'Total'}
                    </Table.Th>
                    <Table.Th
                      style={{
                        textAlign: 'right',
                        fontVariantNumeric: 'tabular-nums'
                      }}
                    >
                      {full(report.total)}
                    </Table.Th>
                    {withShare && <Table.Th />}
                  </Table.Tr>
                </Table.Tfoot>
              )}
            </Table>
          </Collapse>
        )}
      </Stack>
    </Paper>
  );
}

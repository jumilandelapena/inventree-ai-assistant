import type { InvenTreePluginContext } from '@inventreedb/ui';
import {
  Alert,
  Badge,
  Box,
  Group,
  Loader,
  NativeSelect,
  Progress,
  SegmentedControl,
  SimpleGrid,
  Stack,
  Table,
  Text
} from '@mantine/core';
import { IconAlertTriangle } from '@tabler/icons-react';
import { useEffect, useState } from 'react';

import {
  errorMessage,
  getStatus,
  getUsage,
  type Status,
  type Usage
} from './api';
import { TimeLine } from './components/charts/TimeLine';
import { compact, share, useChartTheme } from './components/charts/theme';

/** From this part of the budget on, the meter warns. */
const NEARLY = 0.8;
// Status colours: the same on the light and on the dark background, and never
// used for anything else. They always come with a symbol and words.
const WARNING = '#fbb315';
const CRITICAL = '#dc3c3d';

const MONTH_NAME = new Intl.DateTimeFormat(undefined, {
  month: 'long',
  year: 'numeric',
  timeZone: 'UTC'
});
const DAY_NAME = new Intl.DateTimeFormat(undefined, {
  month: 'short',
  day: 'numeric',
  timeZone: 'UTC'
});

/** "2026-12" as "December 2026". */
function monthName(key: string): string {
  return MONTH_NAME.format(new Date(`${key}-01T00:00:00Z`));
}

/** "2026-12-06" as "Dec 6". */
function dayName(day: string): string {
  return DAY_NAME.format(new Date(`${day}T00:00:00Z`));
}

/** An amount of money. Less than a cent keeps four decimals: one call can cost that little. */
function money(value: string | number | null): string {
  if (value === null) {
    return 'no price';
  }
  const amount = Number(value);
  if (amount === 0) {
    return '$0.00';
  }
  const digits = Math.abs(amount) >= 0.01 ? 2 : 4;
  return `$${amount.toLocaleString(undefined, {
    minimumFractionDigits: digits,
    maximumFractionDigits: digits
  })}`;
}

function count(value: number): string {
  return Number(value ?? 0).toLocaleString();
}

/** One number with its name, and a line about it when there is something to say. */
function Tile({
  label,
  value,
  note,
  testId
}: Readonly<{ label: string; value: string; note?: string; testId: string }>) {
  return (
    <Box
      data-testid={testId}
      style={{
        border: '1px solid var(--mantine-color-default-border)',
        borderRadius: 8,
        padding: '10px 14px'
      }}
    >
      <Text size='xs' c='dimmed'>
        {label}
      </Text>
      <Text fw={600} size='xl' lh={1.3}>
        {value}
      </Text>
      {note && (
        <Text size='xs' c='dimmed'>
          {note}
        </Text>
      )}
    </Box>
  );
}

/** How much of the monthly budget is used: one thin bar, and the same in words. */
function BudgetMeter({
  spent,
  cap,
  reached
}: Readonly<{ spent: number; cap: number; reached: boolean }>) {
  const theme = useChartTheme();
  const ratio = Math.min(Math.max(spent / cap, 0), 1);
  const nearly = !reached && ratio >= NEARLY;
  const fill = reached ? CRITICAL : nearly ? WARNING : theme.series[0];
  return (
    <Stack gap={6} data-testid='ai-budget' maw={520}>
      <Group justify='space-between' gap='xs'>
        <Text size='sm' fw={600}>
          Budget of this month
        </Text>
        <Text size='sm'>
          {money(spent)} of {money(cap)} · {share(spent, cap) || '0%'} used
        </Text>
      </Group>
      <Progress
        value={ratio * 100}
        size={8}
        radius={4}
        color={fill}
        aria-label='Part of the monthly budget that is used'
        aria-valuetext={`${money(spent)} of ${money(cap)}`}
        // The track is a lighter step of the fill, so the state reads on the whole bar.
        styles={{
          root: { background: `color-mix(in srgb, ${fill} 22%, transparent)` }
        }}
      />
      {nearly && (
        <Group gap={6} wrap='nowrap' data-testid='ai-budget-nearly'>
          <IconAlertTriangle size={16} aria-hidden />
          <Text size='sm'>
            Nearly used up. Calls stop when the budget is reached.
          </Text>
        </Group>
      )}
    </Stack>
  );
}

type Measure = 'calls' | 'cost';

/** Shown on the plugin's page in the Admin Center: status, and the usage of a month. */
function PluginSettingsDisplay({
  context
}: Readonly<{ context: InvenTreePluginContext }>) {
  const [status, setStatus] = useState<Status | null>(null);
  const [usage, setUsage] = useState<Usage | null>(null);
  const [month, setMonth] = useState<string | undefined>(undefined);
  const [measure, setMeasure] = useState<Measure>('calls');
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let current = true;
    getStatus(context.api)
      .then((data) => current && setStatus(data))
      .catch((err) => current && setError(errorMessage(err)));
    return () => {
      current = false;
    };
  }, [context.api]);

  const enabled = status?.enabled ?? false;
  useEffect(() => {
    if (!enabled) {
      return;
    }
    let current = true;
    getUsage(context.api, month)
      .then((data) => current && setUsage(data))
      .catch((err) => current && setError(errorMessage(err)));
    return () => {
      current = false;
    };
  }, [context.api, enabled, month]);

  if (error) {
    return (
      <Alert color='red' title='Could not load the AI status'>
        {error}
      </Alert>
    );
  }
  if (!status) {
    return <Loader size='sm' />;
  }
  if (!status.enabled) {
    return (
      <Alert color='gray' title='The AI assistant is switched off'>
        Turn on "Enable the AI assistant" in the plugin settings to use it.
      </Alert>
    );
  }

  const cap = Number(usage?.budget.cap_usd ?? 0);
  const spent = Number(usage?.budget.spent_usd ?? 0);
  const totals = usage?.totals;
  const cost = Number(totals?.cost_usd ?? 0);
  const input =
    (totals?.input_tokens ?? 0) +
    (totals?.cache_write_tokens ?? 0) +
    (totals?.cache_read_tokens ?? 0);
  const shown: Measure = cost > 0 ? measure : 'calls';
  const days = (usage?.by_day ?? []).map((day) => ({
    label: dayName(day.day),
    value: shown === 'cost' ? Number(day.cost_usd) : day.calls
  }));
  const anyFailed = (totals?.failed ?? 0) > 0;

  return (
    <Stack gap='md' data-testid='ai-settings'>
      <Group gap='xs'>
        <Text fw={600}>InvenTree AI Assistant {status.version}</Text>
        <Badge
          variant='light'
          color={status.backend === 'mock' ? 'gray' : 'blue'}
        >
          {status.backend === 'mock' ? 'Mock backend' : status.model}
        </Badge>
      </Group>
      {status.backend === 'mock' && (
        <Alert color='blue' title='Running on the mock backend'>
          No Claude API key is set, so answers come from built-in rules. They
          are free and work offline. Add a key in the plugin settings for real
          answers.
        </Alert>
      )}
      {usage && totals && (
        <Stack gap='md' data-testid='ai-usage'>
          <Group justify='space-between' align='flex-end'>
            <Text fw={600} data-testid='ai-usage-title'>
              Usage in {monthName(usage.month_key)}
            </Text>
            {usage.months.length > 1 && (
              <NativeSelect
                size='xs'
                aria-label='Month'
                data-testid='ai-usage-month'
                value={usage.month_key}
                data={usage.months.map((key) => ({
                  value: key,
                  label: monthName(key)
                }))}
                onChange={(event) => setMonth(event.currentTarget.value)}
              />
            )}
          </Group>

          <SimpleGrid cols={{ base: 2, md: 4 }} spacing='sm' maw={900}>
            <Tile
              testId='ai-usage-calls'
              label='Calls of the model'
              value={count(totals.calls)}
              note={
                anyFailed
                  ? `${count(totals.failed)} did not end in an answer`
                  : undefined
              }
            />
            <Tile
              testId='ai-usage-cost'
              label='Spent'
              value={money(totals.cost_usd)}
              note={
                totals.unpriced > 0
                  ? `${count(totals.unpriced)} calls have no price in the price table`
                  : status.backend === 'mock' && cost === 0
                    ? 'The mock is free'
                    : undefined
              }
            />
            <Tile
              testId='ai-usage-input'
              label='Input tokens'
              value={compact(input)}
              note={
                totals.cached_share !== null && totals.cache_read_tokens > 0
                  ? `${share(totals.cache_read_tokens, input)} read from the prompt cache`
                  : undefined
              }
            />
            <Tile
              testId='ai-usage-output'
              label='Output tokens'
              value={compact(totals.output_tokens)}
            />
          </SimpleGrid>

          {usage.budget.reached && (
            <Alert
              color='red'
              icon={<IconAlertTriangle size={18} />}
              title='Monthly budget reached'
              data-testid='ai-budget-reached'
            >
              Calls of the model are paused until next month, or until the
              budget is raised in the plugin settings.
            </Alert>
          )}
          {cap > 0 ? (
            <BudgetMeter
              spent={spent}
              cap={cap}
              reached={usage.budget.reached}
            />
          ) : (
            <Text size='sm' c='dimmed' data-testid='ai-budget-none'>
              No monthly budget is set. Set "Monthly budget" in the plugin
              settings to stop calls at an amount.
            </Text>
          )}

          {totals.calls > 0 && days.length > 1 && (
            <Stack gap={4} data-testid='ai-usage-days'>
              <Group justify='space-between' maw={900}>
                <Text size='sm' fw={600}>
                  {shown === 'cost' ? 'Cost per day' : 'Calls per day'}
                </Text>
                {cost > 0 && (
                  <SegmentedControl
                    size='xs'
                    aria-label='What the chart shows'
                    value={shown}
                    onChange={(value) => setMeasure(value as Measure)}
                    data={[
                      { value: 'calls', label: 'Calls' },
                      { value: 'cost', label: 'Cost' }
                    ]}
                  />
                )}
              </Group>
              <TimeLine
                rows={days}
                name={shown === 'cost' ? 'Cost per day' : 'Calls per day'}
                format={shown === 'cost' ? money : undefined}
                table={false}
              />
            </Stack>
          )}

          {usage.by_feature.length > 0 ? (
            <Table striped withTableBorder data-testid='ai-usage-table'>
              <Table.Thead style={{ whiteSpace: 'nowrap' }}>
                <Table.Tr>
                  <Table.Th>Feature</Table.Th>
                  <Table.Th>Model</Table.Th>
                  <Table.Th ta='right'>Calls</Table.Th>
                  {anyFailed && <Table.Th ta='right'>No answer</Table.Th>}
                  <Table.Th ta='right'>Input tokens</Table.Th>
                  <Table.Th ta='right'>From the cache</Table.Th>
                  <Table.Th ta='right'>Output tokens</Table.Th>
                  <Table.Th ta='right'>Cost</Table.Th>
                </Table.Tr>
              </Table.Thead>
              <Table.Tbody style={{ fontVariantNumeric: 'tabular-nums' }}>
                {usage.by_feature.map((row) => (
                  <Table.Tr
                    key={`${row.feature}-${row.backend}-${row.llm_model}`}
                  >
                    <Table.Td>{row.title}</Table.Td>
                    <Table.Td style={{ whiteSpace: 'nowrap' }}>
                      {row.llm_model}
                    </Table.Td>
                    <Table.Td ta='right'>{count(row.calls)}</Table.Td>
                    {anyFailed && (
                      <Table.Td ta='right'>{count(row.failed)}</Table.Td>
                    )}
                    <Table.Td ta='right'>
                      {count(
                        row.input_tokens +
                          row.cache_write_tokens +
                          row.cache_read_tokens
                      )}
                    </Table.Td>
                    <Table.Td ta='right'>
                      {count(row.cache_read_tokens)}
                    </Table.Td>
                    <Table.Td ta='right'>{count(row.output_tokens)}</Table.Td>
                    <Table.Td ta='right'>{money(row.cost_usd)}</Table.Td>
                  </Table.Tr>
                ))}
              </Table.Tbody>
            </Table>
          ) : (
            <Text size='sm' c='dimmed' data-testid='ai-usage-empty'>
              No calls of the model in this month.
            </Text>
          )}

          {usage.outcomes.length > 0 && (
            <Text size='sm' c='dimmed' data-testid='ai-usage-outcomes'>
              How the calls ended:{' '}
              {usage.outcomes
                .map((row) => `${row.label} ${count(row.calls)}`)
                .join(' · ')}
            </Text>
          )}
        </Stack>
      )}
    </Stack>
  );
}

// Called by InvenTree to render the extra content on the plugin's admin page.
export function RenderPluginSettings(context: InvenTreePluginContext) {
  return <PluginSettingsDisplay context={context} />;
}

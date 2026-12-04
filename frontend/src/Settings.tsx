import type { InvenTreePluginContext } from '@inventreedb/ui';
import { Alert, Badge, Group, Loader, Stack, Table, Text } from '@mantine/core';
import { useEffect, useState } from 'react';

import {
  errorMessage,
  getStatus,
  getUsage,
  type Status,
  type Usage
} from './api';

function dollars(value: string | number | null): string {
  if (value === null) {
    return 'no price';
  }
  return `$${Number(value).toFixed(4)}`;
}

function count(value: number): string {
  return Number(value ?? 0).toLocaleString();
}

/** Shown on the plugin's page in the Admin Center: status and this month's usage. */
function PluginSettingsDisplay({
  context
}: Readonly<{ context: InvenTreePluginContext }>) {
  const [status, setStatus] = useState<Status | null>(null);
  const [usage, setUsage] = useState<Usage | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let current = true;
    getStatus(context.api)
      .then((data) => {
        if (!current) {
          return null;
        }
        setStatus(data);
        return data.enabled ? getUsage(context.api) : null;
      })
      .then((data) => current && data && setUsage(data))
      .catch((err) => current && setError(errorMessage(err)));
    return () => {
      current = false;
    };
  }, [context.api]);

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
        Turn on "Enable the AI assistant" below to use it.
      </Alert>
    );
  }

  const cap = Number(usage?.budget.cap_usd ?? 0);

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
          are free and work offline. Add a key below for real answers.
        </Alert>
      )}
      {usage && (
        <Stack gap='xs'>
          <Text fw={600}>Usage since {usage.month}</Text>
          <Text size='sm'>
            {count(usage.totals.calls)} calls, {dollars(usage.totals.cost_usd)}{' '}
            spent
            {cap > 0
              ? ` of a $${cap.toFixed(2)} monthly budget.`
              : ' (no budget set).'}
          </Text>
          {usage.budget.reached && (
            <Alert color='yellow' title='Monthly budget reached'>
              Model calls are paused until next month or until the budget is
              raised.
            </Alert>
          )}
          {usage.by_feature.length > 0 && (
            <Table striped withTableBorder data-testid='ai-usage-table'>
              <Table.Thead>
                <Table.Tr>
                  <Table.Th>Feature</Table.Th>
                  <Table.Th>Model</Table.Th>
                  <Table.Th ta='right'>Calls</Table.Th>
                  <Table.Th ta='right'>Input tokens</Table.Th>
                  <Table.Th ta='right'>Cached input</Table.Th>
                  <Table.Th ta='right'>Output tokens</Table.Th>
                  <Table.Th ta='right'>Cost</Table.Th>
                </Table.Tr>
              </Table.Thead>
              <Table.Tbody>
                {usage.by_feature.map((row) => (
                  <Table.Tr
                    key={`${row.feature}-${row.backend}-${row.llm_model}`}
                  >
                    <Table.Td>{row.feature}</Table.Td>
                    <Table.Td>{row.llm_model}</Table.Td>
                    <Table.Td ta='right'>{count(row.calls)}</Table.Td>
                    <Table.Td ta='right'>{count(row.input_tokens)}</Table.Td>
                    <Table.Td ta='right'>
                      {count(row.cache_read_tokens)}
                    </Table.Td>
                    <Table.Td ta='right'>{count(row.output_tokens)}</Table.Td>
                    <Table.Td ta='right'>{dollars(row.cost_usd)}</Table.Td>
                  </Table.Tr>
                ))}
              </Table.Tbody>
            </Table>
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

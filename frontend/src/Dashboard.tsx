import {
  checkPluginVersion,
  type InvenTreePluginContext
} from '@inventreedb/ui';
import { Badge, Group, Loader, Stack, Text } from '@mantine/core';
import { useEffect, useState } from 'react';

import { errorMessage, getStatus, type Status } from './api';

/** Dashboard widget: which backend answers, and what is waiting for a decision. */
function InvenTreeAIDashboardItem({
  context
}: Readonly<{ context: InvenTreePluginContext }>) {
  const [status, setStatus] = useState<Status | null>(null);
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

  if (error) {
    return (
      <Text size='sm' c='red'>
        {error}
      </Text>
    );
  }
  if (!status) {
    return <Loader size='sm' />;
  }

  const pending = status.pending_proposals ?? 0;
  const active = status.features.filter((feature) => feature.enabled).length;

  return (
    <Stack gap='xs' data-testid='ai-dashboard'>
      <Group gap='xs'>
        <Text fw={600}>AI Assistant</Text>
        <Badge
          variant='light'
          color={status.backend === 'mock' ? 'gray' : 'blue'}
        >
          {status.backend === 'mock' ? 'Mock backend' : status.model}
        </Badge>
      </Group>
      <Text size='sm'>
        {pending === 1
          ? '1 suggestion is waiting for a decision.'
          : `${pending} suggestions are waiting for a decision.`}
      </Text>
      <Text size='sm' c='dimmed'>
        {active} of {status.features.length} features switched on.
        {status.backend === 'mock' &&
          ' Add a Claude API key in the plugin settings for real answers.'}
      </Text>
      {status.budget_reached && (
        <Text size='sm' c='orange'>
          The monthly budget has been reached.
        </Text>
      )}
    </Stack>
  );
}

// Called by InvenTree to render the dashboard item.
export function RenderInvenTreeAIDashboardItem(
  context: InvenTreePluginContext
) {
  checkPluginVersion(context);
  return <InvenTreeAIDashboardItem context={context} />;
}

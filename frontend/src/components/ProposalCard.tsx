import {
  Badge,
  Button,
  Card,
  Group,
  Stack,
  Text,
  Textarea
} from '@mantine/core';
import { IconCheck, IconX } from '@tabler/icons-react';
import { useState } from 'react';

import type { Proposal } from '../api';

const LABELS: Record<string, string> = {
  description: 'Description',
  keywords: 'Keywords'
};

/** Fields are shown in this order (the stored JSON does not keep one). */
const ORDER = ['description', 'keywords'];

function position(field: string): number {
  const index = ORDER.indexOf(field);
  return index === -1 ? ORDER.length : index;
}

const LIMITS: Record<string, number> = {
  description: 250,
  keywords: 250
};

const CONFIDENCE_COLOR: Record<string, string> = {
  high: 'green',
  medium: 'yellow',
  low: 'gray'
};

function label(field: string): string {
  return LABELS[field] ?? field;
}

/**
 * One suggestion: the current value next to the suggested one.
 * The suggested text can be edited before it is approved.
 */
export function ProposalCard({
  proposal,
  busy,
  onApprove,
  onReject
}: Readonly<{
  proposal: Proposal;
  busy: boolean;
  onApprove: (payload: Record<string, string>) => void;
  onReject: () => void;
}>) {
  const [values, setValues] = useState<Record<string, string>>(
    proposal.payload
  );
  const fields = Object.keys(proposal.payload).sort(
    (a, b) => position(a) - position(b) || a.localeCompare(b)
  );
  const tooLong = fields.some(
    (field) => (values[field] ?? '').length > (LIMITS[field] ?? 250)
  );

  return (
    <Card withBorder padding='md' data-testid='ai-proposal'>
      <Stack gap='sm'>
        <Group justify='space-between' wrap='nowrap'>
          <Text fw={600}>Suggestion</Text>
          {proposal.confidence && (
            <Badge
              variant='light'
              color={CONFIDENCE_COLOR[proposal.confidence] ?? 'gray'}
            >
              {proposal.confidence} confidence
            </Badge>
          )}
        </Group>
        {proposal.summary && (
          <Text size='sm' c='dimmed'>
            {proposal.summary}
          </Text>
        )}
        {fields.map((field) => (
          <Stack gap={4} key={field}>
            <Text size='sm' fw={500}>
              {label(field)}
            </Text>
            <Text size='sm' c='dimmed'>
              Now: {proposal.current[field] || '(empty)'}
            </Text>
            <Textarea
              aria-label={`Suggested ${label(field).toLowerCase()}`}
              autosize
              minRows={1}
              maxRows={4}
              disabled={busy || !proposal.can_decide}
              value={values[field] ?? ''}
              error={
                (values[field] ?? '').length > (LIMITS[field] ?? 250)
                  ? `At most ${LIMITS[field] ?? 250} characters`
                  : undefined
              }
              onChange={(event) =>
                setValues({ ...values, [field]: event.currentTarget.value })
              }
            />
          </Stack>
        ))}
        {proposal.can_decide ? (
          <Group justify='flex-end'>
            <Button
              variant='default'
              leftSection={<IconX size={16} />}
              disabled={busy}
              onClick={onReject}
            >
              Reject
            </Button>
            <Button
              color='green'
              leftSection={<IconCheck size={16} />}
              loading={busy}
              disabled={tooLong}
              onClick={() => onApprove(values)}
            >
              Approve and save
            </Button>
          </Group>
        ) : (
          <Text size='sm' c='dimmed'>
            You need permission to edit this record to approve the suggestion.
          </Text>
        )}
      </Stack>
    </Card>
  );
}

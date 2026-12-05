import {
  Badge,
  Button,
  Card,
  Checkbox,
  Group,
  Stack,
  Text,
  Textarea,
  TextInput
} from '@mantine/core';
import { IconArrowRight, IconCheck, IconX } from '@tabler/icons-react';
import { useState } from 'react';

import type { Decision, Proposal, ProposalRow } from '../api';

const CONFIDENCE_COLOR: Record<string, string> = {
  high: 'green',
  medium: 'yellow',
  low: 'gray'
};

/** Kinds of suggestion where approving does something other than saving. */
const APPROVE_LABEL: Record<string, string> = {
  'bom.import': 'Approve and open import',
  'purchase_order.create': 'Approve and create draft order',
  'sales_order.create': 'Approve and create draft order',
  'supplier_part.create': 'Approve and add supplier parts',
  'return_order.triage': 'Approve and set outcomes',
  'purchase_order.receive': 'Approve and receive'
};

/** What a person lacks when a suggestion is shown but cannot be approved. */
const NEEDS: Record<string, string> = {
  'purchase_order.create': 'add purchase orders',
  'sales_order.create': 'add sales orders',
  'supplier_part.create': 'add supplier parts',
  'purchase_order.receive': 'receive purchase orders'
};

/** Up to this many characters a value is a number or a code, not a text. */
const SHORT_VALUE = 20;

/** A row whose value is short gets a small field next to its label. */
function isShort(row: ProposalRow): boolean {
  return row.editable && row.limit !== null && row.limit <= SHORT_VALUE;
}

function tooLong(row: ProposalRow, value: string): boolean {
  return row.limit !== null && value.length > row.limit;
}

/**
 * One suggestion, row by row: what is there now next to what is suggested.
 * Editable rows can be changed, optional rows can be left out, and only then
 * is the suggestion approved or rejected.
 */
export function ProposalCard({
  proposal,
  busy,
  onApprove,
  onReject
}: Readonly<{
  proposal: Proposal;
  busy: boolean;
  onApprove: (decision: Decision) => void;
  onReject: () => void;
}>) {
  const [values, setValues] = useState<Record<string, string>>(() =>
    Object.fromEntries(
      proposal.rows
        .filter((row) => row.editable)
        .map((row) => [row.key, row.proposed])
    )
  );
  const [skipped, setSkipped] = useState<string[]>([]);

  const locked = busy || !proposal.can_decide;
  const included = proposal.rows.filter((row) => !skipped.includes(row.key));
  const invalid =
    included.length === 0 ||
    included.some((row) => row.editable && tooLong(row, values[row.key] ?? ''));

  const toggle = (key: string, include: boolean) =>
    setSkipped(include ? skipped.filter((k) => k !== key) : [...skipped, key]);

  const approve = () => {
    // Only what the person changed is sent. The rest stays as suggested.
    const edited: Record<string, string> = {};
    for (const row of included) {
      if (row.editable && values[row.key] !== row.proposed) {
        edited[row.key] = values[row.key];
      }
    }
    onApprove({ values: edited, skip: skipped });
  };

  return (
    <Card withBorder padding='md' data-testid='ai-proposal'>
      <Stack gap='sm'>
        <Group justify='space-between' wrap='nowrap' align='flex-start'>
          <Text fw={600}>{proposal.title || 'Suggestion'}</Text>
          {proposal.confidence && (
            <Badge
              variant='light'
              style={{ flexShrink: 0 }}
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
        {proposal.rows.map((row) => {
          const use = !skipped.includes(row.key);
          const value = values[row.key] ?? '';
          const label = row.optional ? (
            <Checkbox
              size='sm'
              fw={500}
              label={row.label}
              aria-label={`Include ${row.label.toLowerCase()}`}
              checked={use}
              disabled={locked}
              onChange={(event) => toggle(row.key, event.currentTarget.checked)}
            />
          ) : (
            <Text size='sm' fw={500}>
              {row.label}
            </Text>
          );
          if (isShort(row)) {
            return (
              <Stack gap={2} key={row.key} data-testid={`ai-row-${row.key}`}>
                <Group justify='space-between' wrap='nowrap' gap='md'>
                  {label}
                  <TextInput
                    aria-label={`Suggested ${row.label.toLowerCase()}`}
                    size='xs'
                    w={110}
                    style={{ flexShrink: 0 }}
                    disabled={locked || !use}
                    value={value}
                    error={use && tooLong(row, value)}
                    onChange={(event) =>
                      setValues({
                        ...values,
                        [row.key]: event.currentTarget.value
                      })
                    }
                  />
                </Group>
                {row.note && (
                  <Text size='xs' c='dimmed' fs='italic'>
                    {row.note}
                  </Text>
                )}
              </Stack>
            );
          }
          return (
            <Stack gap={4} key={row.key} data-testid={`ai-row-${row.key}`}>
              {label}
              {row.current !== null && (
                <Text size='sm' c='dimmed'>
                  Now: {row.current || '(empty)'}
                </Text>
              )}
              {row.editable ? (
                <Textarea
                  aria-label={`Suggested ${row.label.toLowerCase()}`}
                  autosize
                  minRows={1}
                  maxRows={4}
                  disabled={locked || !use}
                  value={value}
                  error={
                    use && tooLong(row, value)
                      ? `At most ${row.limit} characters`
                      : undefined
                  }
                  onChange={(event) =>
                    setValues({
                      ...values,
                      [row.key]: event.currentTarget.value
                    })
                  }
                />
              ) : (
                <Group gap={6} wrap='nowrap' c={use ? undefined : 'dimmed'}>
                  <IconArrowRight size={14} style={{ flexShrink: 0 }} />
                  <Text size='sm' fw={500}>
                    {row.proposed}
                  </Text>
                </Group>
              )}
              {row.note && (
                <Text size='xs' c='dimmed' fs='italic'>
                  {row.note}
                </Text>
              )}
            </Stack>
          );
        })}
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
              disabled={invalid}
              onClick={approve}
            >
              {APPROVE_LABEL[proposal.kind] ?? 'Approve and save'}
            </Button>
          </Group>
        ) : (
          <Text size='sm' c='dimmed'>
            {NEEDS[proposal.kind]
              ? `You need permission to ${NEEDS[proposal.kind]} to approve this.`
              : 'You need permission to edit this record to approve the suggestion.'}
          </Text>
        )}
      </Stack>
    </Card>
  );
}

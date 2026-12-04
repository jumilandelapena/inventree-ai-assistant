import type { InvenTreePluginContext } from '@inventreedb/ui';
import { Badge, Group, Stack, Text } from '@mantine/core';

import type { Match } from '../api';
import { PartLink } from './PartLink';

const VERDICTS: Record<string, { label: string; color: string }> = {
  duplicate: { label: 'Likely duplicate', color: 'red' },
  variant: { label: 'Variant', color: 'yellow' },
  different: { label: 'Different part', color: 'gray' },
  unknown: { label: 'Not judged', color: 'gray' },
  'drop-in': { label: 'Drop-in', color: 'green' },
  close: { label: 'Close', color: 'teal' },
  partial: { label: 'Needs a check', color: 'yellow' }
};

/** Parts the duplicate or alternatives check looked at, each with its verdict. */
export function MatchList({
  context,
  matches
}: Readonly<{ context: InvenTreePluginContext; matches: Match[] }>) {
  return (
    <Stack gap='xs' data-testid='ai-matches'>
      {matches.map((match) => {
        const verdict = VERDICTS[match.verdict] ?? VERDICTS.unknown;
        return (
          <Stack
            gap={2}
            key={match.part_id}
            data-testid='ai-match'
            data-verdict={match.verdict}
          >
            <Group gap='xs' wrap='wrap'>
              <PartLink
                context={context}
                partId={match.part_id}
                name={match.name}
              />
              <Badge variant='light' color={verdict.color}>
                {verdict.label}
              </Badge>
              {match.linked && (
                <Badge variant='outline' color='gray'>
                  Already linked
                </Badge>
              )}
              {!match.active && (
                <Badge variant='outline' color='gray'>
                  Inactive
                </Badge>
              )}
              <Text size='xs' c='dimmed'>
                {Math.round(match.similarity * 100)}% similar text
                {match.in_stock !== undefined &&
                  ` · ${match.in_stock} in stock`}
              </Text>
            </Group>
            <Text size='sm' c='dimmed'>
              {match.reasoning}
            </Text>
          </Stack>
        );
      })}
    </Stack>
  );
}

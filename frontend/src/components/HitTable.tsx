import type { InvenTreePluginContext } from '@inventreedb/ui';
import { Badge, Group, Paper, Stack, Table, Text } from '@mantine/core';

import { PartLink } from './PartLink';

/** A part in a result list, with the reason it is there. */
export type Hit = {
  part_id: number;
  name: string;
  description: string;
  category: string;
  active: boolean;
  reason: string;
  in_stock: number;
};

/** Parts that were found, each with its category, stock and the reason it matches. */
export function HitTable({
  context,
  hits,
  why = 'Why it matches',
  rowTestId = 'ai-search-hit'
}: Readonly<{
  context: InvenTreePluginContext;
  hits: Hit[];
  why?: string;
  rowTestId?: string;
}>) {
  return (
    <Paper withBorder>
      <Table verticalSpacing='xs' highlightOnHover>
        <Table.Thead>
          <Table.Tr>
            <Table.Th>Part</Table.Th>
            <Table.Th>Category</Table.Th>
            <Table.Th style={{ textAlign: 'right' }}>In stock</Table.Th>
            <Table.Th>{why}</Table.Th>
          </Table.Tr>
        </Table.Thead>
        <Table.Tbody>
          {hits.map((hit) => (
            <Table.Tr key={hit.part_id} data-testid={rowTestId}>
              <Table.Td>
                <Stack gap={0}>
                  <Group gap='xs'>
                    <PartLink
                      context={context}
                      partId={hit.part_id}
                      name={hit.name}
                    />
                    {!hit.active && (
                      <Badge variant='outline' color='gray' size='sm'>
                        Inactive
                      </Badge>
                    )}
                  </Group>
                  <Text size='xs' c='dimmed'>
                    {hit.description}
                  </Text>
                </Stack>
              </Table.Td>
              <Table.Td>
                <Text size='sm'>{hit.category}</Text>
              </Table.Td>
              <Table.Td style={{ textAlign: 'right' }}>
                <Text size='sm'>{hit.in_stock}</Text>
              </Table.Td>
              <Table.Td>
                <Text size='sm'>{hit.reason}</Text>
              </Table.Td>
            </Table.Tr>
          ))}
        </Table.Tbody>
      </Table>
    </Paper>
  );
}

import {
  getDetailUrl,
  type InvenTreePluginContext,
  type ModelType,
  navigateToLink
} from '@inventreedb/ui';
import { Anchor, Paper, Table, Text } from '@mantine/core';

import type { AnswerColumn, AnswerRow } from '../api';
import { full } from './charts/theme';

function cellText(column: AnswerColumn, cell: AnswerRow['cells'][number]) {
  if (cell === null || cell === '') {
    return null;
  }
  if (typeof cell === 'boolean') {
    return cell ? 'Yes' : 'No';
  }
  if (column.kind === 'number' && Number.isFinite(Number(cell))) {
    return full(Number(cell));
  }
  return cell;
}

/**
 * The records that answer a question. The first cell of each line links to
 * the record in InvenTree.
 */
export function AnswerTable({
  context,
  model,
  columns,
  rows
}: Readonly<{
  context: InvenTreePluginContext;
  model: string;
  columns: AnswerColumn[];
  rows: AnswerRow[];
}>) {
  const kind = model as ModelType;
  return (
    <Paper withBorder style={{ overflowX: 'auto' }}>
      <Table verticalSpacing='xs' highlightOnHover data-testid='ai-ask-table'>
        <Table.Thead>
          <Table.Tr>
            {columns.map((column) => (
              <Table.Th
                key={column.key}
                style={{
                  textAlign: column.kind === 'number' ? 'right' : 'left',
                  whiteSpace: 'nowrap'
                }}
              >
                {column.label}
              </Table.Th>
            ))}
          </Table.Tr>
        </Table.Thead>
        <Table.Tbody>
          {rows.map((row) => (
            <Table.Tr key={row.pk} data-testid='ai-ask-row'>
              {columns.map((column, index) => {
                const text = cellText(column, row.cells[index]);
                const numeric = column.kind === 'number';
                return (
                  <Table.Td
                    key={column.key}
                    style={{
                      textAlign: numeric ? 'right' : 'left',
                      fontVariantNumeric: numeric ? 'tabular-nums' : undefined
                    }}
                  >
                    {index === 0 ? (
                      <Anchor
                        size='sm'
                        fw={500}
                        href={getDetailUrl(kind, row.pk, true)}
                        onClick={(event) =>
                          navigateToLink(
                            getDetailUrl(kind, row.pk),
                            context.navigate,
                            event
                          )
                        }
                      >
                        {text ?? `#${row.pk}`}
                      </Anchor>
                    ) : (
                      <Text size='sm' c={text === null ? 'dimmed' : undefined}>
                        {text ?? '–'}
                      </Text>
                    )}
                  </Table.Td>
                );
              })}
            </Table.Tr>
          ))}
        </Table.Tbody>
      </Table>
    </Paper>
  );
}

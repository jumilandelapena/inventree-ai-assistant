import {
  getDetailUrl,
  type InvenTreePluginContext,
  type ModelType,
  navigateToLink
} from '@inventreedb/ui';
import {
  Alert,
  Anchor,
  Badge,
  Collapse,
  Group,
  List,
  Paper,
  Select,
  Stack,
  Text
} from '@mantine/core';
import {
  IconAlertTriangle,
  IconCircleCheck,
  IconSparkles
} from '@tabler/icons-react';
import { type ReactNode, useState } from 'react';

import type { Advice, Finding, Level, RecordLink } from '../api';

/** A level is always shown with its words, never as a colour alone. */
export type LevelLabels = Record<Level, string>;

const DEFAULT_LABELS: LevelLabels = {
  high: 'Serious',
  medium: 'Worth a check',
  low: 'For information'
};

const BUILD_LABELS: LevelLabels = {
  high: 'Short of parts',
  medium: 'Waiting for a delivery',
  low: 'Not set aside'
};

/** A line of a document that was read: is it on the suggested order? */
const READING_LABELS: LevelLabels = {
  high: 'Needs action',
  medium: 'Check',
  low: 'On the order'
};

/** What the levels mean in each feature, by its key. */
const FEATURE_LABELS: Record<string, LevelLabels> = {
  reorder_advice: {
    high: 'Order now',
    medium: 'Order soon',
    low: 'Low priority'
  },
  // A build order can also be at risk because its target date has passed.
  build_risk_all: { ...BUILD_LABELS, medium: 'At risk' },
  build_risk: BUILD_LABELS,
  bom_check: {
    high: 'Stops a build',
    medium: 'Worth a check',
    low: 'For information'
  },
  supplier_quote: READING_LABELS,
  customer_order: READING_LABELS,
  // A line of a packing slip: is it on the list of what to receive?
  receive_items: {
    high: 'Left out',
    medium: 'Check',
    low: 'To receive'
  },
  build_checklist: {
    high: 'Blocked',
    medium: 'To do',
    low: 'Done'
  },
  ops_digest: {
    high: 'Late',
    medium: 'To do',
    low: 'For information'
  }
};

/** A point in the history of a record. Each record type has its own feature key. */
const HISTORY_LABELS: LevelLabels = {
  high: 'Stands out',
  medium: 'Changed',
  low: 'On record'
};

export function levelLabels(feature: string): LevelLabels {
  if (feature.startsWith('history_')) {
    return HISTORY_LABELS;
  }
  return FEATURE_LABELS[feature] ?? DEFAULT_LABELS;
}

const LEVEL_COLOR: Record<Level, string> = {
  high: 'red',
  medium: 'yellow',
  low: 'gray'
};

/** Label and value pairs in a row, such as the numbers of a finding. */
function Figures({
  figures,
  testId
}: Readonly<{ figures: [string, string][]; testId: string }>) {
  return (
    <Group gap='lg' data-testid={testId}>
      {figures.map(([label, value]) => (
        <Stack gap={0} key={label}>
          <Text size='xs' c='dimmed'>
            {label}
          </Text>
          <Text size='sm' fw={500}>
            {value}
          </Text>
        </Stack>
      ))}
    </Group>
  );
}

/** The name of a record as a link to its page (Ctrl+click opens a new tab). */
export function RecordAnchor({
  context,
  link,
  children
}: Readonly<{
  context: InvenTreePluginContext;
  link: RecordLink;
  children: ReactNode;
}>) {
  const model = link.model as ModelType;
  return (
    <Anchor
      size='sm'
      fw={500}
      href={getDetailUrl(model, link.pk, true)}
      onClick={(event) =>
        navigateToLink(getDetailUrl(model, link.pk), context.navigate, event)
      }
    >
      {children}
    </Anchor>
  );
}

function FindingCard({
  context,
  finding,
  labels
}: Readonly<{
  context: InvenTreePluginContext;
  finding: Finding;
  labels: LevelLabels;
}>) {
  // A finding that is one sentence takes one line, not a card.
  const plain =
    finding.figures.length === 0 &&
    finding.items.length === 0 &&
    !finding.note &&
    !finding.tag;
  if (plain) {
    return (
      <Group
        gap='xs'
        wrap='wrap'
        align='baseline'
        py={6}
        style={{
          borderBottom: '1px solid var(--mantine-color-default-border)'
        }}
        data-testid='ai-finding'
        data-level={finding.level}
      >
        <Badge
          variant='light'
          color={LEVEL_COLOR[finding.level]}
          style={{ flexShrink: 0 }}
        >
          {labels[finding.level]}
        </Badge>
        {finding.link ? (
          <RecordAnchor context={context} link={finding.link}>
            {finding.title}
          </RecordAnchor>
        ) : (
          <Text size='sm' fw={500}>
            {finding.title}
          </Text>
        )}
        <Text size='sm' data-testid='ai-finding-reason'>
          {finding.reason}
        </Text>
      </Group>
    );
  }
  return (
    <Paper
      withBorder
      p='sm'
      data-testid='ai-finding'
      data-level={finding.level}
    >
      <Stack gap={6}>
        <Group justify='space-between' wrap='nowrap' align='flex-start'>
          <Group gap='xs' wrap='wrap'>
            <Badge
              variant='light'
              color={LEVEL_COLOR[finding.level]}
              style={{ flexShrink: 0 }}
            >
              {labels[finding.level]}
            </Badge>
            {finding.link ? (
              <RecordAnchor context={context} link={finding.link}>
                {finding.title}
              </RecordAnchor>
            ) : (
              <Text size='sm' fw={500}>
                {finding.title}
              </Text>
            )}
          </Group>
          {finding.tag && (
            <Badge variant='outline' color='gray' style={{ flexShrink: 0 }}>
              {finding.tag}
            </Badge>
          )}
        </Group>
        <Text size='sm' data-testid='ai-finding-reason'>
          {finding.reason}
        </Text>
        {finding.figures.length > 0 && (
          <Figures figures={finding.figures} testId='ai-finding-figures' />
        )}
        {finding.items.length > 0 && (
          <Stack gap={2}>
            {finding.items.map((item) => (
              <Group
                gap={6}
                key={`${item.label}-${item.text}`}
                wrap='wrap'
                data-testid='ai-finding-item'
              >
                <Badge
                  size='xs'
                  circle
                  color={LEVEL_COLOR[item.level]}
                  aria-hidden
                />
                {item.link ? (
                  <RecordAnchor context={context} link={item.link}>
                    {item.label}
                  </RecordAnchor>
                ) : (
                  <Text size='sm' fw={500}>
                    {item.label}
                  </Text>
                )}
                <Text size='sm' c='dimmed'>
                  {item.text}
                </Text>
              </Group>
            ))}
          </Stack>
        )}
        {finding.note && (
          <Group
            gap={6}
            wrap='nowrap'
            align='flex-start'
            data-testid='ai-finding-note'
          >
            <IconSparkles
              size={14}
              style={{ flexShrink: 0, marginTop: 3 }}
              aria-label='Written by the assistant'
            />
            <Text size='sm' c='dimmed'>
              {finding.note}
            </Text>
          </Group>
        )}
      </Stack>
    </Paper>
  );
}

/**
 * The result of an advice feature. The numbers of every finding were worked
 * out by the plugin. The assistant's words are marked with a sparkle, so it
 * stays clear which is which.
 */
export function AdviceView({
  context,
  advice,
  labels = DEFAULT_LABELS,
  filterLabel,
  children
}: Readonly<{
  context: InvenTreePluginContext;
  advice: Advice;
  labels?: LevelLabels;
  /** When given, the findings can be narrowed to one tag, such as a supplier. */
  filterLabel?: string;
  /** Shown between the summary and the findings. */
  children?: ReactNode;
}>) {
  const [tag, setTag] = useState<string | null>(null);
  const [basisOpen, setBasisOpen] = useState(false);

  const counts = new Map<string, number>();
  for (const finding of advice.findings) {
    if (finding.tag) {
      counts.set(finding.tag, (counts.get(finding.tag) ?? 0) + 1);
    }
  }
  const tags = [...counts.keys()].sort((a, b) => a.localeCompare(b));
  const chosen = tag !== null && counts.has(tag) ? tag : null;
  const shown = chosen
    ? advice.findings.filter((finding) => finding.tag === chosen)
    : advice.findings;
  const clear = advice.findings.length === 0 && advice.checked > 0;

  return (
    <Stack gap='sm' data-testid='ai-advice'>
      <Group gap='xs' wrap='nowrap' align='flex-start'>
        {clear && (
          <IconCircleCheck
            size={20}
            color='var(--mantine-color-green-filled)'
            style={{ flexShrink: 0, marginTop: 2 }}
            aria-hidden
          />
        )}
        <Text fw={600} data-testid='ai-advice-headline'>
          {advice.headline}
        </Text>
      </Group>
      {advice.figures && advice.figures.length > 0 && (
        <Figures figures={advice.figures} testId='ai-advice-figures' />
      )}
      {advice.summary && (
        <Alert
          variant='light'
          color='blue'
          icon={<IconSparkles size={18} />}
          title='What the assistant makes of it'
          data-testid='ai-advice-summary'
        >
          {advice.summary}
        </Alert>
      )}
      {advice.left_out.length > 0 && (
        <Alert
          variant='light'
          color='yellow'
          icon={<IconAlertTriangle size={18} />}
          title='Not counted, because you may not view it'
          data-testid='ai-advice-left-out'
        >
          <List size='sm'>
            {advice.left_out.map((line) => (
              <List.Item key={line}>{line}</List.Item>
            ))}
          </List>
        </Alert>
      )}
      {children}
      {filterLabel && tags.length > 1 && (
        <Select
          aria-label={filterLabel}
          style={{ alignSelf: 'flex-start', minWidth: 260 }}
          allowDeselect={false}
          data={[
            {
              value: '',
              label: `Every ${filterLabel.toLowerCase()} (${advice.findings.length})`
            },
            ...tags.map((name) => ({
              value: name,
              label: `${name} (${counts.get(name)})`
            }))
          ]}
          value={chosen ?? ''}
          onChange={(value) => setTag(value || null)}
        />
      )}
      {shown.map((finding) => (
        <FindingCard
          key={finding.key}
          context={context}
          finding={finding}
          labels={labels}
        />
      ))}
      {advice.found > advice.listed && (
        <Text size='sm' c='dimmed' data-testid='ai-advice-more'>
          These are the first {advice.listed} of {advice.found}, the most
          serious first.
        </Text>
      )}
      {advice.dropped > 0 && (
        <Text size='xs' c='dimmed' data-testid='ai-advice-dropped'>
          {advice.dropped === 1
            ? 'One sentence of the assistant was left out: it stated a number that is not in the data.'
            : `${advice.dropped} sentences of the assistant were left out: they stated numbers that are not in the data.`}
        </Text>
      )}
      {advice.basis.length > 0 && (
        <Stack gap={4}>
          <Anchor
            component='button'
            type='button'
            size='sm'
            style={{ alignSelf: 'flex-start' }}
            aria-expanded={basisOpen}
            onClick={() => setBasisOpen(!basisOpen)}
          >
            {basisOpen
              ? 'Hide how this was worked out'
              : 'How this was worked out'}
          </Anchor>
          <Collapse expanded={basisOpen}>
            <List size='sm' c='dimmed' data-testid='ai-advice-basis'>
              {advice.basis.map((line) => (
                <List.Item key={line}>{line}</List.Item>
              ))}
            </List>
          </Collapse>
        </Stack>
      )}
    </Stack>
  );
}

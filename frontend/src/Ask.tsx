import {
  checkPluginVersion,
  type InvenTreePluginContext
} from '@inventreedb/ui';
import {
  Alert,
  Anchor,
  Badge,
  Button,
  Code,
  Collapse,
  Group,
  SegmentedControl,
  Stack,
  Text,
  TextInput,
  Title
} from '@mantine/core';
import { IconMessageQuestion, IconSparkles } from '@tabler/icons-react';
import {
  type FormEvent,
  useCallback,
  useEffect,
  useRef,
  useState
} from 'react';

import {
  errorMessage,
  getStatus,
  type ListAnswer,
  type ReportAnswer,
  type Status,
  startJob,
  waitForJob
} from './api';
import { AnswerTable } from './components/AnswerTable';
import { full } from './components/charts/theme';
import { ReportView } from './components/ReportView';

type Mode = 'list' | 'report';

const MODES: Record<
  Mode,
  {
    feature: string;
    label: string;
    hint: string;
    placeholder: string;
    examples: string[];
  }
> = {
  list: {
    feature: 'stock_question',
    label: 'List',
    hint: 'Ask for records: parts, stock items, purchase orders, sales orders or build orders. You get a list.',
    placeholder: 'Capacitors with less than 5000 in stock',
    examples: [
      'Capacitors with less than 5000 in stock',
      'Overdue purchase orders',
      'Parts below their minimum stock',
      'Top 5 parts with the most stock',
      'Damaged stock'
    ]
  },
  report: {
    feature: 'stock_report',
    label: 'Report',
    hint: 'Ask how many, how much, or for a breakdown. You get a chart and its numbers.',
    placeholder: 'How many parts per category',
    examples: [
      'How many parts per category',
      'Stock value by location',
      'Purchase orders per month',
      'Share of sales orders by status',
      'How many parts are out of stock'
    ]
  }
};

type Shown = { mode: Mode; answer: ListAnswer | ReportAnswer };

/**
 * A page to ask about the inventory in plain words. The question is turned
 * into a form (which records, which conditions), the form is checked and run
 * by the server, and the page shows the answer next to what was run.
 */
function InvenTreeAIAsk({
  context
}: Readonly<{ context: InvenTreePluginContext }>) {
  const [mode, setMode] = useState<Mode>('list');
  const [question, setQuestion] = useState('');
  const [working, setWorking] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [shown, setShown] = useState<Shown | null>(null);
  const [formOpen, setFormOpen] = useState(false);
  const [status, setStatus] = useState<Status | null>(null);

  // Stop polling when the page is left.
  const alive = useRef(true);
  useEffect(() => {
    alive.current = true;
    getStatus(context.api)
      .then((data) => alive.current && setStatus(data))
      .catch(() => undefined);
    return () => {
      alive.current = false;
    };
  }, [context.api]);

  // Until the status is known, both ways of asking are offered.
  const usable = (key: Mode) =>
    status === null ||
    status.features.some(
      (feature) =>
        feature.key === MODES[key].feature && feature.enabled && feature.can_run
    );
  const modes = (Object.keys(MODES) as Mode[]).filter(usable);
  const current = modes.includes(mode) ? mode : (modes[0] ?? mode);
  const setup = MODES[current];

  const ask = useCallback(
    async (text: string, how: Mode) => {
      const wanted = text.trim();
      if (wanted.length < 3) {
        setError('Type a question.');
        return;
      }
      setWorking(true);
      setError(null);
      try {
        const started = await startJob(context.api, MODES[how].feature, null, {
          question: wanted
        });
        const job = await waitForJob(
          context.api,
          started,
          () => !alive.current
        );
        if (!alive.current) {
          return;
        }
        if (job.status === 'error') {
          setShown(null);
          setError(job.error || 'The question could not be answered.');
        } else {
          setFormOpen(false);
          setShown({
            mode: how,
            answer: job.result as unknown as ListAnswer | ReportAnswer
          });
        }
      } catch (err) {
        if (alive.current) {
          setError(errorMessage(err));
        }
      } finally {
        if (alive.current) {
          setWorking(false);
        }
      }
    },
    [context.api]
  );

  const submit = (event: FormEvent) => {
    event.preventDefault();
    ask(question, current);
  };

  const answer = shown?.answer;
  const list = shown?.mode === 'list' ? (shown.answer as ListAnswer) : null;
  const report =
    shown?.mode === 'report' ? (shown.answer as ReportAnswer) : null;

  return (
    <Stack gap='md' p='md' maw={1100} mx='auto' data-testid='ai-ask'>
      <Group justify='space-between'>
        <Group gap='xs'>
          <IconSparkles size={24} />
          <Title order={3}>Ask about your inventory</Title>
        </Group>
        {status?.backend === 'mock' && (
          <Badge variant='light' color='gray' data-testid='ai-backend'>
            Mock backend (no API key)
          </Badge>
        )}
        {status?.backend === 'anthropic' && (
          <Badge variant='light' color='blue' data-testid='ai-backend'>
            {status.model}
          </Badge>
        )}
      </Group>

      {modes.length === 0 ? (
        <Alert color='gray' data-testid='ai-ask-off'>
          Questions are switched off, or you may not view any of the records
          they are about.
        </Alert>
      ) : (
        <>
          {modes.length > 1 && (
            <SegmentedControl
              data-testid='ai-ask-mode'
              aria-label='What kind of answer'
              style={{ alignSelf: 'flex-start' }}
              value={current}
              disabled={working}
              onChange={(value) => setMode(value as Mode)}
              data={modes.map((key) => ({
                value: key,
                label: MODES[key].label
              }))}
            />
          )}
          <Text size='sm' c='dimmed'>
            {setup.hint} The AI only fills in a search form. The numbers come
            from your database, and you only see what you may view.
          </Text>
          <form onSubmit={submit}>
            <Group wrap='nowrap' align='flex-start'>
              <TextInput
                style={{ flex: 1 }}
                aria-label='Your question'
                placeholder={setup.placeholder}
                maxLength={300}
                value={question}
                disabled={working}
                onChange={(event) => setQuestion(event.currentTarget.value)}
              />
              <Button
                type='submit'
                loading={working}
                leftSection={<IconMessageQuestion size={16} />}
              >
                Ask
              </Button>
            </Group>
          </form>
          <Group gap='xs'>
            <Text size='sm' c='dimmed'>
              Try:
            </Text>
            {setup.examples.map((example) => (
              <Button
                key={example}
                size='compact-sm'
                variant='light'
                color='gray'
                disabled={working}
                onClick={() => {
                  setQuestion(example);
                  ask(example, current);
                }}
              >
                {example}
              </Button>
            ))}
          </Group>
        </>
      )}

      {status?.budget_reached && (
        <Alert color='yellow' title='Monthly budget reached'>
          An administrator can raise the budget in the plugin settings.
        </Alert>
      )}
      {error && (
        <Alert color='red' title='That did not work' data-testid='ai-error'>
          {error}
        </Alert>
      )}

      {answer && (
        <Stack
          gap='sm'
          data-testid='ai-ask-result'
          data-answerable={answer.answerable}
          style={{ opacity: working ? 0.5 : 1 }}
        >
          {answer.answerable && answer.interpretation && (
            <Text size='sm' data-testid='ai-ask-understood'>
              <Text span fw={600}>
                Understood as:
              </Text>{' '}
              {answer.interpretation}
            </Text>
          )}
          {answer.message && (
            <Alert
              color={answer.answerable ? 'blue' : 'yellow'}
              title={answer.answerable ? undefined : 'Not answered'}
              data-testid='ai-note'
            >
              {answer.message}
            </Alert>
          )}

          {list?.answerable && (list.rows?.length ?? 0) > 0 && (
            <>
              <AnswerTable
                context={context}
                model={list.model ?? ''}
                columns={list.columns ?? []}
                rows={list.rows ?? []}
              />
              <Text size='xs' c='dimmed' data-testid='ai-ask-count'>
                {(list.total ?? 0) > (list.shown ?? 0)
                  ? `Showing the first ${full(list.shown ?? 0)} of ${full(list.total ?? 0)} matches.`
                  : `${full(list.total ?? 0)} ${list.total === 1 ? 'match' : 'matches'}.`}
              </Text>
            </>
          )}
          {report?.answerable && (report.records ?? 0) > 0 && (
            <ReportView report={report} />
          )}

          {answer.ran && (
            <Stack gap={4}>
              <Text size='sm' c='dimmed' data-testid='ai-ask-ran'>
                <Text span fw={600}>
                  What ran:
                </Text>{' '}
                {answer.ran}{' '}
                <Anchor
                  component='button'
                  type='button'
                  size='sm'
                  onClick={() => setFormOpen((open) => !open)}
                >
                  {formOpen ? 'Hide the form' : 'Show the form'}
                </Anchor>
              </Text>
              <Collapse expanded={formOpen}>
                <Code block data-testid='ai-ask-form'>
                  {JSON.stringify(answer.form ?? {}, null, 2)}
                </Code>
              </Collapse>
            </Stack>
          )}
          {answer.reasoning && (
            <Text size='xs' c='dimmed' fs='italic'>
              {answer.reasoning}
            </Text>
          )}
        </Stack>
      )}
    </Stack>
  );
}

// Called by InvenTree to render the page.
export function RenderInvenTreeAIAsk(context: InvenTreePluginContext) {
  checkPluginVersion(context);
  return <InvenTreeAIAsk context={context} />;
}

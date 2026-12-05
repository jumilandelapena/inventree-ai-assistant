import {
  checkPluginVersion,
  getDetailUrl,
  type InvenTreePluginContext,
  ModelType,
  navigateToLink
} from '@inventreedb/ui';
import {
  ActionIcon,
  Alert,
  Anchor,
  Badge,
  Box,
  Button,
  Collapse,
  Flex,
  Group,
  List,
  Loader,
  Paper,
  Stack,
  Text,
  Textarea,
  Title
} from '@mantine/core';
import { notifications } from '@mantine/notifications';
import {
  IconCheck,
  IconMessagePlus,
  IconSend,
  IconSparkles,
  IconTrash,
  IconX
} from '@tabler/icons-react';
import {
  type FormEvent,
  type KeyboardEvent,
  type ReactNode,
  useCallback,
  useEffect,
  useRef,
  useState
} from 'react';

import {
  approveProposal,
  type ChatMessage,
  type ChatStep,
  type ChatSummary,
  chatOfJob,
  type Decision,
  deleteChat,
  errorMessage,
  getChat,
  getStatus,
  listChats,
  type Proposal,
  rejectProposal,
  type Status,
  startJob,
  waitForJob
} from './api';
import { ProposalCard } from './components/ProposalCard';

const FEATURE = 'chat';
/** The same limit as the server checks. */
const MAX_MESSAGE = 2000;

const EXAMPLES = [
  'What should we order?',
  'What is late this week?',
  'Overdue purchase orders',
  'How many parts per category?'
];

/** InvenTree's page for the record a suggestion is about. */
const RECORD: Record<string, ModelType> = {
  part: ModelType.part,
  company: ModelType.company
};

/** A link inside InvenTree that also opens in a new tab with Ctrl+click. */
function RecordLink({
  context,
  model,
  pk,
  children
}: Readonly<{
  context: InvenTreePluginContext;
  model: ModelType;
  pk: number;
  children: ReactNode;
}>) {
  return (
    <Anchor
      size='sm'
      fw={500}
      href={getDetailUrl(model, pk, true)}
      onClick={(event) =>
        navigateToLink(getDetailUrl(model, pk), context.navigate, event)
      }
    >
      {children}
    </Anchor>
  );
}

/**
 * The text of a message. It is shown as plain text: lines that start with a
 * dash become a list, and nothing in it is ever read as a link or as HTML.
 */
function Body({ text }: Readonly<{ text: string }>) {
  const blocks: { list: boolean; lines: string[] }[] = [];
  for (const raw of text.split('\n')) {
    const line = raw.trimEnd();
    const item = line.startsWith('- ');
    const last = blocks[blocks.length - 1];
    if (last && last.list === item && (item || line !== '')) {
      last.lines.push(item ? line.slice(2) : line);
    } else if (line !== '') {
      blocks.push({ list: item, lines: [item ? line.slice(2) : line] });
    }
  }
  return (
    <Stack gap={6} style={{ overflowWrap: 'anywhere' }}>
      {blocks.map((block, index) =>
        block.list ? (
          <List size='sm' spacing={2} key={index}>
            {block.lines.map((line, at) => (
              <List.Item key={at}>{line}</List.Item>
            ))}
          </List>
        ) : (
          <Text size='sm' key={index} style={{ whiteSpace: 'pre-wrap' }}>
            {block.lines.join('\n')}
          </Text>
        )
      )}
    </Stack>
  );
}

/** What the assistant looked up for an answer, folded away until asked for. */
function Steps({ steps }: Readonly<{ steps: ChatStep[] }>) {
  const [open, setOpen] = useState(false);
  if (steps.length === 0) {
    return null;
  }
  return (
    <Stack gap={4} data-testid='ai-chat-steps'>
      <Anchor
        component='button'
        type='button'
        size='xs'
        c='dimmed'
        style={{ alignSelf: 'flex-start' }}
        aria-expanded={open}
        onClick={() => setOpen((before) => !before)}
      >
        {open ? 'Hide' : 'Show'} what I looked at ({steps.length})
      </Anchor>
      <Collapse expanded={open}>
        <Stack gap={4}>
          {steps.map((step, index) => (
            <Group
              key={index}
              gap={6}
              wrap='nowrap'
              align='flex-start'
              data-testid='ai-chat-step'
              data-ok={step.ok}
            >
              <Box
                c={step.ok ? 'green' : 'red'}
                mt={2}
                style={{ flexShrink: 0 }}
              >
                {step.ok ? <IconCheck size={14} /> : <IconX size={14} />}
              </Box>
              <Text size='xs' c='dimmed' style={{ overflowWrap: 'anywhere' }}>
                <Text span fw={600} inherit>
                  {step.label}.
                </Text>{' '}
                {step.summary}
              </Text>
            </Group>
          ))}
        </Stack>
      </Collapse>
    </Stack>
  );
}

/** A suggestion that was decided: what became of it. */
function Decided({
  context,
  proposal
}: Readonly<{ context: InvenTreePluginContext; proposal: Proposal }>) {
  const by = proposal.decided_by ? ` by ${proposal.decided_by}` : '';
  const order = proposal.applied?.purchase_order;
  const record = RECORD[proposal.model_type];
  let color = 'gray';
  let label = 'Replaced';
  let text: ReactNode = 'A newer suggestion took its place.';
  if (proposal.status === 'approved') {
    color = 'green';
    label = 'Approved';
    text = order ? (
      <>
        Draft purchase order{' '}
        <RecordLink
          context={context}
          model={ModelType.purchaseorder}
          pk={order}
        >
          {proposal.applied?.reference ?? 'created'}
        </RecordLink>{' '}
        was created{by}. It is not placed.
      </>
    ) : (
      <>
        Saved{by}.{' '}
        {record && (
          <RecordLink context={context} model={record} pk={proposal.model_id}>
            Open the record
          </RecordLink>
        )}
      </>
    );
  } else if (proposal.status === 'rejected') {
    label = 'Rejected';
    text = `Rejected${by}. Nothing was changed.`;
  } else if (proposal.status === 'failed') {
    color = 'red';
    label = 'Failed';
    text = proposal.error || 'It could not be applied. Nothing was changed.';
  }
  return (
    <Paper
      withBorder
      p='sm'
      data-testid='ai-chat-decided'
      data-status={proposal.status}
    >
      <Group gap='xs' wrap='nowrap' align='flex-start'>
        <Badge variant='light' color={color} style={{ flexShrink: 0 }}>
          {label}
        </Badge>
        <Stack gap={2}>
          <Text size='sm' fw={500}>
            {proposal.title || 'Suggestion'}
          </Text>
          <Text size='sm' c='dimmed'>
            {text}
          </Text>
        </Stack>
      </Group>
    </Paper>
  );
}

/** One message: the person's on the right, the assistant's on the left. */
function Message({
  context,
  message,
  deciding,
  onDecide
}: Readonly<{
  context: InvenTreePluginContext;
  message: ChatMessage;
  deciding: number | null;
  onDecide: (proposal: Proposal, decision: Decision | null) => void;
}>) {
  if (message.role === 'user') {
    return (
      <Paper
        p='sm'
        radius='md'
        maw='85%'
        bg='var(--mantine-primary-color-light)'
        style={{ alignSelf: 'flex-end' }}
        data-testid='ai-chat-message'
        data-role='user'
      >
        <Text
          size='sm'
          style={{ whiteSpace: 'pre-wrap', overflowWrap: 'anywhere' }}
        >
          {message.text}
        </Text>
      </Paper>
    );
  }
  return (
    <Stack
      gap='xs'
      maw='92%'
      style={{ alignSelf: 'flex-start' }}
      data-testid='ai-chat-message'
      data-role='assistant'
      data-stopped={message.stopped}
    >
      <Paper
        withBorder
        p='sm'
        radius='md'
        style={
          message.stopped
            ? {
                borderColor: `var(--mantine-color-${
                  message.stopped === 'error' ? 'red' : 'yellow'
                }-outline)`
              }
            : undefined
        }
      >
        <Stack gap='xs'>
          <Body text={message.text} />
          <Steps steps={message.steps} />
        </Stack>
      </Paper>
      {message.proposals.map((proposal) =>
        proposal.status === 'pending' ? (
          <ProposalCard
            key={proposal.pk}
            proposal={proposal}
            busy={deciding === proposal.pk}
            onApprove={(decision) => onDecide(proposal, decision)}
            onReject={() => onDecide(proposal, null)}
          />
        ) : (
          <Decided key={proposal.pk} context={context} proposal={proposal} />
        )
      )}
    </Stack>
  );
}

/**
 * A page to talk with the assistant. It looks things up with tools that run
 * with the rights of the person who asks, and a change it is asked for is
 * shown as a card under the answer, to approve or reject.
 */
function InvenTreeAIChat({
  context
}: Readonly<{ context: InvenTreePluginContext }>) {
  const [status, setStatus] = useState<Status | null>(null);
  const [sessions, setSessions] = useState<ChatSummary[]>([]);
  const [current, setCurrent] = useState<number | null>(null);
  const [messages, setMessages] = useState<ChatMessage[]>([]);
  const [full, setFull] = useState(false);
  const [draft, setDraft] = useState('');
  // The question that is being answered, shown before the server stored it.
  const [asking, setAsking] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [deciding, setDeciding] = useState<number | null>(null);
  const [confirming, setConfirming] = useState<number | null>(null);

  const end = useRef<HTMLDivElement>(null);
  const input = useRef<HTMLTextAreaElement>(null);
  const wasAsking = useRef(false);
  // Stop polling when the page is left.
  const alive = useRef(true);

  const loadSessions = useCallback(async () => {
    try {
      const found = await listChats(context.api);
      if (alive.current) {
        setSessions(found);
      }
    } catch {
      // The list is a convenience: the conversation itself still works.
    }
  }, [context.api]);

  useEffect(() => {
    alive.current = true;
    getStatus(context.api)
      .then((data) => alive.current && setStatus(data))
      .catch(() => undefined);
    loadSessions();
    return () => {
      alive.current = false;
    };
  }, [context.api, loadSessions]);

  // Keep the newest message in view.
  useEffect(() => {
    end.current?.scrollIntoView({ block: 'nearest', behavior: 'smooth' });
  }, [messages.length, asking]);

  // The field is locked while an answer is made, and loses the cursor.
  // Give it back, so that the next message can be typed at once.
  useEffect(() => {
    if (wasAsking.current && asking === null) {
      input.current?.focus();
    }
    wasAsking.current = asking !== null;
  }, [asking]);

  const working = asking !== null;
  const busy = working || loading;
  // Until the status is known, the chat is offered.
  const usable =
    status === null ||
    status.features.some(
      (feature) => feature.key === FEATURE && feature.enabled && feature.can_run
    );

  const startNew = () => {
    setCurrent(null);
    setMessages([]);
    setFull(false);
    setError(null);
    setConfirming(null);
  };

  const open = async (pk: number) => {
    setLoading(true);
    setError(null);
    setConfirming(null);
    try {
      const session = await getChat(context.api, pk);
      if (alive.current) {
        setCurrent(session.pk);
        setMessages(session.messages);
        setFull(session.full);
      }
    } catch (err) {
      if (alive.current) {
        setError(errorMessage(err));
        loadSessions();
      }
    } finally {
      if (alive.current) {
        setLoading(false);
      }
    }
  };

  const remove = async (pk: number) => {
    setConfirming(null);
    try {
      await deleteChat(context.api, pk);
      if (!alive.current) {
        return;
      }
      if (pk === current) {
        startNew();
      }
      await loadSessions();
    } catch (err) {
      if (alive.current) {
        setError(errorMessage(err));
      }
    }
  };

  const send = async (text: string) => {
    const wanted = text.trim();
    if (!wanted || busy) {
      return;
    }
    setAsking(wanted);
    setDraft('');
    setError(null);
    try {
      const started = await startJob(context.api, FEATURE, null, {
        message: wanted,
        session: current
      });
      const job = await waitForJob(context.api, started, () => !alive.current);
      if (!alive.current) {
        return;
      }
      const stored = chatOfJob(job);
      if (stored === null) {
        // Nothing was stored: the person gets their text back to try again.
        setDraft(wanted);
        setError(job.error || 'The message could not be answered.');
        return;
      }
      // The answer is read from the conversation, where it is kept.
      setCurrent(stored);
      loadSessions();
      try {
        const session = await getChat(context.api, stored);
        if (alive.current) {
          setMessages(session.messages);
          setFull(session.full);
        }
      } catch (err) {
        // The message was answered: it must not be sent a second time.
        if (alive.current) {
          setError(
            `The answer could not be loaded. Open the conversation again. ${errorMessage(err)}`
          );
        }
      }
    } catch (err) {
      if (alive.current) {
        setDraft(wanted);
        setError(errorMessage(err));
      }
    } finally {
      if (alive.current) {
        setAsking(null);
      }
    }
  };

  const decide = async (proposal: Proposal, decision: Decision | null) => {
    setDeciding(proposal.pk);
    setError(null);
    try {
      const done = decision
        ? await approveProposal(context.api, proposal.pk, decision)
        : await rejectProposal(context.api, proposal.pk);
      if (!alive.current) {
        return;
      }
      setMessages((before) =>
        before.map((message) => ({
          ...message,
          proposals: message.proposals.map((row) =>
            row.pk === done.pk ? done : row
          )
        }))
      );
      if (decision) {
        const reference = done.applied?.reference;
        notifications.show({
          title: reference ? 'Draft created' : 'Saved',
          message: reference
            ? `${reference} was created as a draft. It is not placed.`
            : 'The suggestion was applied.',
          color: 'green'
        });
      } else {
        notifications.show({
          title: 'Rejected',
          message: 'Nothing was changed.',
          color: 'gray'
        });
      }
    } catch (err) {
      if (alive.current) {
        setError(errorMessage(err));
        // Somebody else may have decided it: show it as it stands now.
        if (current !== null) {
          getChat(context.api, current)
            .then((session) => alive.current && setMessages(session.messages))
            .catch(() => undefined);
        }
      }
    } finally {
      if (alive.current) {
        setDeciding(null);
      }
    }
  };

  const submit = (event: FormEvent) => {
    event.preventDefault();
    send(draft);
  };

  const onKey = (event: KeyboardEvent<HTMLTextAreaElement>) => {
    // Enter sends. Shift+Enter makes a new line, and so does Enter while a
    // word is still being composed (Japanese, Chinese, Korean keyboards).
    if (
      event.key === 'Enter' &&
      !event.shiftKey &&
      !event.nativeEvent.isComposing
    ) {
      event.preventDefault();
      send(draft);
    }
  };

  const empty = messages.length === 0 && !working && !loading;

  return (
    <Stack gap='md' p='md' w='100%' maw={1200} mx='auto' data-testid='ai-chat'>
      <Group justify='space-between'>
        <Group gap='xs'>
          <IconSparkles size={24} />
          <Title order={3}>Chat with the assistant</Title>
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

      {!usable ? (
        <Alert color='gray' data-testid='ai-chat-off'>
          The chat is switched off, or you may not view any of the records it
          looks at.
        </Alert>
      ) : (
        <Flex
          gap='lg'
          align='flex-start'
          direction={{ base: 'column', md: 'row' }}
        >
          <Stack
            gap='xs'
            w={{ base: '100%', md: 260 }}
            style={{ flexShrink: 0 }}
            data-testid='ai-chat-list'
          >
            <Button
              variant='light'
              leftSection={<IconMessagePlus size={16} />}
              disabled={busy || (current === null && messages.length === 0)}
              onClick={startNew}
              data-testid='ai-chat-new'
            >
              New conversation
            </Button>
            {sessions.length === 0 && (
              <Text size='xs' c='dimmed'>
                Your conversations are listed here. Only you can see them.
              </Text>
            )}
            {sessions.map((session) =>
              confirming === session.pk ? (
                <Group key={session.pk} gap={4} wrap='nowrap'>
                  <Text size='sm' style={{ flex: 1 }}>
                    Delete it?
                  </Text>
                  <Button
                    size='compact-sm'
                    color='red'
                    onClick={() => remove(session.pk)}
                  >
                    Delete
                  </Button>
                  <Button
                    size='compact-sm'
                    variant='default'
                    onClick={() => setConfirming(null)}
                  >
                    Keep
                  </Button>
                </Group>
              ) : (
                <Group
                  key={session.pk}
                  gap={4}
                  wrap='nowrap'
                  data-testid='ai-chat-session'
                  data-active={session.pk === current}
                >
                  <Button
                    variant={session.pk === current ? 'light' : 'subtle'}
                    color='gray'
                    justify='flex-start'
                    size='compact-md'
                    style={{ flex: 1, minWidth: 0 }}
                    disabled={busy}
                    title={session.title}
                    onClick={() => open(session.pk)}
                  >
                    <Text size='sm' truncate>
                      {session.title || 'Conversation'}
                    </Text>
                  </Button>
                  <ActionIcon
                    variant='subtle'
                    color='gray'
                    aria-label={`Delete the conversation "${session.title}"`}
                    disabled={busy}
                    onClick={() => setConfirming(session.pk)}
                  >
                    <IconTrash size={16} />
                  </ActionIcon>
                </Group>
              )
            )}
          </Stack>

          <Stack gap='md' style={{ flex: 1, minWidth: 0 }} w='100%'>
            {empty && (
              <Stack gap='xs' data-testid='ai-chat-empty'>
                <Text size='sm' c='dimmed'>
                  Ask about parts, stock and orders. The assistant looks things
                  up with your rights, so you only get what you may view. It
                  never changes anything itself: a change you ask for is shown
                  as a card that you approve or reject.
                </Text>
                <Group gap='xs'>
                  <Text size='sm' c='dimmed'>
                    Try:
                  </Text>
                  {EXAMPLES.map((example) => (
                    <Button
                      key={example}
                      size='compact-sm'
                      variant='light'
                      color='gray'
                      onClick={() => send(example)}
                    >
                      {example}
                    </Button>
                  ))}
                </Group>
              </Stack>
            )}

            {loading && <Loader size='sm' />}

            {(messages.length > 0 || working) && (
              <Stack gap='md' data-testid='ai-chat-messages'>
                {messages.map((message) => (
                  <Message
                    key={message.pk}
                    context={context}
                    message={message}
                    deciding={deciding}
                    onDecide={decide}
                  />
                ))}
                {asking !== null && (
                  <>
                    <Paper
                      p='sm'
                      radius='md'
                      maw='85%'
                      bg='var(--mantine-primary-color-light)'
                      style={{ alignSelf: 'flex-end' }}
                    >
                      <Text
                        size='sm'
                        style={{
                          whiteSpace: 'pre-wrap',
                          overflowWrap: 'anywhere'
                        }}
                      >
                        {asking}
                      </Text>
                    </Paper>
                    <Group gap='xs' data-testid='ai-chat-thinking'>
                      <Loader size='xs' />
                      <Text size='sm' c='dimmed'>
                        Looking things up...
                      </Text>
                    </Group>
                  </>
                )}
              </Stack>
            )}

            {status?.budget_reached && (
              <Alert color='yellow' title='Monthly budget reached'>
                An administrator can raise the budget in the plugin settings.
              </Alert>
            )}
            {error && (
              <Alert
                color='red'
                title='That did not work'
                data-testid='ai-error'
              >
                {error}
              </Alert>
            )}

            {full ? (
              <Alert color='gray' data-testid='ai-chat-full'>
                This conversation is long enough. Start a new one to go on.
              </Alert>
            ) : (
              <form onSubmit={submit}>
                <Group wrap='nowrap' align='flex-end'>
                  <Textarea
                    ref={input}
                    style={{ flex: 1 }}
                    aria-label='Your message'
                    description='Enter sends. Shift+Enter starts a new line.'
                    inputWrapperOrder={['label', 'input', 'description']}
                    placeholder='Where does PO0020 stand?'
                    autosize
                    minRows={1}
                    maxRows={6}
                    maxLength={MAX_MESSAGE}
                    value={draft}
                    disabled={busy}
                    onChange={(event) => setDraft(event.currentTarget.value)}
                    onKeyDown={onKey}
                  />
                  <Button
                    type='submit'
                    mb={22}
                    loading={working}
                    disabled={loading || draft.trim() === ''}
                    leftSection={<IconSend size={16} />}
                  >
                    Send
                  </Button>
                </Group>
              </form>
            )}
            <div ref={end} />
          </Stack>
        </Flex>
      )}
    </Stack>
  );
}

// Called by InvenTree to render the page.
export function RenderInvenTreeAIChat(context: InvenTreePluginContext) {
  checkPluginVersion(context);
  return <InvenTreeAIChat context={context} />;
}

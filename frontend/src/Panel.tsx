import {
  checkPluginVersion,
  formatFileSize,
  type InvenTreePluginContext
} from '@inventreedb/ui';
import {
  Alert,
  Anchor,
  Badge,
  Button,
  Card,
  FileInput,
  Group,
  Loader,
  Select,
  Stack,
  Text
} from '@mantine/core';
import { notifications } from '@mantine/notifications';
import { IconSparkles } from '@tabler/icons-react';
import { useCallback, useEffect, useRef, useState } from 'react';

import {
  type AttachedFile,
  approveProposal,
  asAdvice,
  type Decision,
  errorMessage,
  type FeatureInfo,
  getStatus,
  type Job,
  listAttachedFiles,
  listProposals,
  type Proposal,
  rejectProposal,
  type Status,
  startJob,
  uploadFile,
  waitForJob
} from './api';
import { AdviceView, levelLabels } from './components/AdviceView';
import { MatchList } from './components/MatchList';
import { ProposalCard } from './components/ProposalCard';

/**
 * One feature on the record page: a button that starts it, what it found, and
 * the suggestions that are waiting for a decision.
 */
function FeatureSection({
  context,
  feature,
  modelType,
  modelId
}: Readonly<{
  context: InvenTreePluginContext;
  feature: FeatureInfo;
  modelType: string;
  modelId: number;
}>) {
  const [working, setWorking] = useState(false);
  const [deciding, setDeciding] = useState<number | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [note, setNote] = useState<string | null>(null);
  const [result, setResult] = useState<Job['result']>(null);
  const [proposals, setProposals] = useState<Proposal[]>([]);
  // For a feature that reads a file: the attachments to choose from, the one
  // chosen, or the file picked for upload.
  const [attached, setAttached] = useState<AttachedFile[] | null>(null);
  const [chosen, setChosen] = useState<string | null>(null);
  const [file, setFile] = useState<File | null>(null);

  // Polling stops when the panel is closed or another record is opened.
  const alive = useRef(true);
  useEffect(() => {
    alive.current = true;
    return () => {
      alive.current = false;
    };
  }, [modelId]);

  const reload = useCallback(async () => {
    try {
      const found = await listProposals(
        context.api,
        modelType,
        modelId,
        'pending'
      );
      if (alive.current) {
        setProposals(found.filter((p) => p.feature === feature.key));
      }
    } catch (err) {
      if (alive.current) {
        setError(errorMessage(err));
      }
    }
  }, [context.api, modelType, modelId, feature.key]);

  const loadAttached = useCallback(async () => {
    if (feature.input !== 'attachment') {
      return;
    }
    try {
      const found = await listAttachedFiles(
        context.api,
        modelType,
        modelId,
        feature.accept || '.pdf'
      );
      if (alive.current) {
        setAttached(found);
        // The usual case is one data sheet: it is chosen right away.
        setChosen((now) =>
          found.some((item) => String(item.pk) === now)
            ? now
            : found.length === 1
              ? String(found[0].pk)
              : null
        );
      }
    } catch (err) {
      if (alive.current) {
        setAttached([]);
        setError(errorMessage(err));
      }
    }
  }, [context.api, modelType, modelId, feature.input, feature.accept]);

  useEffect(() => {
    setProposals([]);
    setError(null);
    setNote(null);
    setResult(null);
    setAttached(null);
    setChosen(null);
    setFile(null);
    reload();
    loadAttached();
  }, [reload, loadAttached]);

  // An advice feature shows findings instead of a suggestion to approve.
  const advice = feature.view === 'advice' ? asAdvice(result) : null;

  const ready =
    feature.input === 'attachment'
      ? chosen !== null
      : feature.input === 'upload'
        ? file !== null
        : true;

  const suggest = useCallback(async () => {
    setWorking(true);
    setError(null);
    setNote(null);
    setResult(null);
    try {
      const params: Record<string, unknown> = {};
      if (feature.input === 'attachment') {
        params.attachment = Number(chosen);
      } else if (feature.input === 'upload' && file) {
        params.document = (await uploadFile(context.api, feature.key, file)).pk;
      }
      const started = await startJob(context.api, feature.key, modelId, params);
      const job = await waitForJob(context.api, started, () => !alive.current);
      if (!alive.current) {
        return;
      }
      if (job.status === 'error') {
        setError(job.error || 'That could not be done.');
      } else if (feature.view === 'matches' || feature.view === 'advice') {
        setResult(job.result);
      } else if (job.result && job.result.proposal === null) {
        setNote(job.result.message ?? 'Nothing to change.');
      }
      if (job.status === 'done') {
        // An uploaded file is used once.
        setFile(null);
      }
      await reload();
    } catch (err) {
      if (alive.current) {
        setError(errorMessage(err));
      }
    } finally {
      if (alive.current) {
        setWorking(false);
      }
    }
  }, [
    context.api,
    feature.key,
    feature.input,
    feature.view,
    modelId,
    chosen,
    file,
    reload
  ]);

  const decide = useCallback(
    async (proposal: Proposal, decision: Decision | null) => {
      setDeciding(proposal.pk);
      setError(null);
      try {
        if (decision) {
          const done = await approveProposal(
            context.api,
            proposal.pk,
            decision
          );
          const session = done.applied?.import_session;
          if (session && context.importer) {
            // The lines are checked and imported on InvenTree's own screen.
            context.importer.open(session, {
              onClose: () => context.reloadInstance?.()
            });
          } else if (session) {
            setNote(
              'The import is prepared. Open "Data Import" in the admin center to check the lines and import them.'
            );
          } else {
            notifications.show({
              title: 'Saved',
              message: 'The suggestion was applied to this record.',
              color: 'green'
            });
            // Show the new values in the rest of the page.
            context.reloadInstance?.();
          }
        } else {
          await rejectProposal(context.api, proposal.pk);
          notifications.show({
            title: 'Rejected',
            message: 'Nothing was changed.',
            color: 'gray'
          });
        }
      } catch (err) {
        if (alive.current) {
          setError(errorMessage(err));
        }
      } finally {
        if (alive.current) {
          setDeciding(null);
          await reload();
        }
      }
    },
    [context, reload]
  );

  return (
    <Card withBorder padding='md' data-testid={`ai-feature-${feature.key}`}>
      <Stack gap='sm'>
        <Group justify='space-between' wrap='nowrap' align='flex-start'>
          <Stack gap={2}>
            <Text fw={600}>{feature.title}</Text>
            <Text size='sm' c='dimmed'>
              {feature.description}
            </Text>
          </Stack>
          <Button
            leftSection={
              working ? (
                <Loader size={16} color='white' />
              ) : (
                <IconSparkles size={16} />
              )
            }
            disabled={working || !feature.can_run || !ready}
            onClick={suggest}
          >
            {working
              ? feature.input
                ? 'Reading...'
                : feature.view === 'advice'
                  ? 'Checking...'
                  : 'Thinking...'
              : feature.action || 'Suggest'}
          </Button>
        </Group>
        {feature.can_run && feature.input === 'attachment' && (
          <AttachmentChoice
            attached={attached}
            chosen={chosen}
            disabled={working}
            onChoose={setChosen}
            onRefresh={loadAttached}
          />
        )}
        {feature.can_run && feature.input === 'upload' && (
          <FileInput
            aria-label={`File for ${feature.title.toLowerCase()}`}
            placeholder='Choose a file'
            accept={feature.accept}
            clearable
            disabled={working}
            value={file}
            onChange={setFile}
          />
        )}
        {!feature.can_run && (
          <Text size='sm' c='dimmed'>
            You can see suggestions here, but you need permission to edit this
            record to start this.
          </Text>
        )}
        {error && (
          <Alert color='red' title='That did not work' data-testid='ai-error'>
            {error}
          </Alert>
        )}
        {note && (
          <Alert color='blue' data-testid='ai-note'>
            {note}
          </Alert>
        )}
        {advice && (
          <AdviceView
            context={context}
            advice={advice}
            labels={levelLabels(feature.key)}
          />
        )}
        {result && !advice && (
          <Stack gap='xs' data-testid='ai-result'>
            {result.summary && <Text size='sm'>{result.summary}</Text>}
            {result.matches && result.matches.length > 0 && (
              <MatchList context={context} matches={result.matches} />
            )}
            {(result.ruled_out ?? 0) > 0 && (
              <Text size='xs' c='dimmed'>
                {result.ruled_out} other candidate(s) were ruled out.
              </Text>
            )}
          </Stack>
        )}
        {proposals.map((proposal) => (
          <ProposalCard
            key={proposal.pk}
            proposal={proposal}
            busy={deciding === proposal.pk}
            onApprove={(decision) => decide(proposal, decision)}
            onReject={() => decide(proposal, null)}
          />
        ))}
      </Stack>
    </Card>
  );
}

/** The PDFs attached to the record, to pick the one that is read. */
function AttachmentChoice({
  attached,
  chosen,
  disabled,
  onChoose,
  onRefresh
}: Readonly<{
  attached: AttachedFile[] | null;
  chosen: string | null;
  disabled: boolean;
  onChoose: (value: string | null) => void;
  onRefresh: () => void;
}>) {
  if (attached === null) {
    return <Loader size='sm' />;
  }
  if (attached.length === 0) {
    return (
      <Text size='sm' c='dimmed' data-testid='ai-no-attachment'>
        No PDF is attached to this record yet. Add the data sheet on the
        Attachments tab, then{' '}
        <Anchor component='button' type='button' size='sm' onClick={onRefresh}>
          check again
        </Anchor>
        .
      </Text>
    );
  }
  return (
    <Select
      aria-label='PDF to read'
      placeholder='Choose a PDF'
      allowDeselect={false}
      disabled={disabled}
      data={attached.map((item) => ({
        value: String(item.pk),
        label: `${item.name} (${formatFileSize(item.size)})`
      }))}
      value={chosen}
      onChange={onChoose}
      onDropdownOpen={onRefresh}
    />
  );
}

function InvenTreeAIPanel({
  context
}: Readonly<{ context: InvenTreePluginContext }>) {
  const features: FeatureInfo[] = context.context?.features ?? [];
  const modelId = Number(context.id);
  const modelType = String(context.model ?? '');
  const [status, setStatus] = useState<Status | null>(null);

  useEffect(() => {
    let current = true;
    getStatus(context.api)
      .then((data) => current && setStatus(data))
      .catch(() => current && setStatus(null));
    return () => {
      current = false;
    };
  }, [context.api]);

  if (!modelId || features.length === 0) {
    return <Alert color='gray'>No AI features are available here.</Alert>;
  }

  return (
    <Stack gap='md'>
      <Group justify='space-between'>
        <Text size='sm' c='dimmed'>
          The assistant only suggests. Nothing changes until you approve it.
        </Text>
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
      {status?.budget_reached && (
        <Alert color='yellow' title='Monthly budget reached'>
          An administrator can raise the budget in the plugin settings.
        </Alert>
      )}
      {features.map((feature) => (
        <FeatureSection
          key={feature.key}
          context={context}
          feature={feature}
          modelType={modelType}
          modelId={modelId}
        />
      ))}
    </Stack>
  );
}

// Called by InvenTree to render the panel.
export function RenderInvenTreeAIPanel(context: InvenTreePluginContext) {
  checkPluginVersion(context);
  return <InvenTreeAIPanel context={context} />;
}

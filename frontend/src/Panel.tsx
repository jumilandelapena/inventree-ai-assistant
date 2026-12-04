import {
  checkPluginVersion,
  type InvenTreePluginContext
} from '@inventreedb/ui';
import {
  Alert,
  Badge,
  Button,
  Card,
  Group,
  Loader,
  Stack,
  Text
} from '@mantine/core';
import { notifications } from '@mantine/notifications';
import { IconSparkles } from '@tabler/icons-react';
import { useCallback, useEffect, useRef, useState } from 'react';

import {
  approveProposal,
  type Decision,
  errorMessage,
  type FeatureInfo,
  getStatus,
  type Job,
  listProposals,
  type Proposal,
  rejectProposal,
  type Status,
  startJob,
  waitForJob
} from './api';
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

  useEffect(() => {
    setProposals([]);
    setError(null);
    setNote(null);
    setResult(null);
    reload();
  }, [reload]);

  const suggest = useCallback(async () => {
    setWorking(true);
    setError(null);
    setNote(null);
    setResult(null);
    try {
      const started = await startJob(context.api, feature.key, modelId);
      const job = await waitForJob(context.api, started, () => !alive.current);
      if (!alive.current) {
        return;
      }
      if (job.status === 'error') {
        setError(job.error || 'That could not be done.');
      } else if (feature.view === 'matches') {
        setResult(job.result);
      } else if (job.result && job.result.proposal === null) {
        setNote(job.result.message ?? 'Nothing to change.');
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
  }, [context.api, feature.key, modelId, reload]);

  const decide = useCallback(
    async (proposal: Proposal, decision: Decision | null) => {
      setDeciding(proposal.pk);
      setError(null);
      try {
        if (decision) {
          await approveProposal(context.api, proposal.pk, decision);
          notifications.show({
            title: 'Saved',
            message: 'The suggestion was applied to this record.',
            color: 'green'
          });
          // Show the new values in the rest of the page.
          context.reloadInstance?.();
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
            disabled={working || !feature.can_run}
            onClick={suggest}
          >
            {working ? 'Thinking...' : feature.action || 'Suggest'}
          </Button>
        </Group>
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
        {result && (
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

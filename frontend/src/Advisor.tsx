import {
  checkPluginVersion,
  getDetailUrl,
  type InvenTreePluginContext,
  ModelType,
  navigateToLink
} from '@inventreedb/ui';
import {
  Accordion,
  Alert,
  Anchor,
  Badge,
  Button,
  Card,
  Group,
  Loader,
  Stack,
  Text,
  Title
} from '@mantine/core';
import { notifications } from '@mantine/notifications';
import { IconSparkles } from '@tabler/icons-react';
import { useCallback, useEffect, useRef, useState } from 'react';

import {
  type Advice,
  approveProposal,
  asAdvice,
  type Decision,
  errorMessage,
  type FeatureInfo,
  getStatus,
  listProposals,
  type Proposal,
  rejectProposal,
  type Status,
  startJob,
  waitForJob
} from './api';
import { AdviceView, levelLabels } from './components/AdviceView';
import { ProposalCard } from './components/ProposalCard';

/** The feature that suggests purchase orders. */
const REORDER = 'reorder_advice';

/** The checks of this page, in the order they are shown. */
const SECTIONS: { feature: string; filterLabel?: string }[] = [
  { feature: 'ops_digest' },
  { feature: REORDER, filterLabel: 'Supplier' },
  { feature: 'build_risk_all' },
  { feature: 'stock_anomalies' }
];

/** The supplier a suggested purchase order is for, from its title. */
function supplierOf(proposal: Proposal): string {
  return proposal.title.replace(/^Purchase order for /, '');
}

/** A purchase order that approving a suggestion created. */
type Created = { pk: number; reference: string; supplier: string };

/** One check: a button that runs it, and what it found. */
function AdvisorSection({
  context,
  feature,
  filterLabel
}: Readonly<{
  context: InvenTreePluginContext;
  feature: FeatureInfo;
  filterLabel?: string;
}>) {
  const [working, setWorking] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [advice, setAdvice] = useState<Advice | null>(null);
  const [proposals, setProposals] = useState<Proposal[]>([]);
  const [deciding, setDeciding] = useState<number | null>(null);
  const [created, setCreated] = useState<Created[]>([]);
  // True once an order was created from a list that was worked out before it.
  const [stale, setStale] = useState(false);
  const orders = feature.key === REORDER;

  // Stop polling when the page is left.
  const alive = useRef(true);
  useEffect(() => {
    alive.current = true;
    return () => {
      alive.current = false;
    };
  }, []);

  // The suggested orders that wait for a decision. They are read from the
  // server, so the ones of an earlier visit or of a colleague show as well.
  const loadOrders = useCallback(async () => {
    if (!orders) {
      return;
    }
    try {
      const found = await listProposals(
        context.api,
        'company',
        null,
        'pending'
      );
      if (alive.current) {
        setProposals(found.filter((item) => item.feature === REORDER));
      }
    } catch {
      // Someone who may not view suppliers has no suggested orders to see.
    }
  }, [context.api, orders]);

  useEffect(() => {
    loadOrders();
  }, [loadOrders]);

  const check = useCallback(async () => {
    setWorking(true);
    setError(null);
    try {
      const started = await startJob(context.api, feature.key, null);
      const job = await waitForJob(context.api, started, () => !alive.current);
      if (!alive.current) {
        return;
      }
      if (job.status === 'error') {
        setError(job.error || 'That could not be done.');
        return;
      }
      setAdvice(asAdvice(job.result));
      setStale(false);
      // A new check replaces the suggestions of the one before.
      await loadOrders();
    } catch (err) {
      if (alive.current) {
        setError(errorMessage(err));
      }
    } finally {
      if (alive.current) {
        setWorking(false);
      }
    }
  }, [context.api, feature.key, loadOrders]);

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
          const pk = done.applied?.purchase_order;
          const reference = done.applied?.reference ?? 'The purchase order';
          if (pk && alive.current) {
            const supplier = supplierOf(proposal);
            setCreated((before) => [...before, { pk, reference, supplier }]);
            setStale(true);
          }
          notifications.show({
            title: 'Draft created',
            message: `${reference} was created as a draft. It is not placed.`,
            color: 'green'
          });
        } else {
          await rejectProposal(context.api, proposal.pk);
          notifications.show({
            title: 'Rejected',
            message: 'Nothing was ordered.',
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
          await loadOrders();
        }
      }
    },
    [context.api, loadOrders]
  );

  const waiting = (
    <>
      {created.length > 0 && (
        <Alert
          variant='light'
          color='green'
          title={
            created.length === 1
              ? 'Draft purchase order created'
              : 'Draft purchase orders created'
          }
          data-testid='ai-advisor-created'
        >
          <Stack gap={2}>
            {created.map((order) => (
              <Text size='sm' key={order.pk}>
                <Anchor
                  size='sm'
                  fw={500}
                  href={getDetailUrl(ModelType.purchaseorder, order.pk, true)}
                  onClick={(event) =>
                    navigateToLink(
                      getDetailUrl(ModelType.purchaseorder, order.pk),
                      context.navigate,
                      event
                    )
                  }
                >
                  {order.reference}
                </Anchor>{' '}
                for {order.supplier}
              </Text>
            ))}
            {stale && (
              <Text size='sm' c='dimmed'>
                The list below was worked out before. Check again to bring it up
                to date.
              </Text>
            )}
          </Stack>
        </Alert>
      )}
      {proposals.length > 0 && (
        <Stack gap='xs' data-testid='ai-advisor-orders'>
          <Text size='sm' fw={600}>
            {proposals.length === 1
              ? 'Suggested purchase order'
              : `Suggested purchase orders (${proposals.length})`}
          </Text>
          <Text size='sm' c='dimmed'>
            One per supplier. Open one, change a quantity or leave a line out,
            then approve. The order is created as a draft and is not placed.
          </Text>
          <Accordion
            multiple
            variant='separated'
            defaultValue={
              proposals.length === 1 ? [String(proposals[0].pk)] : []
            }
          >
            {proposals.map((proposal) => (
              <Accordion.Item
                key={proposal.pk}
                value={String(proposal.pk)}
                data-testid='ai-advisor-order'
              >
                <Accordion.Control>
                  <Group justify='space-between' wrap='nowrap' pr='sm'>
                    <Text size='sm' fw={500}>
                      {supplierOf(proposal)}
                    </Text>
                    <Text size='sm' c='dimmed'>
                      {proposal.rows.length === 1
                        ? '1 line'
                        : `${proposal.rows.length} lines`}
                    </Text>
                  </Group>
                </Accordion.Control>
                <Accordion.Panel>
                  <ProposalCard
                    proposal={proposal}
                    busy={deciding === proposal.pk}
                    onApprove={(decision) => decide(proposal, decision)}
                    onReject={() => decide(proposal, null)}
                  />
                </Accordion.Panel>
              </Accordion.Item>
            ))}
          </Accordion>
        </Stack>
      )}
    </>
  );

  return (
    <Card withBorder padding='md' data-testid={`ai-advisor-${feature.key}`}>
      <Stack gap='sm'>
        <Group justify='space-between' wrap='nowrap' align='flex-start'>
          <Stack gap={2}>
            <Text fw={600}>{feature.title}</Text>
            <Text size='sm' c='dimmed'>
              {feature.description}
            </Text>
          </Stack>
          <Button
            style={{ flexShrink: 0 }}
            leftSection={
              working ? (
                <Loader size={16} color='white' />
              ) : (
                <IconSparkles size={16} />
              )
            }
            disabled={working}
            onClick={check}
          >
            {working ? 'Checking...' : advice ? 'Check again' : 'Check'}
          </Button>
        </Group>
        {error && (
          <Alert color='red' title='That did not work' data-testid='ai-error'>
            {error}
          </Alert>
        )}
        {advice ? (
          <AdviceView
            context={context}
            advice={advice}
            labels={levelLabels(feature.key)}
            filterLabel={filterLabel}
          >
            {waiting}
          </AdviceView>
        ) : (
          waiting
        )}
      </Stack>
    </Card>
  );
}

/**
 * A page of checks on the whole inventory: what to order, which build orders
 * are held up, and which stock does not add up. The plugin works the numbers
 * out. The assistant explains them.
 */
function InvenTreeAIAdvisor({
  context
}: Readonly<{ context: InvenTreePluginContext }>) {
  const [status, setStatus] = useState<Status | null>(null);
  const [failed, setFailed] = useState<string | null>(null);

  useEffect(() => {
    let current = true;
    getStatus(context.api)
      .then((data) => current && setStatus(data))
      .catch((err) => current && setFailed(errorMessage(err)));
    return () => {
      current = false;
    };
  }, [context.api]);

  const sections = SECTIONS.flatMap((section) => {
    const feature = status?.features.find(
      (item) => item.key === section.feature && item.enabled && item.can_run
    );
    return feature ? [{ ...section, info: feature }] : [];
  });

  return (
    <Stack gap='md' p='md' maw={1100} data-testid='ai-advisor'>
      <Group justify='space-between'>
        <Group gap='xs'>
          <IconSparkles size={22} />
          <Title order={3}>AI Advisor</Title>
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
      <Text size='sm' c='dimmed'>
        The plugin works these numbers out from your stock, your orders and the
        stock history. The assistant only explains them: a sentence of it that
        states a number which is not in the data is left out. Nothing is ordered
        or changed until you approve it.
      </Text>
      {status?.budget_reached && (
        <Alert color='yellow' title='Monthly budget reached'>
          An administrator can raise the budget in the plugin settings.
        </Alert>
      )}
      {failed && (
        <Alert color='red' title='That did not work' data-testid='ai-error'>
          {failed}
        </Alert>
      )}
      {status === null && !failed && <Loader size='sm' />}
      {status !== null && sections.length === 0 && (
        <Alert color='gray' data-testid='ai-advisor-off'>
          The checks of this page are switched off, or you may not view the
          records they are about.
        </Alert>
      )}
      {sections.map((section) => (
        <AdvisorSection
          key={section.feature}
          context={context}
          feature={section.info}
          filterLabel={section.filterLabel}
        />
      ))}
    </Stack>
  );
}

// Called by InvenTree to render the page.
export function RenderInvenTreeAIAdvisor(context: InvenTreePluginContext) {
  checkPluginVersion(context);
  return <InvenTreeAIAdvisor context={context} />;
}

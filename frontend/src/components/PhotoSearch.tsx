import {
  ApiEndpoints,
  apiUrl,
  type InvenTreePluginContext,
  ModelType
} from '@inventreedb/ui';
import {
  Alert,
  Badge,
  Button,
  FileInput,
  Group,
  Paper,
  Stack,
  Text,
  Title
} from '@mantine/core';
import { IconCamera, IconPlus } from '@tabler/icons-react';
import { useCallback, useEffect, useRef, useState } from 'react';

import {
  errorMessage,
  type FeatureInfo,
  type Job,
  type NewPart,
  startJob,
  uploadFile,
  waitForJob
} from '../api';
import { HitTable } from './HitTable';

/**
 * Find a part from a photo of its label. The label is read once, the part is
 * looked up by the numbers on it and by what it is, and when nothing fits the
 * form for a new part opens with the label's text filled in.
 */
export function PhotoSearch({
  context,
  feature
}: Readonly<{ context: InvenTreePluginContext; feature: FeatureInfo }>) {
  const [file, setFile] = useState<File | null>(null);
  const [working, setWorking] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [result, setResult] = useState<Job['result']>(null);

  // Stop polling when the page is left.
  const alive = useRef(true);
  useEffect(() => {
    alive.current = true;
    return () => {
      alive.current = false;
    };
  }, []);

  const read = useCallback(async () => {
    if (!file) {
      return;
    }
    setWorking(true);
    setError(null);
    setResult(null);
    try {
      const sent = await uploadFile(context.api, feature.key, file);
      const started = await startJob(context.api, feature.key, null, {
        document: sent.pk
      });
      const job = await waitForJob(context.api, started, () => !alive.current);
      if (!alive.current) {
        return;
      }
      if (job.status === 'error') {
        setError(job.error || 'The photo could not be read.');
      } else {
        setResult(job.result);
        setFile(null);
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
  }, [context.api, feature.key, file]);

  const createPart = useCallback(
    (part: NewPart) => {
      // InvenTree's own form: the person checks every field before saving.
      context.forms.openCreate({
        url: apiUrl(ApiEndpoints.part_list),
        title: 'New part from the photo',
        modelType: ModelType.part,
        follow: true,
        fields: {
          category: {},
          name: {},
          IPN: {},
          description: {},
          keywords: {},
          units: {},
          component: {},
          purchaseable: {},
          active: {}
        },
        initialData: part
      });
    },
    [context.forms]
  );

  const seen = result?.read;
  const exact = result?.exact ?? [];
  const similar = result?.results ?? [];
  const fresh = result?.new_part ?? null;

  return (
    <Paper withBorder p='md' data-testid='ai-photo'>
      <Stack gap='sm'>
        <Group gap='xs'>
          <IconCamera size={20} />
          <Title order={4}>{feature.title}</Title>
        </Group>
        <Text size='sm' c='dimmed'>
          Take or choose a photo of the label on a bag, reel or box. The photo
          is read once and then deleted.
        </Text>
        <Group wrap='nowrap' align='flex-start'>
          <FileInput
            style={{ flex: 1 }}
            aria-label='Photo of a label'
            placeholder='Choose a photo'
            accept={feature.accept || 'image/*'}
            clearable
            disabled={working || !feature.can_run}
            value={file}
            onChange={setFile}
          />
          <Button
            loading={working}
            disabled={!file || !feature.can_run}
            leftSection={<IconCamera size={16} />}
            onClick={read}
          >
            {feature.action || 'Read photo'}
          </Button>
        </Group>
        {error && (
          <Alert color='red' title='That did not work' data-testid='ai-error'>
            {error}
          </Alert>
        )}
        {result && (
          <Stack gap='sm' data-testid='ai-photo-result'>
            {seen && (seen.shows || seen.part_numbers.length > 0) && (
              <Stack gap={4} data-testid='ai-photo-read'>
                <Text size='sm'>
                  <Text span fw={600}>
                    On the photo:
                  </Text>{' '}
                  {seen.shows}
                </Text>
                <Group gap='xs'>
                  {seen.part_numbers.map((number) => (
                    <Badge key={number} variant='light' tt='none'>
                      {number}
                    </Badge>
                  ))}
                  {seen.manufacturer && (
                    <Text size='sm' c='dimmed'>
                      {seen.manufacturer}
                    </Text>
                  )}
                  {seen.quantity && (
                    <Text size='sm' c='dimmed'>
                      · {seen.quantity}
                    </Text>
                  )}
                </Group>
                {seen.notes && (
                  <Text size='xs' c='dimmed' fs='italic'>
                    {seen.notes}
                  </Text>
                )}
              </Stack>
            )}
            {result.message && (
              <Alert color='blue' data-testid='ai-note'>
                {result.message}
              </Alert>
            )}
            {exact.length > 0 && (
              <Stack gap={4}>
                <Text size='sm' fw={600}>
                  Parts with this number
                </Text>
                <HitTable
                  context={context}
                  hits={exact}
                  why='Why'
                  rowTestId='ai-photo-exact'
                />
              </Stack>
            )}
            {similar.length > 0 && (
              <Stack gap={4}>
                <Text size='sm' fw={600}>
                  {exact.length > 0 ? 'Other similar parts' : 'Similar parts'}
                </Text>
                <HitTable
                  context={context}
                  hits={similar}
                  rowTestId='ai-photo-similar'
                />
              </Stack>
            )}
            {fresh && (
              <Group
                justify='space-between'
                wrap='nowrap'
                data-testid='ai-photo-new'
              >
                <Stack gap={0}>
                  <Text size='sm' fw={600}>
                    Not the part you hold? Start a new one: {fresh.name}
                  </Text>
                  <Text size='xs' c='dimmed'>
                    {fresh.description}
                  </Text>
                </Stack>
                {result.can_create && (
                  <Button
                    variant='light'
                    style={{ flexShrink: 0 }}
                    leftSection={<IconPlus size={16} />}
                    onClick={() => createPart(fresh)}
                  >
                    New part
                  </Button>
                )}
              </Group>
            )}
          </Stack>
        )}
      </Stack>
    </Paper>
  );
}

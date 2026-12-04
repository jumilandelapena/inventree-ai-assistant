import {
  checkPluginVersion,
  type InvenTreePluginContext
} from '@inventreedb/ui';
import {
  Alert,
  Badge,
  Button,
  Group,
  Stack,
  Text,
  TextInput,
  Title
} from '@mantine/core';
import { IconSearch, IconSparkles } from '@tabler/icons-react';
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
  type Job,
  type Status,
  startJob,
  waitForJob
} from './api';
import { HitTable } from './components/HitTable';
import { PhotoSearch } from './components/PhotoSearch';

const FEATURE = 'part_search';
const PHOTO_FEATURE = 'part_photo';

const EXAMPLES = [
  '100nF capacitor 0603',
  'M3 stainless steel screw',
  'RS232 transceiver',
  'blue paint'
];

/**
 * A page to find parts: by a description in plain words, or by a photo of a
 * label. A text index picks candidates, the model keeps the ones that really
 * match and says why.
 */
function InvenTreeAISearch({
  context
}: Readonly<{ context: InvenTreePluginContext }>) {
  const [query, setQuery] = useState('');
  const [working, setWorking] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [result, setResult] = useState<Job['result']>(null);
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

  const search = useCallback(
    async (text: string) => {
      const wanted = text.trim();
      if (wanted.length < 2) {
        setError('Type what you are looking for.');
        return;
      }
      setWorking(true);
      setError(null);
      try {
        const started = await startJob(context.api, FEATURE, null, {
          query: wanted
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
          setResult(null);
          setError(job.error || 'The search could not be done.');
        } else {
          setResult(job.result);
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
    search(query);
  };

  const hits = result?.results ?? [];
  // Until the status is known, the search is shown as usual.
  const usable = (key: string) =>
    status?.features.find(
      (feature) => feature.key === key && feature.enabled && feature.can_run
    );
  const searchOn = status === null || usable(FEATURE) !== undefined;
  const photo = usable(PHOTO_FEATURE);

  return (
    <Stack gap='md' p='md' maw={1100} mx='auto' data-testid='ai-search'>
      <Group justify='space-between'>
        <Group gap='xs'>
          <IconSparkles size={24} />
          <Title order={3}>AI part search</Title>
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
      {searchOn && (
        <>
          <Text size='sm' c='dimmed'>
            Describe the part in your own words: what it is, and any value, size
            or package you need.
          </Text>
          <form onSubmit={submit}>
            <Group wrap='nowrap' align='flex-start'>
              <TextInput
                style={{ flex: 1 }}
                aria-label='Search parts in plain words'
                placeholder='5 V regulator in SOT-23'
                maxLength={200}
                value={query}
                disabled={working}
                onChange={(event) => setQuery(event.currentTarget.value)}
              />
              <Button
                type='submit'
                loading={working}
                leftSection={<IconSearch size={16} />}
              >
                Search
              </Button>
            </Group>
          </form>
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
                disabled={working}
                onClick={() => {
                  setQuery(example);
                  search(example);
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
      {result && (
        <Stack gap='sm' data-testid='ai-search-result'>
          {result.interpretation && (
            <Text size='sm'>
              <Text span fw={600}>
                Understood as:
              </Text>{' '}
              {result.interpretation}
            </Text>
          )}
          {result.message && (
            <Alert color='blue' data-testid='ai-note'>
              {result.message}
            </Alert>
          )}
          {hits.length > 0 && <HitTable context={context} hits={hits} />}
          {hits.length > 0 && (
            <Text size='xs' c='dimmed'>
              {hits.length} of {result.considered ?? hits.length} candidates
              kept.
            </Text>
          )}
        </Stack>
      )}
      {photo && <PhotoSearch context={context} feature={photo} />}
    </Stack>
  );
}

// Called by InvenTree to render the page.
export function RenderInvenTreeAISearch(context: InvenTreePluginContext) {
  checkPluginVersion(context);
  return <InvenTreeAISearch context={context} />;
}

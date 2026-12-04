import {
  getDetailUrl,
  type InvenTreePluginContext,
  ModelType,
  navigateToLink
} from '@inventreedb/ui';
import { Anchor } from '@mantine/core';

/** The name of a part as a link to its page (Ctrl+click opens a new tab). */
export function PartLink({
  context,
  partId,
  name
}: Readonly<{
  context: InvenTreePluginContext;
  partId: number;
  name: string;
}>) {
  return (
    <Anchor
      size='sm'
      fw={500}
      href={getDetailUrl(ModelType.part, partId, true)}
      onClick={(event) =>
        navigateToLink(
          getDetailUrl(ModelType.part, partId),
          context.navigate,
          event
        )
      }
    >
      {name}
    </Anchor>
  );
}

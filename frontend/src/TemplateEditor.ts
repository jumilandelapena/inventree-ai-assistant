/**
 * The "Draft with AI" tab of InvenTree's editor for label and report templates.
 *
 * InvenTree hands a plugin editor a bare DOM node, not a place in its React
 * tree, so this file builds its few elements by hand. The colours come from
 * Mantine's CSS variables, so it follows the light and the dark theme.
 *
 * The tab holds the template code like any other editor tab: InvenTree gives
 * it the code when it opens and asks for it back on save. A draft only
 * replaces what is in the box. Saving stays with InvenTree's own button.
 */
import type { AxiosInstance } from 'axios';

import { errorMessage, startJob, type TemplateDraft, waitForJob } from './api';

type Handlers = {
  setCode: (code: string) => void;
  getCode: () => string;
};

type EditorArgs = {
  featureContext: {
    ref: HTMLElement;
    registerHandlers: (handlers: Handlers) => void;
    template: { pk: number };
  };
  inventreeContext: { api: AxiosInstance };
  serverContext?: { kind?: 'label' | 'report' };
};

const FEATURE = 'template_draft';
const MAX_REQUEST = 600;

const EXAMPLES = {
  label:
    'For example: QR code on the left, the part name in bold, the IPN below it',
  report:
    'For example: supplier and target date at the top, then a table of the lines'
};

const STYLE = `
.iai-te { display: flex; flex-direction: column; gap: 8px; flex: 1; min-width: 0;
  padding: 8px 0; font-family: var(--mantine-font-family, sans-serif);
  font-size: 14px; color: var(--mantine-color-text, inherit); }
.iai-te p { margin: 0; }
.iai-te-hint { font-size: 13px; color: var(--mantine-color-dimmed, #868e96); }
.iai-te-label { font-size: 13px; font-weight: 600; }
.iai-te textarea { width: 100%; box-sizing: border-box; padding: 8px;
  border: 1px solid var(--mantine-color-default-border, #ced4da);
  border-radius: var(--mantine-radius-sm, 4px);
  background: var(--mantine-color-default, #fff); color: inherit; font: inherit;
  resize: vertical; }
.iai-te textarea:focus-visible, .iai-te button:focus-visible {
  outline: 2px solid var(--mantine-primary-color-filled, #228be6);
  outline-offset: 1px; }
.iai-te textarea.iai-te-code { flex: 1; min-height: 260px; white-space: pre;
  font-family: var(--mantine-font-family-monospace, monospace);
  font-size: 12.5px; line-height: 1.5; tab-size: 4; }
.iai-te-row { display: flex; gap: 8px; align-items: center; flex-wrap: wrap; }
.iai-te button { padding: 6px 14px; border: 1px solid transparent;
  border-radius: var(--mantine-radius-sm, 4px); font: inherit; font-weight: 600;
  cursor: pointer; background: var(--mantine-primary-color-filled, #228be6);
  color: var(--mantine-color-white, #fff); }
.iai-te button[disabled] { opacity: 0.55; cursor: not-allowed; }
.iai-te button.iai-te-plain { background: transparent; color: inherit;
  font-weight: 500; border-color: var(--mantine-color-default-border, #ced4da); }
.iai-te-box { padding: 8px 10px; border-radius: var(--mantine-radius-sm, 4px);
  font-size: 13px; display: flex; flex-direction: column; gap: 4px; }
.iai-te-box ul { margin: 0; padding-left: 18px; }
.iai-te-ok { background: var(--mantine-color-blue-light, rgba(34, 139, 230, 0.1)); }
.iai-te-bad { background: var(--mantine-color-red-light, rgba(250, 82, 82, 0.1)); }
.iai-te-warn { background: var(--mantine-color-yellow-light, rgba(250, 176, 5, 0.15)); }
`;

/** A new element with a class, a text and attributes. Text is never read as HTML. */
function make<K extends keyof HTMLElementTagNameMap>(
  tag: K,
  options: {
    className?: string;
    text?: string;
    testId?: string;
    attrs?: Record<string, string>;
  } = {},
  children: HTMLElement[] = []
): HTMLElementTagNameMap[K] {
  const element = document.createElement(tag);
  if (options.className) {
    element.className = options.className;
  }
  if (options.text !== undefined) {
    element.textContent = options.text;
  }
  if (options.testId) {
    element.dataset.testid = options.testId;
  }
  for (const [name, value] of Object.entries(options.attrs ?? {})) {
    element.setAttribute(name, value);
  }
  element.append(...children);
  return element;
}

/** A box with a first line and, below it, a list. */
function box(kind: 'ok' | 'bad' | 'warn', lines: string[], items: string[]) {
  const children: HTMLElement[] = lines.map((text) => make('p', { text }));
  if (items.length > 0) {
    children.push(
      make(
        'ul',
        {},
        items.map((text) => make('li', { text }))
      )
    );
  }
  return make('div', { className: `iai-te-box iai-te-${kind}` }, children);
}

/** What a finished draft says to the person, as boxes. */
function report(draft: TemplateDraft): HTMLElement[] {
  if (!draft.drafted) {
    return [
      box(
        'bad',
        [draft.message ?? 'No template was drafted.'],
        draft.problems ?? []
      )
    ];
  }
  const lines = [draft.explanation ?? ''];
  if (draft.reads && draft.reads.length > 0) {
    lines.push(`It reads: ${draft.reads.join(', ')}.`);
  }
  lines.push(
    draft.same
      ? 'The draft is the same as the template that was in the box.'
      : 'The draft is in the box below. It is not saved: look at the preview first, then save it with the button at the top.'
  );
  const boxes = [
    box(
      'ok',
      lines.filter((text) => text !== ''),
      []
    )
  ];
  if (draft.warnings && draft.warnings.length > 0) {
    boxes.push(box('warn', ['Check before you save:'], draft.warnings));
  }
  return boxes;
}

// Called by InvenTree when the tab is opened. Returns what to do when it closes.
export function getTemplateEditor({
  featureContext,
  inventreeContext,
  serverContext
}: EditorArgs): () => void {
  const { ref, registerHandlers, template } = featureContext;
  const api = inventreeContext.api;
  const kind = serverContext?.kind === 'report' ? 'report' : 'label';
  let alive = true;
  let working = false;
  // The code a draft replaced, to put it back.
  let before: string | null = null;

  const prompt = make('textarea', {
    testId: 'ai-template-prompt',
    attrs: {
      id: 'iai-te-prompt',
      rows: '3',
      maxlength: String(MAX_REQUEST),
      placeholder: EXAMPLES[kind]
    }
  });
  const code = make('textarea', {
    className: 'iai-te-code',
    testId: 'ai-template-code',
    attrs: { id: 'iai-te-code', spellcheck: 'false', wrap: 'off' }
  });
  const draftButton = make('button', {
    text: 'Draft',
    testId: 'ai-template-draft',
    attrs: { type: 'button' }
  });
  const undoButton = make('button', {
    className: 'iai-te-plain',
    text: 'Put back what was there',
    testId: 'ai-template-undo',
    attrs: { type: 'button', hidden: '' }
  });
  const status = make('span', {
    className: 'iai-te-hint',
    attrs: { role: 'status', 'aria-live': 'polite' }
  });
  const result = make('div', {
    className: 'iai-te-row',
    testId: 'ai-template-result',
    attrs: { 'aria-live': 'polite' }
  });
  result.style.flexDirection = 'column';
  result.style.alignItems = 'stretch';

  const root = make(
    'div',
    { className: 'iai-te', testId: 'ai-template-editor' },
    [
      make('style', { text: STYLE }),
      make('p', {
        className: 'iai-te-hint',
        text: `Say what the ${kind} should show. The assistant writes a draft and puts it in the box below. It never saves a template: you do, after you have looked at it.`
      }),
      make('label', {
        className: 'iai-te-label',
        text: `What the ${kind} should show`,
        attrs: { for: 'iai-te-prompt' }
      }),
      prompt,
      make('div', { className: 'iai-te-row' }, [
        draftButton,
        undoButton,
        status
      ]),
      result,
      make('label', {
        className: 'iai-te-label',
        text: 'Template code',
        attrs: { for: 'iai-te-code' }
      }),
      code
    ]
  );

  const refresh = () => {
    draftButton.disabled = working || prompt.value.trim().length < 3;
    draftButton.textContent = working ? 'Drafting...' : 'Draft';
    undoButton.hidden = before === null || working;
  };

  const show = (boxes: HTMLElement[]) => {
    result.replaceChildren(...boxes);
  };

  const draft = async () => {
    if (working || prompt.value.trim().length < 3) {
      return;
    }
    working = true;
    status.textContent = 'The assistant is writing the template.';
    show([]);
    refresh();
    try {
      const started = await startJob(api, FEATURE, null, {
        kind,
        template: template.pk,
        prompt: prompt.value,
        code: code.value
      });
      const job = await waitForJob(api, started, () => !alive);
      if (!alive) {
        return;
      }
      if (job.status === 'error') {
        show([box('bad', [job.error || 'That could not be done.'], [])]);
        return;
      }
      const drafted = job.result as unknown as TemplateDraft;
      if (drafted.drafted && drafted.template && !drafted.same) {
        before = code.value;
        code.value = drafted.template;
      }
      show(report(drafted));
    } catch (err) {
      if (alive) {
        show([box('bad', [errorMessage(err)], [])]);
      }
    } finally {
      working = false;
      if (alive) {
        status.textContent = '';
        refresh();
      }
    }
  };

  draftButton.addEventListener('click', draft);
  prompt.addEventListener('input', refresh);
  prompt.addEventListener('keydown', (event) => {
    if (event.key === 'Enter' && (event.ctrlKey || event.metaKey)) {
      event.preventDefault();
      draft();
    }
  });
  undoButton.addEventListener('click', () => {
    if (before !== null) {
      code.value = before;
      before = null;
      show([box('ok', ['The template from before is back in the box.'], [])]);
      refresh();
    }
  });

  registerHandlers({
    setCode: (text) => {
      code.value = text ?? '';
      before = null;
      refresh();
    },
    getCode: () => code.value
  });

  refresh();
  ref.replaceChildren(root);

  return () => {
    alive = false;
  };
}

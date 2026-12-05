import { readFileSync } from 'node:fs';
import { fileURLToPath } from 'node:url';

import {
  type APIRequestContext,
  expect,
  type Page,
  test
} from '@playwright/test';

import {
  ADMIN,
  basicAuth,
  createPart,
  deleteParts,
  findCategory,
  findPart,
  login,
  openFeature,
  partParameters
} from './helpers';

/**
 * Data sheet reader, photo look-up and BOM import, on the demo dataset with
 * the mock backend. The mock knows the sample files in demo/ by their hash,
 * so those are the files used here.
 */
const headers = basicAuth(ADMIN);
const demo = (name: string) =>
  fileURLToPath(new URL(`../../demo/${name}`, import.meta.url));

const CAPACITORS = 'Electronics/Passives/Capacitors';
const CAPACITOR = 'E2E_C_10uF_0805';
const ASSEMBLY = 'E2E Widget Controller Board';
const MAKER = 'Kestrel Passive Components';
const MPN = 'KPC0603X104K050';
const SWITCH = 'Tactile switch 6x6x5mm SPST-NO';

function rows(data: any): any[] {
  return Array.isArray(data) ? data : data.results;
}

/** Wait until no pop-up message covers the page (for a clean screenshot). */
async function quiet(page: Page) {
  // A message stays for as long as the mouse rests on it.
  await page.mouse.move(5, 5);
  await expect(page.locator('.mantine-Notification-root')).toHaveCount(0, {
    timeout: 20_000
  });
}

async function removeMaker(request: APIRequestContext) {
  const found = await request.get('/api/company/', {
    params: { search: MAKER },
    headers
  });
  for (const company of rows(await found.json())) {
    if (company.name !== MAKER) {
      continue;
    }
    const parts = await request.get('/api/company/part/manufacturer/', {
      params: { manufacturer: company.pk },
      headers
    });
    for (const part of rows(await parts.json())) {
      await request.delete(`/api/company/part/manufacturer/${part.pk}/`, {
        headers
      });
    }
    await request.patch(`/api/company/${company.pk}/`, {
      data: { active: false },
      headers
    });
    await request.delete(`/api/company/${company.pk}/`, { headers });
  }
}

async function removeImports(request: APIRequestContext, partId: number) {
  const found = await request.get('/api/importer/session/', { headers });
  for (const session of rows(await found.json())) {
    if (session.field_overrides?.part === partId) {
      await request.delete(`/api/importer/session/${session.pk}/`, {
        headers
      });
    }
  }
}

test.afterAll(async ({ request }) => {
  for (const name of [CAPACITOR, ASSEMBLY, SWITCH]) {
    await deleteParts(request, name);
  }
  await removeMaker(request);
});

test('data sheet: values are read from the attached PDF, with their page', async ({
  page,
  request
}) => {
  const partId = await createPart(request, {
    name: CAPACITOR,
    description: 'Ceramic capacitor, 10uF in 0805 SMD package',
    category: await findCategory(request, CAPACITORS)
  });

  await login(page, ADMIN);
  const section = await openFeature(page, partId, 'part_datasheet');
  // Nothing to read yet.
  await expect(section.getByTestId('ai-no-attachment')).toBeVisible();
  await expect(section.getByRole('button', { name: 'Read' })).toBeDisabled();

  const attached = await request.post('/api/attachment/', {
    headers,
    multipart: {
      model_type: 'part',
      model_id: String(partId),
      attachment: {
        name: 'datasheet-capacitor.pdf',
        mimeType: 'application/pdf',
        buffer: readFileSync(demo('datasheet-capacitor.pdf'))
      }
    }
  });
  expect(attached.ok(), await attached.text()).toBeTruthy();

  await section.getByRole('button', { name: 'check again' }).click();
  // The only PDF is chosen right away.
  await expect(section.getByLabel('PDF to read')).toHaveValue(
    /datasheet-capacitor\.pdf/
  );
  await section.getByRole('button', { name: 'Read' }).click();

  const proposal = section.getByTestId('ai-proposal');
  await expect(proposal).toBeVisible({ timeout: 60_000 });
  await expect(proposal).toContainText('Parameters from datasheet-capacitor');
  await expect(proposal).toContainText('Page 1: "Rated voltage 25 V DC"');
  await expect(proposal).toContainText('Page 2: "Length (L) 2.00 ± 0.20"');
  // The category's default package (0603) is corrected from the data sheet.
  await expect(proposal.getByLabel('Suggested package')).toHaveValue('0805');
  await quiet(page);
  await section.screenshot({ path: 'e2e/output/datasheet.png' });

  await proposal.getByRole('button', { name: 'Approve and save' }).click();
  await expect(
    page.getByText('The suggestion was applied to this record.')
  ).toBeVisible();
  const values = await partParameters(request, partId);
  expect(values.Capacitance).toBe('10uF');
  expect(values.Package).toBe('0805');
  expect(values.Voltage).toBe('25');
  expect(values['Temperature Coefficient']).toBe('X7R');
});

test('photo: a label is matched to the part that carries its number', async ({
  page,
  request
}) => {
  const capacitor = await findPart(request, 'C_100nF_0603');
  await removeMaker(request);
  const maker = await request.post('/api/company/', {
    data: { name: MAKER, is_manufacturer: true, is_supplier: false },
    headers
  });
  expect(maker.ok(), await maker.text()).toBeTruthy();
  const made = await request.post('/api/company/part/manufacturer/', {
    data: { part: capacitor, manufacturer: (await maker.json()).pk, MPN },
    headers
  });
  expect(made.ok(), await made.text()).toBeTruthy();

  await login(page, ADMIN);
  await page.goto('/web/plugin/inventree-ai/search');
  const photo = page.getByTestId('ai-photo');
  await expect(photo).toBeVisible();
  await expect(
    photo.getByRole('button', { name: 'Read photo' })
  ).toBeDisabled();
  await photo
    .locator('input[type=file]')
    .setInputFiles(demo('label-capacitor.jpg'));
  await photo.getByRole('button', { name: 'Read photo' }).click();

  const result = photo.getByTestId('ai-photo-result');
  await expect(result).toBeVisible({ timeout: 60_000 });
  await expect(result.getByTestId('ai-photo-read')).toContainText(MPN);
  const exact = result.getByTestId('ai-photo-exact');
  await expect(exact).toHaveCount(1);
  await expect(exact).toContainText('C_100nF_0603');
  await expect(exact).toContainText('manufacturer part number');
  await expect(result.getByTestId('ai-photo-new')).toContainText(
    'MLCC 100nF 50V X7R 0603'
  );
  await quiet(page);
  await photo.screenshot({ path: 'e2e/output/photo.png' });

  await exact.getByRole('link', { name: 'C_100nF_0603' }).click();
  await expect(page).toHaveURL(new RegExp(`/web/part/${capacitor}/`));
});

test('photo: an unknown part opens the new-part form, filled in', async ({
  page,
  request
}) => {
  await deleteParts(request, SWITCH);
  await login(page, ADMIN);
  await page.goto('/web/plugin/inventree-ai/search');
  const photo = page.getByTestId('ai-photo');
  await photo
    .locator('input[type=file]')
    .setInputFiles(demo('label-switch.jpg'));
  await photo.getByRole('button', { name: 'Read photo' }).click();

  const result = photo.getByTestId('ai-photo-result');
  await expect(result.getByTestId('ai-note')).toContainText(
    'No part in the inventory matches',
    { timeout: 60_000 }
  );
  await expect(result.getByTestId('ai-photo-exact')).toHaveCount(0);
  const fresh = result.getByTestId('ai-photo-new');
  await expect(fresh).toContainText(SWITCH);
  await quiet(page);
  await photo.screenshot({ path: 'e2e/output/photo-new-part.png' });

  await fresh.getByRole('button', { name: 'New part' }).click();
  const dialog = page.getByRole('dialog');
  await expect(dialog).toContainText('New part from the photo');
  await expect(dialog.getByLabel('text-field-name')).toHaveValue(SWITCH);
  await expect(dialog.getByLabel('text-field-description')).toHaveValue(
    'Tactile switch, 6x6x5mm, SPST-NO, 12V 50mA'
  );
  await page.screenshot({ path: 'e2e/output/photo-form.png' });

  // Nothing exists until the person saves the form.
  const before = await request.get('/api/part/', {
    params: { search: SWITCH },
    headers
  });
  expect(rows(await before.json()).some((p) => p.name === SWITCH)).toBeFalsy();

  await dialog.getByRole('button', { name: 'Submit' }).click();
  await expect(page).toHaveURL(/\/web\/part\/\d+\//, { timeout: 30_000 });
  const created = await findPart(request, SWITCH);
  expect(page.url()).toContain(`/web/part/${created}/`);
});

test('BOM import: a messy file opens the import screen with its columns matched', async ({
  page,
  request
}) => {
  await deleteParts(request, ASSEMBLY);
  const made = await request.post('/api/part/', {
    data: {
      name: ASSEMBLY,
      description: 'Controller board, for the import test',
      assembly: true,
      component: false
    },
    headers
  });
  expect(made.ok(), await made.text()).toBeTruthy();
  const partId = (await made.json()).pk;
  await removeImports(request, partId);

  await login(page, ADMIN);
  const section = await openFeature(page, partId, 'part_bom_import');
  const start = section.getByRole('button', { name: 'Read file' });
  await expect(start).toBeDisabled();
  await section
    .locator('input[type=file]')
    .setInputFiles(demo('bom-messy.csv'));
  await start.click();

  const proposal = section.getByTestId('ai-proposal');
  await expect(proposal).toBeVisible({ timeout: 60_000 });
  await expect(proposal).toContainText(
    `Import bom-messy.csv as the BOM of ${ASSEMBLY}`
  );
  await expect(proposal).toContainText('The column titles are on line 4');
  await expect(proposal.getByTestId('ai-row-sub_part')).toContainText(
    'Column "Part Number"'
  );
  await expect(proposal.getByTestId('ai-row-reference')).toContainText(
    'Column "Designators"'
  );
  await expect(proposal).toContainText('Column "Qty."');
  // A column has no "now" to compare with.
  await expect(proposal).not.toContainText('Now:');
  await quiet(page);
  await section.screenshot({ path: 'e2e/output/bom-import.png' });

  await proposal
    .getByRole('button', { name: 'Approve and open import' })
    .click();

  // InvenTree's own import screen, with the columns already matched.
  const drawer = page.getByRole('dialog');
  await expect(drawer).toContainText('Mapping data columns to database fields');
  await quiet(page);
  await page.screenshot({ path: 'e2e/output/bom-import-drawer.png' });
  await drawer.getByRole('button', { name: 'Accept Column Mapping' }).click();
  // InvenTree found each part by its name. The person imports the lines here.
  await expect(drawer).toContainText('Processing Data', { timeout: 30_000 });
  await expect(drawer).toContainText('MAX232IDR');
  await expect(drawer).toContainText('RS232 level shifter');
  await expect(drawer).toContainText('1 - 5 / 5');
  await page.screenshot({ path: 'e2e/output/bom-import-rows.png' });

  // Nothing was imported by the assistant.
  const bom = await request.get('/api/bom/', {
    params: { part: partId },
    headers
  });
  expect(rows(await bom.json())).toHaveLength(0);
  await removeImports(request, partId);
});

test('BOM import: only an assembly gets the feature', async ({
  page,
  request
}) => {
  const resistor = await findPart(request, 'R_100K_0603_1%');
  await login(page, ADMIN);
  await openFeature(page, resistor, 'part_description');
  await expect(page.getByTestId('ai-feature-part_bom_import')).toHaveCount(0);
  await expect(page.getByTestId('ai-feature-part_datasheet')).toBeVisible();
});

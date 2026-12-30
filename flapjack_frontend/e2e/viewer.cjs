// Run only against a disposable local stack. Creates a user and synthetic data.
// npm install --prefix /tmp/flapjack-tests playwright@1.66.1
// NODE_PATH=/tmp/flapjack-tests/node_modules node e2e/viewer.cjs
const { chromium } = require('playwright')
const assert = require('node:assert/strict')
const { randomUUID } = require('node:crypto')

const web = process.env.WEB_URL || 'http://localhost:3000'
const api = process.env.API_URL || 'http://localhost:8000/api'
const username = 'viewer' + Date.now()
const password = randomUUID()
let token

async function create(path, fields) {
  const response = await fetch(api + '/' + path + '/', {
    method: 'POST',
    headers: {
      'Content-Type': 'application/json',
      ...(token && { Authorization: 'Bearer ' + token }),
    },
    body: JSON.stringify(fields),
  })
  assert.equal(response.status, 201, path + ' returned ' + response.status)
  return response.json()
}

async function seed() {
  const email = username + '@example.org'
  token = (
    await create('auth/register', { username, email, password, password2: password })
  ).access
  const description = 'Browser test'
  const study = await create('study', { name: username, public: false, description })
  const assay = await create('assay', {
    name: 'Plate A',
    study: study.id,
    machine: 'Reader',
    temperature: 30,
    description,
  })
  const strain = await create('strain', { name: 'S' + username, description })
  const dna = await create('dna', { name: 'Insert' })
  const vector = await create('vector', { name: 'Vector A', dnas: [dna.id] })
  const media = await create('media', { name: 'Medium A', description })
  const well = {
    assay: assay.id,
    media: media.id,
    vector: vector.id,
    strain: [strain.id],
    row: 1,
    col: 1,
  }
  const sample = await create('sample', well)
  let gfp
  for (const name of ['GFP', 'RFP']) {
    const signal = await create('signal', {
      name,
      description,
      color: name === 'GFP' ? 'green' : 'red',
    })
    if (name === 'GFP') gfp = signal.id
    for (let time = 0; time < 6; time++) {
      await create('measurement', {
        sample: sample.id,
        signal: signal.id,
        time,
        value: time + (name === 'GFP' ? 1 : 10),
      })
    }
  }
  await create('chemical', { name: 'Chemical A', description })
  const addReplicate = async () => {
    const replicate = await create('sample', { ...well, col: 2 })
    for (let time = 0; time < 6; time++) {
      await create('measurement', {
        sample: replicate.id,
        signal: gfp,
        time,
        value: time + 11,
      })
    }
  }
  return { study, addReplicate }
}

async function run(page) {
  const { study, addReplicate } = await seed()
  const requests = []
  page.on('websocket', (socket) => {
    if (socket.url().includes('/plot/plot')) {
      socket.on('framesent', ({ payload }) =>
        requests.push(JSON.parse(payload).parameters),
      )
    }
  })
  const errors = []
  page.on('pageerror', (error) => {
    errors.push(error.message)
    console.error(error.message.slice(0, 200))
  })
  page.on('response', (response) => {
    if (response.status() >= 400 && response.url().startsWith(api))
      errors.push(response.status() + ' ' + response.url())
  })
  const text = (name) => page.getByText(name, { exact: true })
  const button = (name) => page.getByRole('button', { name, exact: true })
  await page.goto(web + '/view?study=' + study.id)
  await page.locator('#Login_username').fill(username)
  await page.locator('#Login_password').fill(password)
  await button('Sign in').click()
  await button('Plot').click()
  await page.locator('.js-plotly-plot').waitFor()
  console.log('PASS login, linked study and live plot')
  const panel = page.getByRole('tabpanel')
  const section = (name) => panel.getByText(name, { exact: true }).first()
  const plot = panel.locator('.js-plotly-plot')
  const choose = async (index, name, scope = panel) => {
    const select = scope.locator('.ant-select:visible').nth(index)
    await select.click()
    // A previous dropdown can still be animating while remote options load.
    const list = await select
      .locator('[role=combobox][aria-controls]')
      .getAttribute('aria-controls')
    const menu = page.locator('.ant-select-dropdown:visible').filter({
      has: page.locator(`[id="${list}"]`),
    })
    await menu.locator('.ant-select-item-option').first().waitFor()
    for (let step = 0; step < 20; step++) {
      if ((await menu.locator('.ant-select-item-option-active').textContent()) === name) {
        await page.keyboard.press('Enter')
        await menu.waitFor({ state: 'hidden' })
        return
      }
      await page.keyboard.press('ArrowDown')
    }
    assert.fail('Option missing: ' + name)
  }
  const download = async (format) => {
    await panel.getByRole('button', { name: /Download/ }).hover()
    const ready = page.waitForEvent('download')
    await text(format).click()
    if (format === 'PNG')
      await page.getByRole('dialog').getByRole('button', { name: 'Download' }).click()
    return require('node:fs').readFileSync(await (await ready).path())
  }
  const figure = JSON.parse(await download('Screen format'))
  assert.equal(figure.data.length, 4)
  assert.equal(JSON.parse(await download('Paper format')).data.length, 4)
  assert.equal((await download('PNG')).toString('ascii', 1, 4), 'PNG')
  console.log('PASS screen and paper JSON and PNG downloads')
  await section('Plot options').click()
  await choose(1, 'Study')
  await button('Plot').click()
  await plot.getByText('Vector A / GFP', { exact: false }).first().waitFor()
  const lines = JSON.parse(await download('Screen format')).data.filter((t) => !t.fill)
  assert.deepEqual(
    lines.map((t) => t.y[0]),
    [1, 10],
  )
  console.log('PASS separate means for two signals in the same subplot')
  await section('Plot options').click()
  await section('Signals').click()
  await page.getByRole('checkbox', { name: 'GFP' }).check()
  await section('Studies').click()
  const box = page.getByRole('checkbox', { name: username })
  await box.uncheck()
  await button('Plot').click()
  await page.getByText(/Select a study, assay/).waitFor()
  await box.check()
  assert.equal(await page.getByRole('checkbox', { name: 'GFP' }).isChecked(), true)
  assert.equal(await page.getByRole('checkbox', { name: 'RFP' }).isChecked(), false)
  await button('Plot').click()
  await plot.getByText('Vector A', { exact: true }).first().waitFor()
  console.log('PASS deselection, signal-only validation and manual filter retention')
  await page.goto(web + '/browse')
  for (const [tab, name] of [
    ['Studies', username],
    ['Assays', 'Plate A'],
    ['Plasmids', 'Vector A'],
    ['Media', 'Medium A'],
    ['Chassis', 'S' + username],
    ['Signals', 'GFP'],
  ]) {
    await text(tab).click()
    await page.locator('tbody').getByText(name, { exact: true }).first().waitFor()
  }
  const search = page.getByPlaceholder('Search')
  await search.fill('GFP')
  await search.press('Enter')
  await page.locator('tbody').getByText('RFP').waitFor({ state: 'hidden' })
  console.log('PASS six browse tables and search')
  await page.locator('tr').filter({ hasText: 'GFP' }).getByText('Data viewer').click()
  await panel.getByRole('button', { name: 'Plot', exact: true }).click()
  await page.getByText(/Select a study, assay/).waitFor()
  await section('Assays').click()
  await page.getByRole('checkbox', { name: 'Plate A' }).check()
  await panel.getByRole('button', { name: 'Plot', exact: true }).click()
  await plot.waitFor()
  console.log('PASS browse to viewer and assay selection')
  await section('Query').click()
  await section('Analysis').click()
  await section('Plot options').click()
  await choose(4, 'All data points')
  await choose(0, 'Mean Expression')
  await panel.getByText(/Bars show the group mean ± sample standard deviation/).waitFor()
  await section('Plot options').click()
  await panel.getByRole('button', { name: 'Plot', exact: true }).click()
  await page.getByText(/Please fill the fields/).waitFor()
  await choose(1, 'RFP')
  await panel.getByRole('button', { name: 'Plot', exact: true }).click()
  await plot.locator('.barlayer path').first().waitFor()
  const bars = JSON.parse(await download('Screen format')).data
  assert.equal(bars[0].y[0], 3.5)
  console.log('PASS required fields and live mean expression analysis')
  await addReplicate()
  const submit = () => panel.getByRole('button', { name: 'Plot', exact: true }).click()
  await submit()
  await plot.locator('.errorbar path.yerror').first().waitFor()
  // The two sample means are 3.5 and 13.5. Check the displayed Plotly trace
  // and both exported representations, including the sample deviation.
  const rendered = await plot.evaluate((node) => node.data[0])
  for (const bar of [
    rendered,
    JSON.parse(await download('Screen format')).data[0],
    JSON.parse(await download('Paper format')).data[0],
  ]) {
    assert.deepEqual(bar.y, [8.5])
    assert.equal(bar.error_y.visible, true)
    assert(Math.abs(bar.error_y.array[0] - Math.sqrt(50)) < 1e-10)
  }
  assert.equal(requests.at(-1).plotOptions.plot, 'Mean +/- std')
  console.log('PASS fixed bar mean and sample standard deviation in chart and exports')

  await choose(0, 'Velocity')
  await section('Plot options').click()
  await panel
    .locator('.ant-select')
    .getByText('All data points', { exact: true })
    .waitFor()
  await section('Plot options').click()
  const count = requests.length
  for (const width of ['0', '1', '2', '3.5']) {
    await panel.getByLabel('Initial smoothing').fill(width)
    await submit()
    await page
      .getByText(/Initial smoothing must be an integer/)
      .first()
      .waitFor()
  }
  assert.equal(requests.length, count)
  await panel.getByLabel('Initial smoothing').fill('4')
  await panel.getByLabel('Final smoothing').fill('0')
  await submit()
  await plot.locator('.gl-container canvas').first().waitFor()
  assert.equal(requests.length, count + 1)
  assert.equal(requests.at(-1).analysis.pre_smoothing, 4)
  assert.equal(requests.at(-1).analysis.post_smoothing, 0)
  assert.equal(requests.at(-1).plotOptions.plot, 'All data points')
  console.log('PASS invalid windows blocked, even width and restored point mode')

  await choose(0, 'Heatmap')
  await choose(1, 'Chemical A')
  await choose(2, 'Chemical A')
  await choose(3, 'Mean Expression')
  await choose(4, 'RFP')
  await panel.getByRole('button', { name: 'Plot', exact: true }).click()
  await page.getByText(/two different chemicals/).waitFor()
  console.log('PASS heatmap validation')
  await choose(0, 'Kymograph')
  await choose(1, 'Chemical A')
  await choose(2, 'Expression Rate (indirect)')
  const smoothing = panel.getByLabel('Initial smoothing')
  assert.equal(
    await smoothing.inputValue(),
    '21',
    'nested analysis should initialize smoothing',
  )
  await choose(3, 'RFP')
  const beforeNested = requests.length
  await panel.getByLabel('Final smoothing').fill('4.5')
  await submit()
  await page.getByText(/Final smoothing must be an integer/).waitFor()
  assert.equal(requests.length, beforeNested)
  await choose(0, 'Induction Curve')
  assert.equal(
    await panel.getByLabel('Initial smoothing').count(),
    0,
    'previous function still mounted',
  )
  await panel.getByText('Select Function...', { exact: true }).waitFor()
  console.log('PASS nested defaults and switching analysis types')
  await page.goto(web + '/upload')
  await button('Next').click()
  await text('No files selected.').waitFor()
  console.log('PASS upload validation')
  await choose(0, username, page)
  await text('FluoPi').click()
  const file = {
    Times: [0, 1, 2, 3],
    dnas: { 1: ['Insert'] },
    'Selected colonies': [1],
    Radius: { 1: [1, 2, 3, 4] },
    pos: { 1: [1, 1] },
    'Fluorescence Intensity': { GFP: { 1: [9, 8, 7, 6] } },
    media: ['Medium ' + username],
    strain: ['S' + username],
  }
  await page.locator('input[type=file]').setInputFiles({
    name: 'test.json',
    mimeType: 'application/json',
    buffer: Buffer.from(JSON.stringify(file)),
  })
  await button('Next').click()
  await page.getByPlaceholder('Name', { exact: true }).fill('Plate B')
  await page.getByPlaceholder('Description').fill('Uploaded')
  await page.getByPlaceholder('Temperature').fill('30')
  const connection = page.waitForEvent('websocket', (ws) =>
    ws.url().includes('/registry/upload'),
  )
  await button('Submit').click()
  const upload = await connection
  const dialog = page.getByRole('dialog')
  await choose(0, 'Insert', dialog)
  await dialog.getByText('Next').click()
  await choose(0, 'GFP', dialog)
  await button('Submit Metadata').click()
  await page.waitForURL(web + '/browse')
  await text('Assays').click()
  await page.locator('tr').filter({ hasText: 'Plate B' }).getByText('Data viewer').click()
  await panel.getByRole('button', { name: 'Plot', exact: true }).click()
  await plot.waitFor()
  const uploaded = JSON.parse(await download('Screen format'))
  assert(uploaded.data.some((trace) => trace.y[0] === 9))
  assert(upload.isClosed(), 'completed upload should close its socket')
  console.log('PASS FluoPi upload, metadata and replot')
  await page.goto(web + '/account')
  await page.getByText('Signed in as ' + username + '.').waitFor()
  await page.locator('header').getByText(username, { exact: true }).click()
  await text('Sign out').click()
  await page.locator('header').getByText('Sign in', { exact: true }).waitFor()
  await page.goto(web + '/view')
  await page.locator('#Login_username').waitFor()
  console.log('PASS account, sign-out and protected-route redirect')
  assert.deepEqual(errors, [])
}

async function main() {
  for (const url of [web, api]) {
    assert(['localhost', '127.0.0.1'].includes(new URL(url).hostname))
  }
  const browser = await chromium.launch({ channel: 'chrome' })
  const page = await browser.newPage({ viewport: { width: 1440, height: 950 } })
  page.setDefaultTimeout(10000)
  try {
    await run(page)
  } catch (error) {
    console.error((await page.locator('body').innerText()).slice(-700))
    throw error
  } finally {
    await browser.close()
  }
}
main().catch((error) => {
  console.error(error.message.slice(0, 500))
  process.exitCode = 1
})

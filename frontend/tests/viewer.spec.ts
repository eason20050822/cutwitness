import {readFile} from 'node:fs/promises'
import path from 'node:path'
import {pathToFileURL} from 'node:url'
import {expect, test, type Page} from '@playwright/test'

const portable = pathToFileURL(path.resolve(process.env.CW_HTML || '../standalone/CutWitness.html')).href
const visit = (page: Page, route: string) => page.locator('nav a[href="#/' + route + '"]').click()
const clipboard = (page: Page) => page.evaluate(() => navigator.clipboard.readText())

for (const mode of ['site', 'offline']) {
  test.describe(mode, () => {
    const errors: string[] = []
    test.beforeEach(async ({context, page, baseURL}) => {
      errors.length = 0
      page.on('pageerror', e => errors.push(e.message))
      const offline = mode === 'offline'
      if (offline) await context.setOffline(true)
      page.on('request', r => {
        if (/^https?:/.test(r.url()) && (offline || !r.url().startsWith(baseURL!))) errors.push(r.url())
      })
      await page.goto(offline ? portable : baseURL!)
      await expect(page.locator('.scope h1')).toHaveText('反例显微镜')
      await page.evaluate(() => document.fonts.ready)
    })
    test.afterEach(() => expect(errors).toEqual([]))

    test('original lines, filter switches and synchronized reduction', async ({page}) => {
      await expect(page.locator('.verdict.strict')).toContainText('50%')
      await expect(page.locator('.input .changed mark')).toHaveText(['1001', '1002'])
      await expect(page.locator('.output .changed')).toHaveCount(0)
      await expect(page.locator('.output .side-A')).toContainText('[×40]')
      await page.getByText('仅差异', {exact:true}).click()
      await expect(page.locator('.input .log-line')).toHaveCount(2)
      await page.getByText('展开全部').click()
      await expect(page.locator('.input .log-line')).toHaveCount(82)
      for (const filter of ['identity','head_tail','error_grep','context_mode_ref','field_aware_v1','rtk_log_ref']) {
        await page.locator('[data-filter="' + filter + '"]').click()
        await expect(page.locator('.filters [aria-pressed=true]')).toHaveAttribute('data-filter', filter)
        if (filter === 'identity') await expect(page.locator('.verdict.clear')).toBeVisible()
      }
      const range = page.getByLabel('缩减步骤', {exact:true})
      await range.fill('2')
      await expect(page.locator('.timeline')).toContainText('41 → 11 行')
      await page.getByLabel('重置缩减').click()
      await page.getByLabel('播放 ddmin 缩减步骤').click()
      await expect(range).toHaveValue('4', {timeout:9000})
      await expect(page.locator('.timeline')).toContainText('41 → 3 行')
      await expect(page.locator('.input .log-line')).toHaveCount(6)
      await expect(page.locator('.verdict.strict')).toBeVisible()
      await page.getByLabel('选择样本').selectOption('b01-i0')
      await expect(page.locator('.actions .primary')).toBeDisabled()
    })

    test('pytest clipboard and downloaded evidence agree', async ({page}) => {
      await page.getByText('复制 pytest 用例').click()
      await expect(page.getByText('已复制用例')).toBeVisible()
      const source = await clipboard(page)
      expect(source).toContain('def test_distinguishable_outputs():')
      expect(source).toContain('assert left != right')
      const saved = page.waitForEvent('download')
      await page.getByText('下载 Witness JSON').click()
      const file = await saved
      const witness = JSON.parse(await readFile(await file.path(), 'utf8'))
      expect(witness.schema).toBe('cutwitness/v1')
      expect(witness.pair.a).toHaveLength(41)
      expect(witness.reduction.kept).toHaveLength(3)
      expect(witness.example.expected).toEqual({a:false, b:true})
      expect(witness.example.grade).toBe('strict')
      expect(source).toContain(witness.filter.name)
    })

    test('distinct population counts and deep link to a real witness', async ({page}) => {
      await visit(page,'matrix')
      await page.getByRole('button',{name:'压缩比',exact:true}).click()
      await expect(page.getByLabel('合成盲测 rtk_log_ref 查看样本')).toContainText('16.1%')
      const status = page.getByLabel('筛选判定')
      await status.selectOption('strict')
      await expect(page.getByText('共 70 对')).toBeVisible()
      await page.getByLabel('工具实采 head_tail 查看样本').click()
      await status.selectOption('strict')
      await expect(page.getByText('共 21 对')).toBeVisible()
      await page.getByLabel('搜索样本').fill('real-nginx-4')
      await page.locator('.mx-sample').click()
      await expect(page.getByLabel('选择样本')).toHaveValue('real-nginx-4')
      await expect(page.locator('.verdict.strict')).toBeVisible()
      await expect(page.locator('[data-filter=head_tail]')).toHaveAttribute('aria-pressed','true')
      await page.reload()
      await expect(page.getByLabel('选择样本')).toHaveValue('real-nginx-4')
    })

    test('measured confidence interval, zero reads and raw response ledger', async ({page}) => {
      await visit(page,'lab')
      await expect(page.locator('.lab-chart .lab-dot')).toHaveCount(10)
      await expect(page.locator('.recharts-errorBar')).toHaveCount(5)
      await expect(page.locator('.lab-recovery')).toContainText('[-12.5, +17.5]')
      await expect(page.locator('.lab-recovery')).toContainText('无法估计收益')
      await page.getByLabel('对比指标').selectOption('p95_ms')
      await expect(page.locator('.lab-charts')).toContainText('306.8')
      await page.locator('[data-arm=head_tail]').click()
      await page.getByLabel('下一页').click()
      await page.getByLabel('检索题目').fill('b15-i0')
      await expect(page.locator('.lab-entry')).toHaveCount(2)
      const item = page.locator('.lab-entry').first()
      await item.locator('> summary').click()
      await item.getByText('输入消息与原始响应 JSON').click()
      const turn = JSON.parse(await item.locator('pre').last().innerText())
      expect(turn.response.choices[0].message.content).toMatch(/yes|no/i)
      expect(turn.response.usage.total_tokens).toBeGreaterThan(0)
      await page.getByLabel('筛选记录').selectOption('read')
      await expect(page.locator('.lab-entry')).toHaveCount(0)
    })

    test('CLI generator and external language examples', async ({page}) => {
      await visit(page,'cli')
      await page.locator('.cg-fields select').nth(1).selectOption('real')
      await page.getByLabel('同步缩减').uncheck()
      await expect(page.getByLabel('导出回归用例')).not.toBeChecked()
      await page.getByLabel('复制 audit',{exact:true}).click()
      await expect.poll(() => clipboard(page)).toBe('cutwitness audit --filter rtk_log_ref --suite real --report-html report.html')
      await page.getByLabel('JUnit XML').check()
      await page.getByLabel('GitHub 注释').check()
      await page.getByLabel('复制 audit',{exact:true}).click()
      await expect.poll(() => clipboard(page)).toContain('--junit-xml artifacts/audit.xml --github-annotations')
      await page.getByLabel('复制 check-pair',{exact:true}).click()
      await expect.poll(() => clipboard(page)).toContain('check-pair --a examples/worker-a.log --b examples/worker-b.log')
      for (const [language,file] of [['Python','filter.py'],['Rust','filter.rs'],['TypeScript','filter.ts']]) {
        await page.getByRole('button',{name:language,exact:true}).click()
        await expect(page.getByLabel('复制 '+file)).toBeVisible()
        await expect(page.locator('.cg-snippet pre').filter({hasText:'--cmd'}).first()).toContainText(file)
      }
    })

    test('Study 2A opens a verbatim but incorrect citation and switches back to v1', async ({page}) => {
      await visit(page,'lab')
      await page.getByText('v2A · 工具实采').click()
      await expect(page.locator('a.s-capture')).toHaveCount(5)
      await expect(page.locator('a.s-capture[aria-current]')).toContainText('12/24')
      await page.getByLabel('检索样本对').fill('real-nginx-4')
      await page.locator('[data-pair=real-nginx-4]').click()
      await expect(page.locator('.s-side').first().locator('pre').first()).toContainText('/bundles/7412.js')
      await expect(page.locator('.s-side').first().locator('.s-fail')).toHaveText('YES')
      await page.locator('.s-raw summary').first().click()
      await expect(page.locator('.s-raw pre').first()).toContainText('ANSWER:')
      await page.locator('a.s-capture[href$=context_mode_ref]').click()
      await expect(page.locator('a.s-capture[aria-current]')).toContainText('13/24')
      await page.getByText('v1 · 合成盲测').click()
      await expect(page.locator('.lab-recovery')).toContainText('无法估计收益')
    })

    test('Study 2B compares host gains, losses, strict subset and pair permalink', async ({page}) => {
      await visit(page,'lab')
      await page.getByText('v2B · 宿主补读').click()
      await expect(page.locator('.s-total')).toContainText('21/60')
      await expect(page.locator('.s-total')).toContainText('30/60')
      await expect(page.locator('.s-combined')).toContainText('63,741')
      await page.getByLabel('筛选结果').selectOption('loss')
      await expect(page.locator('[data-pair]')).toHaveCount(1)
      await page.locator('[data-pair=b11-f2]').click()
      await expect(page.locator('.s-pair .s-fail').first()).toHaveText('损失')
      await page.getByText('仅严格碰撞').click()
      await expect(page.locator('.s-total')).toContainText('7/15')
      await expect(page.locator('.s-combined')).toContainText('1,131.4')
      await page.getByLabel('筛选结果').selectOption('gain')
      await expect(page.locator('[data-pair]')).toHaveCount(5)
      await page.locator('[data-pair=b01-f5]').click()
      await page.getByText('单对链接').click()
      await page.reload()
      await expect(page.locator('[data-pair=b01-f5]')).toHaveAttribute('aria-expanded','true')
      await expect(page.locator('.s-side').first().locator('.s-evidence')).toContainText('shard[6840] lease expired')
      await expect(page.locator('.s-side').first().locator('.s-pass')).toHaveText('YES')
      await page.getByText('打开反例显微镜').click()
      await expect(page.getByLabel('选择样本')).toHaveValue('b01-f5')
      await expect(page.locator('.verdict.strict')).toBeVisible()
    })

    test('CEGIS minima, frontier choices, patch download and held-out failures', async ({page})=>{
      await visit(page,'synthesis')
      await expect(page.locator('.v3-rounds button')).toHaveCount(8)
      await expect(page.locator('.v3-diff mark')).toHaveText(['down','live'])
      await page.getByRole('button',{name:'第 5 轮 request_id'}).click()
      await expect(page.locator('.v3-change')).toContainText('request_id')
      const budget=page.getByLabel('前沿预算点')
      await expect(budget).toHaveAttribute('max','26')
      for(const idx of [0,26]){
        await budget.fill(String(idx))
        await expect(page.locator('.v3-picked')).toContainText(idx?'0/60':'49/60')
        const saved=page.waitForEvent('download')
        await page.getByText('下载配置').click()
        const patch=JSON.parse(await readFile(await (await saved).path(),'utf8'))
        expect(patch.rules).toHaveLength(idx?6:0)
        expect(patch.base).toBe('rtk_log_ref')
        expect(patch.limit).toBe(64)
        if(idx) expect(patch).toEqual(JSON.parse(await readFile('../cutwitness/synthesis/cegis_auto_v1.json','utf8')))
      }
      await page.getByText('CPU 泛化',{exact:true}).click()
      await expect(page.locator('[data-cpu=cegis_auto_v1]')).toContainText('54/120')
      await page.locator('a[href="#/synthesis/cpu/real"]').click()
      await expect(page.locator('[data-cpu=cegis_auto_v1]')).toContainText('23/24')
      await page.getByLabel('筛选补丁效果').selectOption('fixed')
      await expect(page.getByLabel('查看复验样本')).toHaveValue('real-git-1')
      await page.getByLabel('筛选补丁效果').selectOption('failed')
      await expect(page.getByLabel('查看复验样本').locator('option')).toHaveCount(23)
      await page.getByText('回看原始 RTK 输出和缩减过程',{exact:false}).click()
      await expect(page.locator('.verdict.strict')).toBeVisible()
    })

    test('v3 cost waterfall, negative net, raw turns and shared pair link',async ({page})=>{
      await visit(page,'lab')
      await page.getByText('v3 · 选择性补读').click()
      await expect(page.locator('.v3-falls')).toContainText('29,949')
      await expect(page.locator('.v3-balance').last()).toContainText('9,983')
      await page.getByLabel('瀑布图指标').selectOption('output')
      await expect(page.locator('.v3-falls')).toContainText('128')
      await page.getByLabel('补读基座').selectOption('head_tail')
      await expect(page.locator('.v3-balance').last()).toContainText('单价无定义')
      await page.getByLabel('门控结果').selectOption('loss')
      await expect(page.getByLabel('7B 配对样本').locator('option')).toHaveCount(4)
      await page.getByLabel('补读基座').selectOption('rtk_log_ref')
      await page.getByLabel('7B 配对样本').selectOption('b01-f5~rtk_log_ref')
      await page.getByText('此组链接').click()
      await page.reload()
      await expect(page.getByLabel('补读基座')).toHaveValue('rtk_log_ref')
      await expect(page.getByLabel('7B 配对样本')).toHaveValue('b01-f5~rtk_log_ref')
      await expect(page.locator('.v3-side').first()).toContainText('lease expired')
      const raw=page.locator('.v3-side').first().locator('details').last()
      await raw.locator('summary').click()
      const records=JSON.parse(await raw.locator('pre').innerText())
      expect(records.map((r:{policy:string})=>r.policy)).toEqual(['host','gate','auto'])
      expect(records[1].read_tokens).toBeLessThanOrEqual(96)
      await page.locator('a[href="#/synthesis/recovery/real"]').click()
      await expect(page.locator('.v3-deck')).toContainText('132 → 55')
      await expect(page.locator('.v3-balance').first()).toContainText('44/72')
      await expect(page.locator('.v3-balance').last()).toContainText('20/72')
    })

    test('375px layout fits every route including raw JSON', async ({page}) => {
      await page.setViewportSize({width:375,height:812})
      for (const slug of ['matrix','lab','cli','synthesis','scope']) {
        await visit(page,slug)
        await expect(page.locator('nav [aria-current=page]')).toHaveAttribute('href','#/'+slug)
        if(slug==='synthesis'){
          for(const tab of ['cpu','recovery']){
            await page.locator('.v3-head a[href="#/synthesis/'+tab+'"]').click()
            if(tab==='recovery') await page.locator('.v3-side details summary').last().click()
            expect(await page.evaluate(()=>document.documentElement.scrollWidth)).toBe(375)
          }
        }
        if (slug === 'lab') {
          await page.locator('.lab-entry > summary').first().click()
          await page.locator('.lab-entry details summary').first().click()
          expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBe(375)
          for (const id of ['real','recovery']) {
            await page.locator('.study-tabs a[href="#/lab/'+id+'"]').click()
            await page.locator('[data-pair]').first().click()
            await page.locator('.s-raw summary').first().click()
            expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBe(375)
          }
        }
        expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBe(375)
      }
    })
  })
}

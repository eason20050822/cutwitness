import {chromium} from '@playwright/test'
import {mkdir} from 'node:fs/promises'
import {resolve} from 'node:path'
import {pathToFileURL} from 'node:url'

const browser = await chromium.launch()
try {
  const page = await browser.newPage({
    viewport: {width:1440, height:960}, deviceScaleFactor:2, offline:true, reducedMotion:'reduce',
  })
  await page.goto(pathToFileURL(resolve('../standalone/CutWitness.html')).href)
  await page.locator('.verdict.strict').waitFor()
  await page.evaluate(() => document.fonts.ready)
  await mkdir('../docs/assets',{recursive:true})
  await page.screenshot({path:'../docs/assets/microscope.png', animations:'disabled', fullPage:true})
} finally {
  await browser.close()
}

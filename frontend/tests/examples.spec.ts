import {execFileSync} from 'node:child_process'
import {writeFile} from 'node:fs/promises'
import {test, expect} from '@playwright/test'

if (process.env.CW_COMPILE_EXAMPLES && !process.env.CW_SITE) {
  test('compiled CLI examples count both sides of d01-f0', async ({page}, info) => {
    await page.goto('/#/scope')
    await page.getByText('展开全部').click()
    const inputs: string[] = []
    for (const side of ['A','B']) {
      const lines = await page.locator('.input .side-' + side + ' code').allTextContents()
      expect(lines).toHaveLength(41)
      inputs.push(lines.join('\n')+'\n')
    }
    await page.locator('nav a[href="#/cli"]').click()
    for (const [key, file, command] of [
      ['Python','filter.py',[process.platform==='win32'?'python':'python3','filter.py']],
      ['TypeScript','filter.ts',['node','--experimental-strip-types','filter.ts']],
      ['Rust','filter.rs',[info.outputPath(process.platform==='win32'?'filter.exe':'filter')]],
    ] as const) {
      await page.getByRole('button',{name:key,exact:true}).click()
      const code = page.locator('.cg-snippet').filter({has: page.getByText(file,{exact:true})})
      await writeFile(info.outputPath(file), await code.locator('code').innerText())
      if (key === 'Rust') {
        const native = process.env.CW_RUST_NATIVE
        const flags = native ? ['-L','native='+native] : []
        execFileSync('rustc',['--edition=2021',...flags,file],{cwd:info.outputDir})
      }
      for (const input of inputs) {
        const text = execFileSync(command[0], command.slice(1), {cwd:info.outputDir,input,encoding:'utf8'})
        expect(text, key + ' stdout must contain the count and one LF').toBe('40\n')
      }
    }
  })
}

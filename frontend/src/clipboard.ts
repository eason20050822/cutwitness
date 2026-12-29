export async function copyText(content: string):Promise<void> {
  if (navigator.clipboard?.writeText) {
    try {await navigator.clipboard.writeText(content);return} catch { /* file:// fallback */ }
  }
  const box = document.createElement('textarea')
  const before = document.activeElement
  box.value = content
  box.style.cssText = 'position:fixed;inset:0;opacity:0;pointer-events:none'
  document.body.append(box)
  try {
    box.select()
    if (!document.execCommand('copy')) throw new Error('Clipboard not available')
  } finally {
    box.remove()
    if(before instanceof HTMLElement) before.focus({preventScroll:true})
  }
}

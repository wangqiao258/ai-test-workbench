import * as prettier from 'prettier'

// 行宽上限由调用方（size_rules.py）传入，避免两侧常量各自漂移。
const MAX_LINE_LENGTH = Number(process.argv[2] ?? 160)
if (!Number.isInteger(MAX_LINE_LENGTH) || MAX_LINE_LENGTH <= 0) {
  throw new Error(`非法的行宽上限：${process.argv[2]}`)
}

/**
 * 必须异步读 stdin。
 * CI（Linux）里 stdin 是父进程的管道且处于非阻塞模式，readFileSync(0) 会抛
 * EAGAIN: resource temporarily unavailable —— 门禁在 GitHub 上直接红。
 * Windows 的管道是阻塞的，本地复现不出来。
 */
async function readStdin() {
  const chunks = []
  for await (const chunk of process.stdin) chunks.push(chunk)
  return Buffer.concat(chunks).toString('utf8')
}

const files = JSON.parse(await readStdin())
const results = []

for (const file of files) {
  const config = (await prettier.resolveConfig(file.path)) ?? {}
  const formatted = await prettier.format(file.content, {
    ...config,
    filepath: file.path,
  })
  const lines = formatted.split(/\r?\n/)
  if (lines.at(-1) === '') lines.pop()

  const longLines = []
  lines.forEach((line, index) => {
    const length = line.length
    if (length <= MAX_LINE_LENGTH || isIgnoredLongLine(line)) return
    longLines.push({
      line: index + 1,
      length,
      text: line.trim().slice(0, 160),
    })
  })

  results.push({
    path: file.path,
    loc: lines.length,
    longLines,
  })
}

process.stdout.write(JSON.stringify(results))

function isIgnoredLongLine(line) {
  const trimmed = line.trim()
  if (/^<path d="[^"]+"\s*\/>$/.test(trimmed)) return true
  return trimmed.includes('data:image/svg+xml')
}

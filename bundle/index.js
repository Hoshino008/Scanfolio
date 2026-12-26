// Native DSH bundle. The worker lives outside node_modules and survives profile updates.
import { spawn } from 'node:child_process'
import { homedir } from 'node:os'
import { join } from 'node:path'
export const name = 'scanfolio'
export const inject = ['tools']

const home = process.env.SCANFOLIO_HOME || join(homedir(), '.scanfolio')
const python = join(home, 'venv', process.platform === 'win32' ? 'Scripts/python.exe' : 'bin/python')
function invoke(tool, args, signal) {
  return new Promise((resolve, reject) => {
    if (signal?.aborted) return reject(new Error('调用已取消'))
    const proc = spawn(python, ['-I','-X','utf8',join(home,'engine','api.py'),tool],{
      shell:false, windowsHide:true, cwd:home, stdio:['pipe','pipe','pipe']
    })
    let out='', err='', problem
    const abort=()=>{problem=new Error('调用已取消，请用 scan_status 核对已提交的后台任务');proc.kill()}
    signal?.addEventListener('abort',abort,{once:true})
    proc.stdout.setEncoding('utf8').on('data', chunk=>{
      out+=chunk
      if(out.length>2000000){problem=new Error('返回值超限');proc.kill()}
    })
    proc.stderr.setEncoding('utf8').on('data', chunk=>{err=(err+chunk).slice(-1500)})
    proc.on('error',e=>{problem=new Error('请先运行 setup.py。'+e.message)})
    proc.stdin.on('error',()=>{})
    proc.on('close',code=>{
      signal?.removeEventListener('abort',abort)
      if(problem) return reject(problem)
      try{
        const reply=JSON.parse(out)
        if(code!==0 || reply.error) return reject(new Error(reply.error||err||'worker failed'))
        resolve(reply)
      }catch{reject(new Error(err || '无法读取 Scanfolio 返回值，请检查本地安装'))}
    })
    proc.stdin.end(JSON.stringify(args))
  })
}
const id={type:'string',description:'scan_prepare 返回的任务编号'}
const page={type:'integer',description:'从 1 开始的编排后页码'}
const skip={type:'integer',description:'跳过多少项，默认 0'}
const strings={type:'array',items:{type:'string'}}
const integers={type:'array',items:{type:'integer'}}
const fresh={type:'boolean',description:'默认复用相同输入、语言、文字模式及分辨率的书。用户要求重新处理时才设为 true'}
const ocr_lang={type:'string',description:'auto 沿用本机设置，zh_en 指定中英文 RapidOCR，rus+eng 等组合使用已安装的 Tesseract 语言包'}
const text_mode={type:'string',enum:['auto','native','ocr'],description:'native 信任原生文字层（极速无遮罩，仅无文字页回退 OCR）；auto 走版面检测+文字层（保留代码/表格）；ocr 强制遮罩识字'}
const review_mode={type:'string',enum:['auto','review','skip'],description:'auto 对纯文本文档和 native 自动建库，扫描件/图片按本机设置；skip 仅按用户明确要求单任务跳过人工校对；review 强制进入人工校对'}
const sync={type:'boolean',description:'true 时同步执行直到当前阶段完成，避免受管宿主环境回收脱离进程'}
const lightweight={type:'boolean',description:'true 时不生成 ordered.pdf，仅保留精简预览与向量索引'}
const tags={...strings,description:'可选书目角色标签，如 ["questions"] 或 ["solutions"]'}
const default_searchable={type:'boolean',description:'false 时未指定 jobs/tags 的默认全局检索将自动跳过本书（适合题解分离）'}
const linked_jobs={...strings,description:'可选关联任务编号列表（如原题库与解答库互相关联）'}
const state={type:'string',enum:['queued','starting','layout','review','ocr','embedding','publishing','ready','ready_with_gaps','paused','error']}
const dpi={type:'integer',minimum:120,maximum:300,description:'渲染分辨率，默认 200'}
const tools=[
 ['scan_doctor','检查本地引擎、支持的多模态格式、模型文件、全文索引、磁盘空间和配置。',{}],
 ['scan_batch','一次提交 1 到 20 份指定文档（支持 PDF、图片 PNG/JPG/WEBP/BMP/TIFF 及 MD/TXT/HTML/JSONL），每本独立排队。',{files:strings,dpi,fresh,text_mode,review_mode,sync,lightweight,tags,default_searchable,linked_jobs,ocr_lang:{anyOf:[ocr_lang,strings],description:'统一语言或与 files 一一对应的语言数组'}},['files']],
 ['scan_pause','在安全的页或批次边界暂挂建库，等 scan_status 变为 paused。',{job:id},['job']],
 ['scan_resume','继续 paused、error 或意外退出的任务。可传 sync=true 同步完成。',{job:id,sync},['job']],
 ['scan_reader','生成离线阅读器，返回原页图文对照路径及跳页链接。',{job:id,page},['job']],
 ['scan_backup','仅在用户明确要求备份时调用。job 和 jobs 二选一，每次最多 50 本，仅导出到用户预设目录，逐本校验，不覆盖。',{job:id,jobs:{...strings,minItems:1,maxItems:50}}],
 ['scan_export','导出自包含便携向量档案 ZIP（含单书独立 SQLite 索引、覆盖校验报告与 SHA256 清单）。',{job:id,include_pdf:{type:'boolean',description:'是否包含 ordered.pdf，默认 true'}},['job']],
 ['scan_list','列出收件箱和只读白名单中支持的文件（PDF/图片/MD/TXT/HTML/JSONL）、任务和全局状态计数。',{skip,state}],
 ['scan_queue_status','一次查看全库状态计数、队列顺位、覆盖率摘要和当前阶段进度。',{skip,state}],
 ['scan_prepare','按顺序合并指定文件（支持 PDF、多张图片、Markdown/TXT/HTML/JSONL 或混合合册）为一本书，支持 native 极速模式、图片原图+OCR 保留及单任务 review_mode/sync。',
 {fresh,files:{...strings,description:'scan_list 列出的相对文件名数组，保留 @rootN/ 前缀。'},dpi,ocr_lang,text_mode,review_mode,sync,lightweight,tags,default_searchable,linked_jobs},['files']],
 ['scan_status','查询后台进度、覆盖率、分组告警摘要、重复页与下一步。',{job:id},['job']],
 ['scan_index','为 review 状态任务提交建库。默认读取用户导出的校对 JSON，用户明确要求跳过时可传 review_mode="skip" 与 sync=true 立即建库。',{job:id,sync,review_mode:{type:'string',enum:['skip']}},['job']],
 ['scan_coverage','查看全书文字覆盖率、未索引风险页与分组告警；传入 page 时解释该页每个区域被提取或排除的详细原因。',{job:id,page},['job']],
 ['scan_reindex','对已就绪书籍的指定 1 至 50 页局部重跑提取与向量化（如切换为 text_mode="native" 修复漏字页），自动复用其他页向量。保留人工校对，源文件改变时需要 fresh=true 新建。',{job:id,pages:integers,text_mode},['job','pages']],
 ['scan_tag','为任务设置或更新角色标签（tags）、默认检索隔离开关（default_searchable）与跨书关联（linked_jobs）。',{job:id,tags,default_searchable,linked_jobs},['job']],
 ['scan_search','检索正文（融合中文 BM25、代码标识符与 E5 语义）。支持按 jobs/tags/exclude_tags 隔离检索、按 page 或 chunk 去重。',{query:{type:'string'},mode:{type:'string',enum:['hybrid','semantic','keyword']},exact:{type:'boolean',description:'true 对语义检索做全量精确打分'},dedupe:{type:'string',enum:['page','chunk'],description:'page 每页最多返回一条（默认）；chunk 允许同页多段命中'},jobs:{...strings,description:'可选任务编号列表；省略时且未传 tags 时仅查 default_searchable=true 的已就绪书'},tags:{...strings,description:'仅检索包含任一指定标签的书'},exclude_tags:{...strings,description:'排除包含任一指定标签的书，即使显式指定 jobs 也生效'},k:{type:'integer',description:'1 到 20，默认 5'}},['query']],
 ['scan_page','按编排后页码查看出处、正文块、覆盖率与图片位置。',{job:id,page,skip},['job','page']],
 ['scan_assets','按类型或页列出原图/公式裁片路径、位置和原页码。',{job:id,page,kind:{type:'string',enum:['formula','image']},skip},['job']]
]
export function apply(ctx) {
  for (const [name,description,properties,required=[]] of tools) {
    ctx.tools.register({
      name, description, parameters:{type:'object',properties,required,additionalProperties:false},
      output:{schema:{type:'object',additionalProperties:true},
        render:(_args,value)=>[{type:'text',text:JSON.stringify(value)}]},
      timeoutMs:name==="scan_backup"||name==="scan_export"?3600000:600000,
      execute: (args,exec)=>invoke(name,args,exec.signal)
    })
  }
}

/** Только PDF презентации (два слайда), без кадров видео. Значка слева от названия хакатона нет. */
import {createRequire} from "node:module";
import {readFile,mkdir,writeFile} from "node:fs/promises";
import {resolve,dirname} from "node:path";
import {fileURLToPath} from "node:url";
import {execFileSync} from "node:child_process";
const {chromium}=createRequire(new URL("../../apps/web/package.json",import.meta.url))("@playwright/test");
const src=dirname(fileURLToPath(import.meta.url)), root=resolve(src,"../..");
await mkdir(resolve(src,"../pitch"),{recursive:true});
const url="https://pomoshnik-production.up.railway.app/tz";
const qr=execFileSync(resolve(root,".venv/bin/python"),["-c",
 "import io,segno,sys; b=io.BytesIO(); segno.make(sys.argv[1],error='m',micro=False).save(b,kind='svg',scale=8,border=4,dark='#092f30',light='#ffffff');sys.stdout.buffer.write(b.getvalue())",url]).toString("base64");
const uri=async path=>"data:image/png;base64,"+(await readFile(path)).toString("base64");
const font=async lang=>(await readFile(resolve(root,"apps/web/node_modules/@fontsource-variable/inter/files/inter-"+lang+"-wght-normal.woff2"))).toString("base64");
const css='@font-face{font-family:Inter;src:url(data:font/woff2;base64,'+await font("cyrillic")+') format("woff2");font-weight:100 900;unicode-range:U+0400-052F,U+2116}@font-face{font-family:Inter;src:url(data:font/woff2;base64,'+await font("latin")+') format("woff2");font-weight:100 900;unicode-range:U+0000-024F,U+2000-206F,U+2190-21FF}'+await readFile(resolve(src,"stage.css"),"utf8")+'.thanks .posterwords{top:236px}.team{margin-top:10px;border-top:2px solid #9cc9b2;padding-top:28px;width:700px}.team-label{font-size:23px;font-weight:650;letter-spacing:2px;text-transform:uppercase;color:#2e7061;margin-bottom:16px}.team-lead{font-size:50px;font-weight:650;letter-spacing:-1.5px;color:#123e39;margin-bottom:12px;display:flex;align-items:center;gap:18px}.team-lead span{font-size:22px;font-weight:600;letter-spacing:0;background:#123e39;color:#e3f7de;padding:8px 16px;border-radius:999px}.team-member{font-size:36px;font-weight:500;letter-spacing:-.5px;color:#365d52;line-height:1.38}';
const doc=body=>'<!doctype html><html lang="ru"><meta charset="utf-8"><style>'+css+'</style><body>'+body+'</body></html>';
const event='<div class="event">Space Hackathon <span>with VADAROD</span></div>';
const mark='<div class="mark" aria-hidden="true">✦</div>';
const qrCard='<div class="ticket"><div class="t-head">Попробуйте на телефоне</div><img class="qr" src="data:image/svg+xml;base64,'+qr+'"><div class="ticketFoot"><span>/tz</span><span>↗</span></div></div>';
const endline='<div class="url">pomoshnik-production.up.railway.app/tz</div>';
const slide=(end)=>'<article class="stage poster '+(end?"thanks":"")+'"><div class="orbit o1"></div><div class="orbit o2"></div><div class="posterhead">'+event+'</div><div class="posterwords">'+(end?'<h1>Спасибо<span>.</span></h1><p>Помощник готовит —<br>человек подписывает.</p><div class="team"><div class="team-label">Команда</div><div class="team-lead">Тихонов Антон <span>капитан команды</span></div><div class="team-member">Белявский Артем</div><div class="team-member">Забережный Илья</div></div>':'<h1>ИИ-помощник<br>для бизнес-клиентов<br><span>Сбер Банка</span></h1><p>Помощник готовит — человек подписывает</p>')+'</div>'+qrCard+endline+'</article>';

const browser=await chromium.launch(process.env.CHROME?{executablePath:process.env.CHROME}:{});
try {
 const p=await browser.newPage({viewport:{width:1920,height:1080}});
 await p.setContent(doc(slide(false)+slide(true))); await p.evaluate(()=>document.fonts.ready);
 await p.pdf({path:resolve(src,"../pitch/pitch-final.pdf"),printBackground:true,preferCSSPageSize:true,tagged:true});
 console.log("pitch-final.pdf готов");
} finally { await browser.close(); }

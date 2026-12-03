/** PDF и исходные кадры монтажа. Фотографии интерфейса создаёт capture.mjs. */
import {createRequire} from "node:module";
import {readFile,mkdir,writeFile} from "node:fs/promises";
import {resolve,dirname} from "node:path";
import {fileURLToPath} from "node:url";
import {execFileSync} from "node:child_process";
const {chromium}=createRequire(new URL("../../apps/web/package.json",import.meta.url))("@playwright/test");
const src=dirname(fileURLToPath(import.meta.url)), root=resolve(src,"../..");
const temp=resolve(process.argv[2]||".cache/pitch-frames");
await mkdir(temp,{recursive:true}); await mkdir(resolve(src,"../pitch"),{recursive:true});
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
const scenes=[
 [10,"home","Вечер предпринимателя","Платёж ещё<br>в планах","Одна фраза — и документ готов."],
 [6,"request","Поручение","Повторить<br>для Беты","На 500 BYN больше прошлого платежа."],
 [8,"draft","Черновик","Сумма по<br>поручению","1 950,00 + 500,00","2 450,00 BYN"],
 [6,"phone-sign","Подтверждение","Код приходит<br>владельцу","Решение принимает клиент."],
 [5,"signed","Ответ банка","Документ<br>принят банком","Статус возвращается в чат."],
 [4,"balance","Деньги на счетах","Сколько<br>на счетах?","Помощник читает остатки в банке."],
 [4,"spending","Операции","На что уходят<br>деньги?","Расходы за период собраны по категориям."],
 [5,"forecast","До конца месяца","Хватит ли<br>на платежи?","В расчёте видны ожидаемые списания."],
 [7,"why","Объяснение","Откуда<br>эта сумма?","Шаги и исходные данные — в разговоре."],
 [10,"dumplings","Вопрос вне банка","А как сварить<br>пельмени?","Ответ помощника из живого чата."],
 [9,"privacy","Обработка текста","Имена остаются<br>внутри банка","ООО Бета → [КОНТРАГЕНТ_1]"],
 [10,"fraud","Проверка безопасности","Звонят якобы<br>из банка","Помощник ставит подозрительный платёж на паузу."],
 [6,"choose","Уточнение","Какой счёт<br>вы имели в виду?","Если есть выбор, решает человек."],
 [5,"decline","Отмена поручения","Клиент сказал<br>«нет»","Уточнение закрыто. Новый документ не создан."],
 [9,"operator","Пульт банка","Оператор видит<br>причину паузы","Ему доступны разговор и статус документа."],
 [8,"reply","Человек в чате","Сотрудник<br>уже в разговоре","Ответ приходит в тот же чат."],
 [4,"admin-journal","Контроль банка","Журнал<br>хранит след","Проверка цепочки обнаруживает изменения."],
 [4,"admin-stop","Контроль банка","Остановить<br>операцию","Роли сотрудников и журнал действий."],
 [7,"GigaChat","Модель Сбера","GigaChat","Банк выбирает провайдера."],
 [7,"Локальная модель","Контур банка","Локальная<br>модель","Запрос обрабатывается внутри банка."],
 [6,"admin-model","Демонстрационный режим","Claude<br>для демо","Обезличенный текст. Смену подтверждает второй сотрудник."],
 [8,"belarus","Беларусь","В реквизитах —<br>данные Беларуси","BYN · УНП · IBAN BY","ЕРИП · ИМНС · ФСЗН"],
 [7,"numbers","Реестр помощника","Документы<br>готовит помощник","32 операции чтения · 26 подготовки","0 операций исполнения"],
 [5,"finish","Для Сбер Банка","Помощник готовит.<br>Человек<br>подписывает.","Попробуйте на своём телефоне."]
];
const browser=await chromium.launch();
try {
 const p=await browser.newPage({viewport:{width:1920,height:1080}});
 await p.setContent(doc(slide(false)+slide(true))); await p.evaluate(()=>document.fonts.ready);
 await p.pdf({path:resolve(src,"../pitch/pitch-final.pdf"),printBackground:true,preferCSSPageSize:true,tagged:true});
 for(const [i,[seconds,key,chapter,title,sub,figure]] of scenes.entries()){
  let side;
  if (key==="finish") side=qrCard;
  else if (key==="numbers") side='<div class="big"><strong>58</strong><small>операций в реестре</small></div>';
  else if (key==="belarus") side='<div class="ledger"><div>Валюта<b>BYN</b></div><div>Счёт<b>BY••</b></div><div>Плательщик<b>УНП</b></div></div>';
  else if (key==="GigaChat"||key==="Локальная модель") side='<div class="stack"><div class="'+(key==="GigaChat"?"chosen":"")+'">GigaChat</div><div class="'+(key==="Локальная модель"?"chosen":"")+'">Локальная модель</div><div>Claude для демо</div></div>';
  else {
   const wide=key==="operator"||key.startsWith("admin-");
   const path=key.startsWith("admin-")?resolve(root,"work/screens/admin/"+key+".png"):resolve(src,"shots/"+key+".png");
   side='<div class="'+(wide?"desktop":"phone")+'"><img src="'+await uri(path)+'"></div>';
  }
  const clock=[0,...scenes.map(s=>s[0])].slice(0,i+1).reduce((a,b)=>a+b,0);
  const tc=Math.floor(clock/60)+':'+String(clock%60).padStart(2,"0");
  const body='<article class="stage movie '+(key.startsWith("admin-")||key==="operator"?"wide":"")+'"><div class="orbit o1"></div><div class="orbit o2"></div><div class="mast">'+mark+'<span>Помощник для бизнеса</span></div><div class="words"><div class="chapter">'+chapter+'</div><h1>'+title+'</h1><p>'+sub+'</p>'+(figure?'<div class="figure">'+figure+'</div>':'')+'</div>'+side+'<div class="progress"><i style="width:'+((i+1)/scenes.length*100)+'%"></i></div><div class="clock">'+tc+'</div></article>';
  await p.setContent(doc(body)); await p.evaluate(()=>document.fonts.ready);
  await p.screenshot({path:resolve(temp,String(i).padStart(2,"0")+".png")});
 }
 await writeFile(resolve(temp,"timing.json"),JSON.stringify(scenes.map(x=>x[0])));
 if(scenes.reduce((n,x)=>n+x[0],0)!==160) throw Error("Хронометраж отличается от 160 секунд");
} finally{await browser.close();}

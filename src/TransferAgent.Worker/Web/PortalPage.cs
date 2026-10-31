namespace TransferAgent.Worker;

// The one page of the web portal: a landing page, the student and staff sign-in, the student portal and the staff dashboard (a single-page app; every view fetches its
// data from the signed-in endpoints in StatusWeb.cs, so the page itself holds no data). Boston University red and the Admissions-style header.
public static class PortalPage
{
    public const string Html = """
        <!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
        <title>Boston University Credit Transfer</title>
        <link rel="icon" href="data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 32 32'%3E%3Crect width='32' height='32' rx='4' fill='%23cc0000'/%3E%3Ctext x='16' y='22' font-family='Georgia,serif' font-size='15' font-weight='700' fill='white' text-anchor='middle'%3EBU%3C/text%3E%3C/svg%3E">
        <link rel="preconnect" href="https://fonts.googleapis.com"><link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>
        <link href="https://fonts.googleapis.com/css2?family=Barlow+Condensed:wght@500;600;700&family=Inter:wght@400;500;600&display=swap" rel="stylesheet">
        <style>
        :root{--red:#cc0000;--red-deep:#a30000;--ink:#1b1f27;--muted:#5d6675;--line:#e6e8ec;--bg:#f6f7f9;--card:#fff;--slate:#4b5b6e;--hover:#fbf1f1;--track:#eceef1;
          --c2:#2d2d2d;--c3:#a5acb5;--warn:#b3261e;--ok:#17803d;--okbg:#e7f5ec;--nobg:#fdeaea;--waitbg:#eef1f5;--actbg:#fff4d6;--act:#8a5a00;
          --shadow:0 1px 2px rgba(20,24,32,.05),0 8px 24px -12px rgba(20,24,32,.12);
          --cond:'Barlow Condensed','Arial Narrow','Roboto Condensed',system-ui,sans-serif;--sans:Inter,system-ui,'Segoe UI',sans-serif}
        @media (prefers-color-scheme:dark){:root{--red:#e03a3a;--red-deep:#ff6b6b;--ink:#eceef2;--muted:#9aa2b0;--line:#2a2f39;--bg:#0f1115;--card:#171a21;--slate:#9fb0c4;--hover:#241a1c;--track:#262b34;
          --c2:#d7dae0;--c3:#6b7482;--warn:#ff8a80;--ok:#5fd68a;--okbg:#14291c;--nobg:#2c1717;--waitbg:#1f242d;--actbg:#2e2610;--act:#f1c76b;--shadow:0 1px 2px rgba(0,0,0,.4),0 8px 24px -12px rgba(0,0,0,.6)}}
        *{box-sizing:border-box}html{scroll-behavior:smooth}
        body{margin:0;background:var(--bg);color:var(--ink);font-family:var(--sans);font-size:15px;line-height:1.5;-webkit-font-smoothing:antialiased}
        a{color:inherit}
        .top{position:sticky;top:0;z-index:10;background:var(--card);border-bottom:1px solid var(--line)}
        .brandrow{max-width:1240px;margin:0 auto;padding:22px 32px;display:flex;justify-content:space-between;align-items:center;gap:20px}
        .title{font-size:26px;letter-spacing:-.01em;font-weight:300;text-decoration:none}.title strong{font-weight:700}
        .bu{background:var(--red);color:#fff;font-family:Georgia,'Times New Roman',serif;font-weight:700;text-align:center;padding:9px 16px 8px;line-height:1.05;box-shadow:inset 0 0 0 3px var(--red),inset 0 0 0 4px rgba(255,255,255,.55);flex:none}
        .bu span{display:block}.bu span:first-child{font-size:25px;letter-spacing:.02em}.bu span:last-child{font-size:15px;letter-spacing:.07em}
        .menubar{border-top:1px solid var(--line)}
        .menu{max-width:1240px;margin:0 auto;padding:0 32px;display:flex;justify-content:space-between;align-items:center;gap:16px}
        .links{display:flex;gap:30px;overflow-x:auto;scrollbar-width:none}.links::-webkit-scrollbar{display:none}
        .links a{font-family:var(--cond);font-weight:600;font-size:24px;text-transform:uppercase;letter-spacing:.01em;text-decoration:none;padding:20px 0 16px;border-bottom:4px solid transparent;white-space:nowrap;transition:border-color .2s,color .2s}
        .links a:hover{border-color:var(--line)}.links a.on{border-color:var(--red)}
        .actions{display:flex;align-items:center;gap:12px;flex:none}.who{color:var(--muted);font-size:14px;white-space:nowrap;max-width:220px;overflow:hidden;text-overflow:ellipsis}
        .pill{font-family:var(--cond);font-weight:600;font-size:20px;text-transform:uppercase;letter-spacing:.04em;color:var(--slate);background:transparent;border:2px solid var(--slate);border-radius:10px;padding:8px 18px;cursor:pointer;display:inline-flex;gap:10px;align-items:center;flex:none;transition:all .2s}
        .pill:hover{border-color:var(--red);color:var(--red)}.pill:focus-visible,.links a:focus-visible,.tile.click:focus-visible,.row:focus-visible,.btn:focus-visible,input:focus-visible{outline:3px solid var(--red);outline-offset:2px}
        .pill svg{width:18px;height:18px}.pill.spin svg{animation:spin .8s linear infinite}@keyframes spin{to{transform:rotate(360deg)}}
        main{max-width:1240px;margin:0 auto;padding:44px 32px 80px}
        .head{margin-bottom:34px}.head h1{font-family:var(--cond);font-weight:600;font-size:54px;line-height:1;margin:0 0 14px;text-transform:uppercase;letter-spacing:.005em}
        .head h1::after{content:"";display:block;width:56px;height:5px;background:var(--red);margin-top:16px;border-radius:2px}.head p{margin:0;color:var(--muted);max-width:680px;font-size:16px}
        .btn{display:inline-block;font-family:var(--cond);font-weight:600;font-size:22px;text-transform:uppercase;letter-spacing:.05em;text-decoration:none;padding:13px 30px;border-radius:10px;border:2px solid var(--red);cursor:pointer;transition:all .2s;background:var(--red);color:#fff}
        .btn:hover{background:var(--red-deep);border-color:var(--red-deep)}.btn.ghost{background:transparent;color:var(--ink);border-color:var(--slate)}.btn.ghost:hover{border-color:var(--red);color:var(--red);background:transparent}
        .hero{padding:34px 0 10px;max-width:760px}.hero h1{font-family:var(--cond);font-weight:600;font-size:76px;line-height:.98;margin:0 0 22px;text-transform:uppercase}.hero h1 em{font-style:normal;color:var(--red)}
        .hero p{font-size:19px;color:var(--muted);margin:0 0 30px;max-width:620px}.cta{display:flex;gap:14px;flex-wrap:wrap}
        .steps3{display:grid;grid-template-columns:repeat(auto-fit,minmax(260px,1fr));gap:20px;margin-top:56px}
        .step3{background:var(--card);border:1px solid var(--line);border-radius:16px;padding:26px;box-shadow:var(--shadow);position:relative}
        .step3::before{content:attr(data-n);font-family:var(--cond);font-weight:700;font-size:44px;color:var(--red);line-height:1;display:block;margin-bottom:10px}
        .step3 h3{font-family:var(--cond);font-weight:600;font-size:24px;text-transform:uppercase;margin:0 0 6px;letter-spacing:.02em}.step3 p{margin:0;color:var(--muted)}
        .login{display:grid;place-items:start center;padding-top:12px}.logincard{width:100%;max-width:470px;background:var(--card);border:1px solid var(--line);border-radius:18px;padding:36px;box-shadow:var(--shadow);position:relative}
        .logincard::before{content:"";position:absolute;left:36px;top:0;width:44px;height:5px;background:var(--red);border-radius:0 0 3px 3px}
        .logincard h1{font-family:var(--cond);font-weight:600;font-size:40px;line-height:1;margin:6px 0 12px;text-transform:uppercase}.logincard .lead{color:var(--muted);margin:0 0 24px}
        label{display:block;font-weight:600;font-size:14px;margin:0 0 8px}
        input[type=text],input[type=email]{width:100%;font:inherit;font-size:17px;padding:13px 14px;border:1.5px solid var(--line);border-radius:10px;background:var(--bg);color:var(--ink);transition:border-color .2s}
        input:focus{border-color:var(--red);outline:none}input.code{letter-spacing:10px;font-size:26px;text-align:center;font-variant-numeric:tabular-nums}
        .logincard .btn{width:100%;margin-top:20px;text-align:center}.msg{margin:16px 0 0;font-size:14px;color:var(--muted);min-height:20px}.msg.err{color:var(--warn)}
        .linkbtn{background:none;border:0;color:var(--red);font:inherit;font-size:14px;cursor:pointer;padding:0;margin-top:14px;text-decoration:underline}
        .tiles{display:grid;grid-template-columns:repeat(auto-fit,minmax(220px,1fr));gap:20px;margin-bottom:24px}
        .tile{background:var(--card);border:1px solid var(--line);border-radius:16px;padding:26px 26px 22px;box-shadow:var(--shadow);position:relative;transition:transform .2s,border-color .2s,box-shadow .2s}
        .tile::before{content:"";position:absolute;left:26px;top:0;width:34px;height:4px;background:var(--red);border-radius:0 0 3px 3px}
        .tile.click{cursor:pointer}.tile.click:hover,.tile.on{border-color:var(--red);transform:translateY(-2px)}
        .tile b{display:block;font-family:var(--cond);font-weight:600;font-size:58px;line-height:1;letter-spacing:-.005em;font-variant-numeric:tabular-nums}
        .tile span{display:block;margin-top:12px;color:var(--muted);font-family:var(--cond);font-weight:500;font-size:16px;letter-spacing:.08em;text-transform:uppercase}
        .tile small{display:block;margin-top:8px;color:var(--muted);font-size:13px}.tile a{display:inline-block;margin-top:16px;color:var(--red);font-weight:500;font-size:14px;text-decoration:none}
        .tile.click:hover a{text-decoration:underline}
        .panels{display:grid;grid-template-columns:repeat(auto-fit,minmax(360px,1fr));gap:20px;margin-bottom:20px}
        .panel{background:var(--card);border:1px solid var(--line);border-radius:16px;padding:28px;min-width:0;box-shadow:var(--shadow)}.panel.wide{grid-column:1/-1}
        .panel h2{margin:0 0 4px;font-family:var(--cond);font-weight:600;font-size:26px;letter-spacing:.02em;text-transform:uppercase}.panel .sub{margin:0 0 20px;color:var(--muted);font-size:14px}
        .panel h2+div,.panel h2+table{margin-top:18px}
        .row{display:grid;grid-template-columns:minmax(130px,210px) 1fr 44px;align-items:center;gap:14px;padding:8px 10px;margin:0 -10px;border-radius:10px;cursor:pointer;transition:background .15s}
        .row:hover,.row.on{background:var(--hover)}.row span{font-size:15px}.row em{font-style:normal;font-weight:600;text-align:right;font-variant-numeric:tabular-nums}
        .track{height:10px;background:var(--track);border-radius:999px;overflow:hidden}.fill{height:10px;background:var(--red);border-radius:999px;transition:width .6s cubic-bezier(.2,.8,.2,1)}
        .hint{color:var(--muted);font-size:13.5px;margin:18px 0 0}.stack{display:flex;height:34px;border-radius:999px;overflow:hidden;gap:3px;margin:22px 0 20px}.stack div{min-width:6px}
        .legend{display:grid;grid-template-columns:14px 1fr auto;gap:10px 12px;align-items:center;font-size:15px}.dot{width:12px;height:12px;border-radius:50%}
        #detail{margin-top:28px;scroll-margin-top:150px}#detail .box{background:var(--card);border:1px solid var(--line);border-radius:16px;padding:28px;box-shadow:var(--shadow)}
        #detail h2{margin:0 0 4px;font-family:var(--cond);font-weight:600;font-size:26px;text-transform:uppercase;letter-spacing:.02em}#detail .sub{color:var(--muted);margin:0 0 18px;font-size:14px}
        .wrap{overflow-x:auto}table{border-collapse:collapse;width:100%;font-size:14px}
        th{font-family:var(--cond);font-weight:600;font-size:15px;letter-spacing:.08em;text-transform:uppercase;color:var(--muted);text-align:left;padding:10px 14px;border-bottom:2px solid var(--line);white-space:nowrap}
        td{padding:12px 14px;border-bottom:1px solid var(--line);white-space:nowrap}table tr:hover td{background:var(--hover)}
        td.n,th.n{text-align:right;font-variant-numeric:tabular-nums}td.t{white-space:normal;min-width:260px}tfoot td{font-weight:700;border-top:2px solid var(--line);border-bottom:0}
        .empty{color:var(--muted);padding:14px 0}.note{color:var(--muted);font-size:13.5px;margin:16px 0 0}.warn{color:var(--warn)}
        dl{display:grid;grid-template-columns:minmax(200px,auto) 1fr;gap:12px 24px;margin:0}dt{color:var(--muted)}dd{margin:0;font-weight:600;font-variant-numeric:tabular-nums}
        .casehead{display:flex;justify-content:space-between;align-items:flex-start;gap:16px;flex-wrap:wrap;margin-bottom:26px}.casehead h2{margin:0}.casehead .sub{margin:4px 0 0}
        .credits{background:var(--okbg);color:var(--ok);border-radius:12px;padding:10px 16px;font-weight:600;text-align:center}.credits b{font-family:var(--cond);font-size:30px;display:block;line-height:1}
        .tracker{display:grid;grid-template-columns:repeat(5,1fr);gap:0;margin:0 0 28px;padding:0;list-style:none}
        .tracker li{position:relative;text-align:center;font-size:13px;color:var(--muted);padding-top:34px}
        .tracker li::before{content:"";position:absolute;left:50%;top:7px;width:18px;height:18px;margin-left:-9px;border-radius:50%;background:var(--track);border:3px solid var(--card);box-shadow:0 0 0 2px var(--track);z-index:1}
        .tracker li::after{content:"";position:absolute;left:-50%;top:15px;width:100%;height:3px;background:var(--track)}.tracker li:first-child::after{display:none}
        .tracker li.done{color:var(--ink)}.tracker li.done::before{background:var(--red);box-shadow:0 0 0 2px var(--red)}.tracker li.done::after,.tracker li.current::after{background:var(--red)}
        .tracker li.current{color:var(--ink);font-weight:600}.tracker li.current::before{background:var(--card);box-shadow:0 0 0 3px var(--red)}
        .course{display:grid;grid-template-columns:1fr auto;gap:6px 18px;padding:18px 0;border-top:1px solid var(--line)}.course:first-of-type{border-top:0}
        .course strong{font-size:16px}.course .meta{color:var(--muted);font-size:13.5px}.course .detail{grid-column:1/-1;color:var(--ink);font-size:14.5px}
        .chip{display:inline-block;border-radius:999px;padding:5px 14px;font-size:13px;font-weight:600;white-space:nowrap;align-self:start}
        .chip.ok{background:var(--okbg);color:var(--ok)}.chip.no{background:var(--nobg);color:var(--warn)}.chip.wait{background:var(--waitbg);color:var(--slate)}.chip.act{background:var(--actbg);color:var(--act)}
        footer{margin-top:36px;padding-top:20px;border-top:1px solid var(--line);color:var(--muted);font-size:13px;display:flex;justify-content:space-between;gap:12px;flex-wrap:wrap}
        @media (max-width:820px){.brandrow{padding:16px 16px}.menu{padding:0 16px}main{padding:28px 16px 56px}.title{font-size:20px}.bu span:first-child{font-size:19px}.bu span:last-child{font-size:12px}
          .links{gap:20px}.links a{font-size:20px;padding:16px 0 12px}.pill{padding:6px 12px;font-size:17px}.head h1{font-size:40px}.tile b{font-size:48px}.hero h1{font-size:52px}.who{display:none}
          .row{grid-template-columns:110px 1fr 36px}dl{grid-template-columns:1fr;gap:4px}dd{margin-bottom:10px}.panel{padding:22px}.panels{grid-template-columns:1fr}.logincard{padding:26px}}
        @media (max-width:520px){.title{font-size:17px;line-height:1.2;min-width:0}.links{gap:16px}.links a{font-size:18px}.pill span{display:none}.pill{padding:6px 10px}.tiles{grid-template-columns:1fr 1fr;gap:12px}
          .tile{padding:20px 16px 16px}.tile b{font-size:40px}.tile span{font-size:14px}.tile::before{left:16px}.panel{padding:20px 16px}.row{grid-template-columns:96px 1fr 30px;gap:10px}.hero h1{font-size:42px}.tracker li{font-size:11px}.course{grid-template-columns:1fr}}
        @media (prefers-reduced-motion:reduce){*{transition:none!important;animation:none!important}html{scroll-behavior:auto}}
        </style></head>
        <body>
        <header class="top">
          <div class="brandrow"><a class="title" href="#home"><strong>Boston University</strong> Credit Transfer</a><div class="bu" role="img" aria-label="Boston University"><span>BOSTON</span><span>UNIVERSITY</span></div></div>
          <div class="menubar"><div class="menu"><nav class="links" id="links" aria-label="Main"></nav><div class="actions" id="actions"></div></div></div>
        </header>
        <main id="view"></main>
        <script>
        const api='/BUCreditTransfer';
        const el=(t,c,x)=>{const e=document.createElement(t);if(c)e.className=c;if(x!=null)e.textContent=x;return e};
        const fmt=n=>Number(n).toLocaleString();
        const usd=n=>'$'+Number(n).toFixed(4);
        const secs=n=>Number(n).toFixed(1)+' s';
        const view=document.getElementById('view');
        let me={role:null,name:''},current=null,page='';
        const ICON='<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M21 12a9 9 0 1 1-2.64-6.36"/><path d="M21 3v6h-6"/></svg>';
        async function loadMe(){try{const r=await fetch(api+'/auth/me',{cache:'no-store',credentials:'same-origin'});me=await r.json()}catch(e){me={role:null,name:''}}}
        async function get(path){const r=await fetch(api+path,{cache:'no-store',credentials:'same-origin'});
          if(r.status===401){await loadMe();nav();render();throw new Error('signed out')}if(!r.ok)throw new Error('HTTP '+r.status);return r.json()}
        async function post(path,body){const r=await fetch(api+path,{method:'POST',credentials:'same-origin',headers:{'Content-Type':'application/json','X-Requested-With':'bu-portal'},body:JSON.stringify(body||{})});
          let d={};try{d=await r.json()}catch(e){}return{ok:r.ok,status:r.status,data:d}}
        function nav(){
          const links=document.getElementById('links'),act=document.getElementById('actions');links.replaceChildren();act.replaceChildren();
          const add=(href,text)=>{const a=el('a',null,text);a.href=href;a.dataset.h=href.slice(1);links.append(a)};
          if(me.role==='admin'){add('#dashboard','Dashboard');add('#metrics','Metrics & AI evidence')}
          else if(me.role==='student'){add('#student','My courses')}
          else{add('#home','Home');add('#student','Student sign in');add('#staff','Staff sign in')}
          const h=(location.hash||'#home').slice(1);links.querySelectorAll('a').forEach(a=>{const on=a.dataset.h===h;a.classList.toggle('on',on);if(on)a.setAttribute('aria-current','page')});
          if(me.role){
            act.append(el('span','who',me.name));
            const r=el('button','pill');r.type='button';r.innerHTML='<span>Refresh</span>'+ICON;r.onclick=async()=>{r.classList.add('spin');try{await render()}finally{setTimeout(()=>r.classList.remove('spin'),400)}};act.append(r);
            const o=el('button','pill','Sign out');o.type='button';o.onclick=async()=>{await post('/auth/logout');me={role:null,name:''};current=null;nav();location.hash='#home';render()};act.append(o)}}
        function go(h){if((location.hash||'#home')==='#'+h)render();else location.hash='#'+h}

        /* ---------- landing and sign-in ---------- */
        function landing(){
          document.title='Boston University Credit Transfer';
          const f=document.createDocumentFragment();const hero=el('section','hero');const h=el('h1');h.append('Transfer credit, ',Object.assign(el('em'),{textContent:'made clear.'}));
          const cta=el('div','cta');const a=el('a','btn','Student sign in');a.href='#student';const b=el('a','btn ghost','Staff sign in');b.href='#staff';cta.append(a,b);
          hero.append(h,el('p',null,'Email your transcript, then follow every course here: what we have received, what a BU faculty member is reviewing, and the result as soon as it is decided.'),cta);
          const s=el('section','steps3');
          [['1','Email your transcript','Send it to the transfer-credit mailbox. We open your case and confirm by email.'],['2','We compare your courses','Each course is compared with BU’s catalogue. We ask you for a syllabus only when one is needed.'],['3','A BU faculty member decides','You see the status of every course here, and the result once it is final.']].forEach(([n,t,x])=>{const c=el('div','step3');c.dataset.n=n;c.append(el('h3',null,t),el('p',null,x));s.append(c)});
          f.append(hero,s);view.replaceChildren(f)}
        function loginView(role){
          const staff=role==='admin';document.title=(staff?'Staff':'Student')+' sign in · Boston University Credit Transfer';
          const wrap=el('div','login'),card=el('div','logincard');
          card.append(el('h1',null,staff?'Staff sign in':'Student sign in'),el('p','lead',staff?'Enter your staff email address. We will email you a one-time code.':'Enter your BU ID or the email address you use for your transfer request. We will email a one-time code to the address we have on record.'));
          const form=el('form');form.noValidate=true;const msg=el('p','msg');msg.setAttribute('role','status');msg.setAttribute('aria-live','polite');
          let id='',step=1;
          const draw=()=>{
            form.replaceChildren();
            if(step===1){
              const l=el('label',null,staff?'Staff email address':'BU ID or email address');l.htmlFor='f-id';const i=el('input');i.id='f-id';i.type='text';i.autocomplete=staff?'email':'username';i.value=id;i.setAttribute('autocapitalize','none');i.spellcheck=false;
              const b=el('button','btn','Email me a code');b.type='submit';form.append(l,i,b);i.focus()}
            else{
              const l=el('label',null,'6-digit code');l.htmlFor='f-code';const i=el('input','code');i.id='f-code';i.type='text';i.inputMode='numeric';i.autocomplete='one-time-code';i.maxLength=6;i.placeholder='000000';
              const b=el('button','btn','Sign in');b.type='submit';const back=el('button','linkbtn','Use a different '+(staff?'address':'ID or email'));back.type='button';back.onclick=()=>{step=1;msg.textContent='';msg.className='msg';draw()};
              form.append(l,i,b,back);i.focus()}
            form.append(msg)};
          form.onsubmit=async e=>{e.preventDefault();msg.className='msg';
            if(step===1){const v=form.querySelector('#f-id').value.trim();if(!v){msg.className='msg err';msg.textContent='Please enter it first.';return}
              id=v;msg.textContent='Sending…';const r=await post('/auth/request',{role,id});
              if(r.status===429){msg.className='msg err';msg.textContent=r.data.error;return}
              step=2;draw();msg.textContent='If that matches a registered account, we have emailed a 6-digit code. It works for a few minutes.'}
            else{const c=form.querySelector('#f-code').value.trim();if(c.length<6){msg.className='msg err';msg.textContent='Please enter all 6 digits.';return}
              msg.textContent='Checking…';const r=await post('/auth/verify',{role,id,code:c});
              if(!r.ok){msg.className='msg err';msg.textContent=r.data.error||'Something went wrong. Please try again.';return}
              await loadMe();nav();go(staff?'dashboard':'student')}};
          card.append(form);wrap.append(card);view.replaceChildren(wrap);draw()}

        /* ---------- shared pieces ---------- */
        function head(title,text){const h=el('div','head');h.append(el('h1',null,title),el('p',null,text));return h}
        function tile(value,label,extra,kind,bucket){
          const t=el('div','tile'+(kind?' click':''));t.append(el('b',null,value),el('span',null,label));if(extra)t.append(el('small',null,extra));
          if(kind){t.dataset.key=kind+':'+bucket;t.append(el('a',null,'View details →'));t.tabIndex=0;t.onclick=()=>show(kind,bucket);t.onkeydown=e=>{if(e.key==='Enter'||e.key===' '){e.preventDefault();show(kind,bucket)}}}return t}
        function panel(title,sub,wide){const p=el('div','panel'+(wide?' wide':''));p.append(el('h2',null,title));if(sub)p.append(el('p','sub',sub));return p}
        function bars(items,kind){
          const host=el('div');const max=Math.max(1,...items.map(i=>i.count));
          for(const i of items){const r=el('div','row');r.dataset.key=kind+':'+i.key;r.tabIndex=0;
            const track=el('div','track');const fill=el('div','fill');fill.style.width=(100*i.count/max)+'%';track.append(fill);
            r.append(el('span',null,i.label),track,el('em',null,String(i.count)));r.onclick=()=>show(kind,i.key);r.onkeydown=e=>{if(e.key==='Enter'||e.key===' '){e.preventDefault();show(kind,i.key)}};host.append(r)}
          return host}
        function table(columns,rows,numeric,foot){
          const w=el('div','wrap');const t=el('table');const h=el('tr');columns.forEach((c,i)=>h.append(el('th',numeric.includes(i)?'n':null,c)));t.append(h);
          for(const r of rows){const tr=el('tr');r.forEach((v,i)=>tr.append(el('td',numeric.includes(i)?'n':(columns[i]==='Title'||columns[i]==='What it does'?'t':null),v)));t.append(tr)}
          if(foot){const f=el('tfoot');const tr=el('tr');foot.forEach((v,i)=>tr.append(el('td',numeric.includes(i)?'n':null,v)));f.append(tr);t.append(f)}
          w.append(t);return w}
        function mark(){document.querySelectorAll('[data-key]').forEach(n=>n.classList.toggle('on',!!current&&n.dataset.key===current.kind+':'+current.bucket))}
        async function show(kind,bucket,quiet){
          current={kind,bucket};mark();const host=document.getElementById('detail');if(!host)return;
          let l;try{l=await get('/dashboard/list?kind='+encodeURIComponent(kind)+'&bucket='+encodeURIComponent(bucket))}catch(e){host.replaceChildren(el('p','empty','Could not load the list.'));return}
          const box=el('div','box');box.append(el('h2',null,l.title),el('p','sub',l.rows.length+' '+(l.rows.length===1?'row':'rows')));
          if(l.rows.length===0)box.append(el('p','empty','Nothing here right now.'));else box.append(table(l.columns,l.rows,[]));
          host.replaceChildren(box);if(!quiet)host.scrollIntoView({behavior:'smooth',block:'start'})}
        function foot(text){const f=el('footer');f.append(el('span',null,text),el('span',null,'Boston University · Transfer Credit Evaluation'));return f}

        /* ---------- the student's own courses ---------- */
        async function student(){
          document.title='My courses · Boston University Credit Transfer';
          const d=await get('/student/data');const f=document.createDocumentFragment();
          f.append(head('My transfer credit','Welcome'+(d.student.firstName?', '+d.student.firstName:'')+'. Here is where each of your courses stands.'));
          if(d.cases.length===0){const p=panel('No transfer request yet');p.append(el('p',null,'When you email your transcript to '+d.intakeEmail+', your courses will appear here.'));const g=el('section','panels');g.append(p);f.append(g)}
          for(const c of d.cases){
            const p=panel('',null,true);p.replaceChildren();
            const hd=el('div','casehead');const left=el('div');left.append(el('h2',null,'Case '+c.caseId),el('p','sub','Opened '+(c.openedUtc?new Date(c.openedUtc).toLocaleDateString(undefined,{year:'numeric',month:'long',day:'numeric'})+' · ':'')+c.headline));hd.append(left);
            if(Number(c.securedCredits)>0){const k=el('div','credits');k.append(el('b',null,c.securedCredits),document.createTextNode('BU credits secured'));hd.append(k)}
            p.append(hd);
            const tr=el('ol','tracker');c.steps.forEach(s=>{const li=el('li',s.state,s.label);tr.append(li)});p.append(tr);
            for(const k of c.courses){
              const row=el('div','course');const l=el('div');l.append(el('strong',null,k.code+(k.title?' · '+k.title:'')),el('div','meta',[k.school,k.term,k.credits,k.grade?'Grade '+k.grade:''].filter(Boolean).join(' · ')));
              row.append(l,el('span','chip '+k.tone,k.label));if(k.detail)row.append(el('div','detail',k.detail));p.append(row)}
            const g=el('section','panels');g.append(p);f.append(g)}
          f.append(foot('Updated '+new Date().toLocaleTimeString()+'. Questions? Reply to any email about your case.'));view.replaceChildren(f)}

        /* ---------- staff: dashboard and AI metrics ---------- */
        async function dashboard(){
          document.title='Dashboard · Boston University Credit Transfer';
          const d=await get('/dashboard/data');const frag=document.createDocumentFragment();
          frag.append(head('Dashboard','Where every transfer-credit case and course stands right now. Select a number or a bar to see those cases.'));
          const tiles=el('section','tiles');tiles.append(
            tile(d.cases.total,'Cases ('+d.cases.open+' still open)',null,'cases','all'),
            tile(d.cases.pastDeadline,'Open cases past their deadline',null,'cases','pastdeadline'),
            tile(d.courses.waiting,'Courses waiting for a decision',null,'courses','waiting'),
            tile(d.courses.percentDecided+'%','Courses decided ('+d.courses.decided+' of '+d.courses.total+')',null,'courses','decided'));
          frag.append(tiles);
          const a=el('section','panels');
          const p1=panel('Cases by status');p1.append(bars(d.cases.buckets,'cases'),el('p','hint','Select a bar to open the matching cases.'));
          const p2=panel('Courses by status');p2.append(bars(d.courses.buckets,'courses'),el('p','hint','Select a bar to open the matching courses.'));a.append(p1,p2);frag.append(a);
          const b=el('section','panels');
          const p3=panel('How course matches were resolved');const m=d.matches;
          if(m.total===0)p3.append(el('p','empty','No course has been matched yet.'));else{
            const stack=el('div','stack');const parts=[['Approved equivalency',m.equivalency,'var(--red)'],['Reused earlier suggestion',m.reused,'var(--c2)'],['New agent run',m.newRun,'var(--c3)']];
            for(const [,n,c] of parts){if(n>0){const s=el('div');s.style.flex=String(n);s.style.background=c;stack.append(s)}}
            const legend=el('div','legend');for(const [label,n,c] of parts){const dot=el('div','dot');dot.style.background=c;legend.append(dot,el('span',null,label),el('span',null,n+' · '+Math.round(100*n/m.total)+'%'))}
            p3.append(stack,legend,el('p','hint',m.percentWithoutAgent+'% were resolved without calling the agent.'))}
          const p4=panel('Open cases by time to deadline');p4.append(bars(d.deadlines,'cases'),el('p','hint','Cases that are decided or posted are not counted.'));b.append(p3,p4);frag.append(b);
          frag.append(Object.assign(el('section'),{id:'detail'}),foot('Updated '+new Date(d.generatedUtc).toLocaleTimeString()+'. Refreshes every minute. Shows case ids, course codes and statuses only.'));
          view.replaceChildren(frag);mark();if(current)await show(current.kind,current.bucket,true)}
        async function metrics(){
          document.title='Metrics & AI evidence · Boston University Credit Transfer';
          const m=await get('/dashboard/metrics');const frag=document.createDocumentFragment();const t=m.totals;
          frag.append(head('Metrics & AI evidence','What the AI work behind these cases actually used and cost. Token counts and times are what the model service reported for each call; the cost is an estimate from the prices below.'));
          const tiles=el('section','tiles');tiles.append(
            tile(fmt(t.calls),'Model calls','across '+t.casesUsingAi+' case'+(t.casesUsingAi===1?'':'s')),
            tile(fmt(t.totalTokens),'Tokens used',fmt(t.inputTokens)+' in ('+fmt(t.cachedTokens)+' cached) · '+fmt(t.outputTokens)+' out'),
            tile(usd(t.costUsd),'Estimated cost (USD)','would be '+usd(t.costUsdWithoutCache)+' with no prompt cache'),
            tile(usd(t.costPerCaseUsd),'Cost per case',fmt(t.tokensPerCase)+' tokens per case on average'),
            tile(secs(t.avgSeconds),'Average model response','per call'));
          frag.append(tiles);
          const p1=panel('By task','Each kind of AI call, with its own tokens, time and cost.',true);
          p1.append(m.agents.length===0?el('p','empty','No model call has been recorded yet.'):table(['Task','What it does','Calls','Input tokens','Cached','Output tokens','Avg time','Slowest','Cost (USD)'],
            m.agents.map(a=>[a.label,a.what,fmt(a.calls),fmt(a.inputTokens),fmt(a.cachedTokens),fmt(a.outputTokens),secs(a.avgSeconds),secs(a.slowestSeconds),usd(a.costUsd)]),[2,3,4,5,6,7,8],
            ['Total','',fmt(t.calls),fmt(t.inputTokens),fmt(t.cachedTokens),fmt(t.outputTokens),'','',usd(t.costUsd)]));
          const g=el('section','panels');g.append(p1);frag.append(g);
          const row=el('section','panels');
          const s=m.savings;const p2=panel('What reuse saved','Courses that did not need a new model call.');
          const dl=el('dl');const add=(k,v)=>dl.append(el('dt',null,k),el('dd',null,v));
          add('Courses resolved by an earlier BU decision',s.byEarlierDecision+' of '+s.courses);add('Matcher answers from the model',String(s.matcherFromModel));add('Matcher answers reused from the cache',s.matcherFromCache+' ('+s.cacheHitPercent+'% cache hit)');
          add('Matched without any model call (nothing similar)',String(s.matcherNoCall));add('Model calls avoided in total',String(s.callsAvoided));p2.append(dl);
          const p3=panel('Cost basis','How the dollar figures are worked out.');const pr=m.prices;const dl2=el('dl');
          const add2=(k,v)=>dl2.append(el('dt',null,k),el('dd',null,v));
          add2('Model',pr.model||'(none recorded)');add2('Input',usd(pr.inputPer1m)+' per million tokens');add2('Cached input',usd(pr.cachedPer1m)+' per million tokens');add2('Output',usd(pr.outputPer1m)+' per million tokens');p3.append(dl2);
          p3.append(el('p',pr.confirmed?'note':'note warn',pr.confirmed?'These prices are confirmed.':'Estimate: these prices are public list prices that have not been checked against your Azure invoice. They are rows in rule_settings (llm.price_*) and can be changed there.'));
          row.append(p2,p3);frag.append(row);
          const row2=el('section','panels');
          const p4=panel('Cost per case');p4.append(m.cases.length===0?el('p','empty','No case has used the model yet.'):table(['Case','Calls','Tokens','Cost (USD)'],m.cases.map(c=>[c.caseId,fmt(c.calls),fmt(c.tokens),usd(c.costUsd)]),[1,2,3]));
          const p5=panel('Speed','Median times, from a course being flagged to the student being told.');const dl3=el('dl');const sp=m.speed;
          const add3=(k,v)=>dl3.append(el('dt',null,k),el('dd',null,v));
          add3('Flagged to student told',sp.flaggedToTold);add3('First response to a student',sp.firstResponse);add3('Waiting on the student',sp.waitingOnStudent);add3('Waiting on the evaluator',sp.waitingOnEvaluator);
          add3('Our system, syllabus to packet',sp.systemToPacket);add3('Our system, decision to student told',sp.systemToTell);p5.append(dl3);row2.append(p4,p5);frag.append(row2);
          const p6=panel('Recent model calls','The latest calls, as recorded when they were made.',true);
          p6.append(m.recent.length===0?el('p','empty','Nothing recorded yet.'):table(['Time (UTC)','Case','Task','Model','Input','Cached','Output','Time','Cost (USD)'],
            m.recent.map(r=>[r.atUtc.replace('T',' ').slice(0,16),r.caseId||'',r.agent,r.model||'',fmt(r.inputTokens),fmt(r.cachedTokens),fmt(r.outputTokens),secs(r.seconds),usd(r.costUsd)]),[4,5,6,7,8]));
          const g2=el('section','panels');g2.append(p6);frag.append(g2);
          frag.append(foot('Updated '+new Date(m.generatedUtc).toLocaleTimeString()+'. Refreshes every minute. Shows case ids and token counts only.'));
          view.replaceChildren(frag)}

        /* ---------- routing ---------- */
        async function render(){
          const h=(location.hash||'#home').slice(1);nav();
          if(h!==page)current=null;page=h;
          try{
            if(h==='student'){if(me.role==='student')return await student();if(me.role==='admin')return go('dashboard');return loginView('student')}
            if(h==='staff'){if(me.role==='admin')return go('dashboard');if(me.role==='student')return go('student');return loginView('admin')}
            if(h==='dashboard'||h==='metrics'){if(me.role==='admin')return await(h==='metrics'?metrics():dashboard());if(me.role==='student')return go('student');return loginView('admin')}
            if(me.role==='admin')return go('dashboard');if(me.role==='student')return go('student');landing()
          }catch(e){if(e.message!=='signed out')view.replaceChildren(el('p','empty','Could not load: '+e.message))}}
        window.addEventListener('hashchange',()=>{current=null;render();window.scrollTo(0,0)});
        loadMe().then(render);
        setInterval(()=>{if(me.role&&(location.hash||'#home')!=='#home')render().catch(()=>{})},60000);
        </script></body></html>
        """;
}

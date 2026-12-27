/* ================= HELPERS ================= */
const $=s=>document.querySelector(s), $$=s=>[...document.querySelectorAll(s)];
const pad=n=>String(n).padStart(2,'0');
const hhmmss=d=>`${pad(d.getHours())}:${pad(d.getMinutes())}:${pad(d.getSeconds())}`;
const dstr=d=>`${pad(d.getDate())}/${pad(d.getMonth()+1)}/${d.getFullYear()+543}`;
// เวลาจากฐานข้อมูล (YYYY-MM-DD HH:MM:SS) เป็นวันที่แบบ พ.ศ. ให้ตรงกันทุกหน้า ; อ่านไม่ได้ให้คงค่าเดิม
const dbTime=s=>{const d=new Date(String(s).replace(' ','T'));return isNaN(d)?[String(s??''),'']:[dstr(d),hhmmss(d)];};
/* ===== fetch: ถ้า session หมดอายุ (เซิร์ฟเวอร์ส่งส่วนหัว X-Session-Expired) ให้กลับไปหน้าเข้าสู่ระบบ ===== */
const _nativeFetch = window.fetch.bind(window);
window.fetch = (...args) => _nativeFetch(...args).then(res => {
  // ไม่พากลับ /login ซ้ำถ้าอยู่หน้ากลุ่มเข้าสู่ระบบอยู่แล้ว (กันวนรีโหลดไม่รู้จบเมื่อเซสชันไม่ถูกต้อง)
  const onAuthPage = /^\/(login|forgot-password|reset-password)(\/|$)/.test(location.pathname);
  if (res.status === 401 && res.headers.get('X-Session-Expired') && !onAuthPage) location.href = '/login';
  return res;
});
let toastT;
function toast(m){const t=$('#toast');if(!t)return;t.textContent=m;t.classList.add('on');clearTimeout(toastT);toastT=setTimeout(()=>t.classList.remove('on'),2600);}

/* ================= LOGIN (เฉพาะหน้า login.html) ================= */
if ($('#btnLogin')) {
  $('#btnLogin').onclick = () => {
    const email = $('#liEmail').value.trim();
    const password = $('#liPass').value;
    const errBox = $('#loginErr');
    const btn = $('#btnLogin');

    if (errBox) errBox.style.display = 'none';
    btn.disabled = true;
    const originalText = btn.textContent;
    btn.textContent = 'กำลังเข้าสู่ระบบ...';

    fetch('/login', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ email, password })
    })
      .then(res => res.json().then(data => ({ ok: res.ok, data })))
      .then(({ ok, data }) => {
        if (ok && data.success) {
          location.href = data.redirect || '/dashboard';
        } else {
          if (errBox) { errBox.textContent = data.error || 'เข้าสู่ระบบไม่สำเร็จ'; errBox.style.display = 'block'; }
          btn.disabled = false;
          btn.textContent = originalText;
        }
      })
      .catch(() => {
        if (errBox) { errBox.textContent = 'ไม่สามารถเชื่อมต่อกับเซิร์ฟเวอร์ได้'; errBox.style.display = 'block'; }
        btn.disabled = false;
        btn.textContent = originalText;
      });
  };
}

/* ================= SIGNUP (เฉพาะหน้า signup.html) ================= */
if ($('#btnSignup')) {
  $('#btnSignup').onclick = () => {
    const email = $('#suEmail').value.trim();
    const username = $('#suUsername').value.trim();
    const password = $('#suPassword').value;
    const confirm_password = $('#suConfirm').value;
    const errBox = $('#signupErr');
    const btn = $('#btnSignup');

    if (errBox) errBox.style.display = 'none';
    btn.disabled = true;
    const originalText = btn.textContent;
    btn.textContent = 'กำลังสร้างบัญชี...';

    fetch('/signup', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ email, username, password, confirm_password })
    })
      .then(res => res.json().then(data => ({ ok: res.ok, data })))
      .then(({ ok, data }) => {
        if (ok && data.success) {
          location.href = data.redirect || '/dashboard';
        } else {
          if (errBox) { errBox.textContent = data.error || 'สร้างบัญชีไม่สำเร็จ'; errBox.style.display = 'block'; }
          btn.disabled = false;
          btn.textContent = originalText;
        }
      })
      .catch(() => {
        if (errBox) { errBox.textContent = 'ไม่สามารถเชื่อมต่อกับเซิร์ฟเวอร์ได้'; errBox.style.display = 'block'; }
        btn.disabled = false;
        btn.textContent = originalText;
      });
  };
}
// หมายเหตุ: ปุ่มสลับ login/signup/forgot, ปุ่มเมนูฝั่งซ้าย, ปุ่ม logout และกระดิ่งแจ้งเตือน
// ไม่ต้องผูก event ที่นี่แล้ว เพราะเปลี่ยนเป็น href/onclick="location.href=...' ตรงๆ ใน
// template แต่ละไฟล์แล้ว (ไม่ใช่ data-go/data-auth แบบ SPA เดิม)

/* ================= GLOBAL STATE ================= */
/* [สำคัญ] state ก้อนนี้อยู่ในหน่วยความจำของเบราว์เซอร์ (client-side) เท่านั้น เดิมตอนเป็น
   SPA ทุกหน้าอยู่ใน DOM เดียวกันตลอด session จึงสะสมตัวเลขได้ต่อเนื่อง แต่ตอนนี้แต่ละหน้า
   เป็นคนละ page load กัน -> kTotal/kKnown/kUnknown ฯลฯ จะรีเซ็ตเป็น 0 ทุกครั้งที่เปลี่ยนหน้า
   ถ้าต้องการให้ตัวเลขสะสมข้ามหน้าได้จริง ต้องย้ายการนับไปไว้ฝั่ง Flask backend (เช่นเปิด
   endpoint /api/stats ให้เก็บผลรวมไว้ในตัวแปร/DB แล้วให้ทุกหน้าดึงค่ามาแสดงแทนการนับเองใน
   เบราว์เซอร์) ตอนนี้ยังเป็นแค่แพตช์ฝั่ง client ให้ไม่ crash เท่านั้น ยังไม่ได้แก้ปัญหานี้ */
const BUDGET=[['Packet Capture',100],['Preprocessing',200],['Hybrid Detection',100],['Risk Assessment',50],['Incident Logging',50],['Dashboard Update',100],['LINE Alert',150]];

let state={
  running:false, timer:null, clockT:null,
  high:0, lastRt:0, lastMl:0,
  live:[], alerts:[], incidents:[], notisDB:[], notiChannel:'',
  srcCount:{}, dstCount:{},
  series:{label:[],n:[],k:[],u:[]}, tickN:0,tickK:0,tickU:0,
  page:1, perPage:8, detail:null,
  logTotal:0, logPages:1, notiPage:1, notiPerPage:20, notiTotal:0, notiPages:1
};

/* ================= REAL ENGINE INTEGRATION (FLASK API) ================= */
function startEngine(){
  if(state.running) return;
  state.running=true;
  if($('#btnFeed')) $('#btnFeed').textContent='หยุดรับทราฟฟิก';
  if($('#lStat')) $('#lStat').textContent='ทำงานอยู่';
  if($('#ledConn')) $('#ledConn').classList.remove('red');
  log('sys','[SYS]','เริ่มเล่นซ้ำทราฟฟิกจำลองจาก CICIDS2017 ผ่าน Backend (ลำดับตรวจจับ RF → IF)');

  loop();
  fetchLogsFromDB();

  state.clockT=setInterval(()=>{ if($('#clock')) $('#clock').textContent=hhmmss(new Date()); },1000);
  if($('#clock')) $('#clock').textContent=hhmmss(new Date());
  if(!charts && $('#chLine')) initCharts();
  if(!state.tickT) state.tickT=setInterval(tick,3000);
}

function stopEngine(){
  state.running=false; clearTimeout(state.timer); clearInterval(state.clockT);
  if($('#btnFeed')) $('#btnFeed').textContent='เริ่มรับทราฟฟิก';
  if($('#lStat')) $('#lStat').textContent='หยุดชั่วคราว';
  if($('#ledConn')) $('#ledConn').classList.add('red');
  log('sys','[SYS]','หยุดสตรีมทราฟฟิกแล้ว');
}
if($('#btnFeed')) $('#btnFeed').onclick=()=>state.running?stopEngine():startEngine();

function loop(){
  if(!state.running) return;
  const speed = +($('#setSpeed')?.value || getSavedSpeed() || 900);

  const t0 = performance.now();   // เวลาตอบสนองจริง: ไป-กลับผ่าน HTTP วัดที่เบราว์เซอร์
  fetch('/api/simulate_traffic', { method: 'POST' })
    .then(res => {
      if(!res.ok) throw new Error('HTTP ' + res.status);   // เซิร์ฟเวอร์ตอบ 500/503: ไม่นับเป็นทราฟฟิก
      return res.json();
    })
    .then(data => {
      processRealTraffic(data, performance.now() - t0);
    })
    .catch(err => {
      console.error("[API ERROR]", err);
      log('rf','[ERR]','ตรวจจับไม่สำเร็จ (/api/simulate_traffic): ' + err.message);
    });

  state.timer = setTimeout(loop, speed);
}

function processRealTraffic(data, rtMs){
  // ใช้ detection_type ที่ backend ส่งมาตรงๆ (Known Attack / Unknown Attack / Normal Traffic)
  // แทนการเดาแบบสุ่ม 5% เหมือนโค้ดเดิม เพราะตอนนี้ hybrid_engine.py สเกลข้อมูลถูกต้องแล้ว
  // ผลลัพธ์จริงเชื่อถือได้
  let resultGroup = data.detection_type === 'Known Attack' ? 'Known Attack'
                   : data.detection_type === 'Unknown Attack' ? 'Unknown Attack'
                   : 'Normal';
  let isUnknown = resultGroup === 'Unknown Attack';

  const f = {
    id: data.actual_label ? `INC-${Math.floor(10000 + Math.random() * 90000)}` : 'FLOW-TMP',
    t: new Date(data.timestamp),
    src: data.src_ip,
    dst: data.dst_ip,
    dport: Math.floor(Math.random() * (8080 - 80 + 1)) + 80,
    proto: 'TCP',
    sport: Math.floor(Math.random() * (65535 - 1024 + 1)) + 1024,
    attack: resultGroup === 'Normal' ? '—' : data.attack_type,
    method: isUnknown ? 'Isolation Forest' : (resultGroup === 'Normal' ? 'Hybrid (Pass)' : 'Random Forest'),
    result: resultGroup,
    rfLabel: data.attack_type,
    // ค่าจริงจากโมเดล (ส่งมาจาก backend): Known = ความน่าจะเป็นของ RF, Normal = 1 - ความน่าจะเป็นโจมตี,
    // Unknown = anomaly score ของ IF (ยิ่งสูงยิ่งผิดปกติ) ถ้าไม่มีค่าจะแสดง "—" ไม่สุ่มขึ้นเอง
    rfProb: (!isUnknown && typeof data.confidence === 'number') ? data.confidence : null,
    ifScore: (isUnknown && typeof data.confidence === 'number') ? data.confidence.toFixed(4) : null,
    score: data.risk_score,
    risk: resultGroup === 'Normal' ? 'Low' : data.risk_level,
    proc: data.processing_time_ms,
    rt: Number(rtMs).toFixed(1)
  };

  state.lastRt = f.rt;
  state.lastMl = Number(data.ml_processing_time_ms ?? data.processing_time_ms ?? 0).toFixed(1);
  state.srcCount[f.src] = (state.srcCount[f.src] || 0) + 1;
  state.dstCount[f.dst] = (state.dstCount[f.dst] || 0) + 1;

  // ตัวนับ tick ใช้แค่วาดกราฟเส้นแนวโน้ม (recent trend) เท่านั้น ไม่ใช่ตัวเลขสะสมรวม
  // ตัวเลขสะสมจริง (kTotal/kKnown/...) มาจาก /api/stats ฝั่ง server แล้ว (ดู fetchStats())
  if(f.result === 'Known Attack') { state.tickK++; }
  else if(f.result === 'Unknown Attack') { state.tickU++; }
  else { state.tickN++; }
  if(f.risk === 'High') state.high++;  // ใช้เฉพาะไฟสถานะ "พบภัยคุกคาม" ช่วง session นี้เท่านั้น

  if(f.result === 'Known Attack'){
    log('rf','[RF]',`${f.src} → ${f.dst} ตรวจพบ ${f.attack} (Random Forest)`);
  } else if(f.result === 'Unknown Attack'){
    log('rf','[RF]',`${f.src} → ${f.dst} ผ่าน RF · ส่งต่อ Isolation Forest`);
    log('if','[IF]',`พบความผิดปกติ Anomaly Score ${f.ifScore}`);
  } else {
    if(Math.random() < 0.2) log('nm','[OK]',`${f.src} → ${f.dst} ทราฟฟิกปกติ (${f.proc} ms)`);
  }

  state.live.unshift(f);
  if(state.live.length > 120) state.live.pop();
  renderLive();

  if(f.result !== 'Normal'){
    state.alerts.unshift(f);
    if(state.alerts.length > 7) state.alerts.pop();
    renderAlerts();
    if(f.risk === 'High' && $('#bellDot')) $('#bellDot').classList.add('on');
  }
  renderKpi();
  fetchStats(); // ดึงตัวเลขสะสมจริงจาก server มาอัปเดตการ์ด KPI ทันทีหลังทราฟฟิกใหม่เข้ามา
}

/* ================= FETCH DATA FROM SQLITE DB ================= */
// detection_type ในฐานข้อมูลเก็บเป็น Known Attack / Unknown Attack ส่วนแถวเก่าอาจเก็บเป็นชื่อโมเดล จึงแปลงให้เป็นแบบเดียวกัน
function incidentResult(item){
  if(item.attack_type === 'BENIGN') return 'Normal';
  return ['Unknown Attack','Isolation Forest'].includes(item.detection_type) ? 'Unknown Attack' : 'Known Attack';
}
const RESULT_METHOD={'Known Attack':'Random Forest','Unknown Attack':'Isolation Forest','Normal':'Hybrid (Pass)'};

function mapIncident(item){
  const result = incidentResult(item);
  return {
    db_id: item.id,
    id: `INC-${String(item.id).padStart(5,'0')}`,
    t: new Date(item.timestamp),
    src: item.src_ip,
    dst: item.dst_ip,
    attack: item.attack_type,
    method: RESULT_METHOD[result],
    score: item.risk_score,
    risk: item.risk_level,
    proc: item.processing_time_ms,
    result
  };
}

/* หน้า Logs: กรองและแบ่งหน้าที่เซิร์ฟเวอร์ (/api/logs?page=...) จึงดูย้อนหลังได้ครบทุกรายการ ไม่จำกัด 50 รายการ */
let logSeq = 0, logDebounce = null;
function logParams(){
  const p = new URLSearchParams();
  [['from','#gFrom'],['to','#gTo'],['type','#gType'],['risk','#gRisk'],['q','#gQ']].forEach(([k, id]) => {
    const v = ($(id)?.value || '').trim(); if (v) p.set(k, v);
  });
  return p;
}
function fetchIncidentsPage(){
  const p = logParams(); p.set('page', state.page); p.set('per_page', state.perPage);
  const seq = ++logSeq;
  fetch('/api/logs?' + p.toString())
    .then(res => res.ok ? res.json() : Promise.reject(new Error('HTTP ' + res.status)))
    .then(d => {
      if (seq !== logSeq) return;   // มีคำขอใหม่กว่าแล้ว ทิ้งผลเก่า
      state.incidents = d.items.map(mapIncident);
      state.logTotal = d.total; state.logPages = d.pages; state.page = d.page;
      fillTypes(d.types); renderLogs();
    })
    .catch(err => console.error('Error loading logs from DB:', err));
}
function fetchLogsFromDB(){
  if ($('#tbLogs')) { fetchIncidentsPage(); return; }
  fetch('/api/logs')
    .then(res => res.json())
    .then(dbLogs => { state.incidents = dbLogs.map(mapIncident); renderLogs(); fillTypes(); })
    .catch(err => console.error("Error loading logs from DB:", err));
}

/* ================= STATS จาก Server (ตัวเลขสะสมจริง ข้ามหน้า/ข้ามแท็บได้) ================= */
function fetchStats(){
  fetch('/api/stats')
    .then(res=>res.json())
    .then(s=>{
      if($('#kTotal')) $('#kTotal').innerHTML=s.total.toLocaleString()+'<small>โฟลว์</small>';
      if($('#kKnown')) $('#kKnown').textContent=s.known.toLocaleString();
      if($('#kUnknown')) $('#kUnknown').textContent=s.unknown.toLocaleString();
      if($('#kNormal')) $('#kNormal').textContent=s.normal.toLocaleString();
      if($('#kHigh')) $('#kHigh').textContent=s.high.toLocaleString();
      if($('#kInc')) $('#kInc').textContent=(s.incidents_count||0).toLocaleString();
      if($('#kProc')) $('#kProc').innerHTML=Math.round(s.avg_processing_ms||0)+'<small>ms</small>';
      if(charts){
        charts.pie.data.datasets[0].data=[s.normal,s.known,s.unknown];
        charts.pie.update();
      }
    })
    .catch(err=>console.error('[STATS ERROR]',err));
}

/* ================= ประวัติแจ้งเตือนจริงจาก DB (ตาราง notifications) ================= */
const NOTI_CH={
  LINE:{label:'LINE', av:'LINE', cls:'', cfg:'LINE_CHANNEL_ACCESS_TOKEN'},
  Email:{label:'Email', av:'MAIL', cls:' mail', cfg:'SMTP_USER / SMTP_PASSWORD / EMAIL_TO'}
};
const notiCh=n=>NOTI_CH[n && n.channel]||NOTI_CH.LINE;
const esc=s=>String(s==null?'':s).replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));

let notiSeq = 0;
function fetchNotifications(){
  const ch = state.notiChannel;   // '' = ทุกช่องทาง | 'line' | 'email'
  const p = new URLSearchParams({ page: state.notiPage, per_page: state.notiPerPage });
  if (ch) p.set('channel', ch);
  const seq = ++notiSeq;
  fetch('/api/notifications?' + p.toString())
    .then(res => res.json())
    .then(d => {
      if (seq !== notiSeq || ch !== state.notiChannel) return;
      state.notisDB = d.items; state.notiTotal = d.total; state.notiPages = d.pages; state.notiPage = d.page;
      renderNoti();
    })
    .catch(err => console.error('[NOTI ERROR]', err));
}

const NOTI_STATUS={success:{label:'ส่งสำเร็จ',cls:'t-lo'},skipped:{label:'ข้าม',note:'ครบเพดานต่อวัน',cls:'t-n'},failed:{label:'ล้มเหลว',cls:'t-hi'}};
const notiStatus=n=>NOTI_STATUS[n.status]||NOTI_STATUS.failed;

function renderNoti(){
  if(!$('#tbNoti')) return;
  const rows=state.notisDB||[];
  if($('#nCount')) $('#nCount').textContent=(state.notiTotal||0).toLocaleString()+' รายการ';
  if($('#nPager')){
    $('#nPager').innerHTML = state.notiPages>1
      ? pagerHTML(state.notiPage,state.notiPages)+`<span class="pager-info">หน้า ${state.notiPage} / ${state.notiPages}</span>` : '';
    $$('#nPager button[data-pg]').forEach(b=>b.onclick=()=>{ state.notiPage=+b.dataset.pg; fetchNotifications(); });
  }
  const tb=$('#tbNoti');
  if(!rows.length){
    tb.innerHTML='<tr><td colspan="6"><div class="empty">ยังไม่มีการแจ้งเตือนถูกส่งออก</div></td></tr>';
    if($('#lineBox')) $('#lineBox').innerHTML=`<div class="line-av${state.notiChannel==='email'?' mail':''}">${state.notiChannel==='email'?'MAIL':'LINE'}</div><div class="line-msg"><div class="h">แจ้งเตือนภัยคุกคามเครือข่าย</div><div class="meta">ยังไม่มีข้อความถูกส่งออก</div></div>`;
    return;
  }

  tb.innerHTML=rows.map(n=>`<tr>
    <td><span class="tag t-n">${notiCh(n).label}</span></td>
    <td class="mono">${dbTime(n.sent_at).map(esc).join('<br>')}</td>
    <td>${n.incident_id ? '#'+esc(n.incident_id)+' · '+esc(n.attack_type||'—') : '—'}</td>
    <td title="${esc(n.recipient)}">${esc(n.recipient)}</td>
    <td><span class="tag ${notiStatus(n).cls}">${notiStatus(n).label}</span>${notiStatus(n).note ? `<small class="noti-note">${notiStatus(n).note}</small>` : ''}</td>
    <td>${n.status!=='success' ? `<button class="btn btn-s ghost" data-resend="${n.id}">ส่งซ้ำ</button>` : ''}</td>
  </tr>`).join('');

  $$('#tbNoti [data-resend]').forEach(b=>b.onclick=()=>{
    const cfg=notiCh(rows.find(n=>String(n.id)===b.dataset.resend)).cfg;
    fetch(`/api/notifications/resend/${b.dataset.resend}`, {method:'POST'})
      .then(res=>res.json())
      .then(r=>{ toast(r.success ? 'ส่งซ้ำสำเร็จ' : `ส่งซ้ำไม่สำเร็จ (เช็คการตั้งค่า ${cfg})`); fetchNotifications(); })
      .catch(()=>toast('เกิดข้อผิดพลาดขณะส่งซ้ำ'));
  });

  const latest=rows[0];
  if($('#lineBox') && latest){
    $('#lineBox').innerHTML=`<div class="line-av${notiCh(latest).cls}">${notiCh(latest).av}</div><div class="line-msg">
      <div class="h">แจ้งเตือนภัยคุกคามเครือข่าย</div>
      <div class="body">${esc(latest.message)}</div>
      <div class="meta">สถานะ: ${notiStatus(latest).label}${notiStatus(latest).note ? ` (${notiStatus(latest).note})` : ''} · ผู้รับ: ${esc(latest.recipient)}</div>
    </div>`;
  }
}
if($('#btnResendAll')){
  $('#btnResendAll').onclick=()=>{
    const failed=(state.notisDB||[]).filter(n=>n.status==='failed');
    if(!failed.length){toast('ไม่มีรายการที่ล้มเหลว');return;}
    toast(`กำลังส่งซ้ำ ${failed.length} รายการในหน้านี้...`);
    Promise.all(failed.map(n=>fetch(`/api/notifications/resend/${n.id}`,{method:'POST'})))
      .then(()=>{toast('ส่งซ้ำครบทุกรายการแล้ว');fetchNotifications();});
  };
}
// แท็บแยกช่องทาง: ทั้งหมด / LINE / Email (ใช้ ?channel= ของ /api/notifications)
if($('#notiTabs')){
  $$('#notiTabs [data-ch]').forEach(b=>b.onclick=()=>{
    state.notiChannel=b.dataset.ch; state.notiPage=1;
    $$('#notiTabs [data-ch]').forEach(x=>{ x.classList.toggle('on',x===b); x.setAttribute('aria-pressed',x===b); });
    fetchNotifications();
  });
}

function log(cls,tag,msg){
  const c=$('#console');
  if(!c) return;
  const d=document.createElement('div');
  d.innerHTML=`<span class="t">${hhmmss(new Date())}</span> <span class="${cls}">${tag}</span> ${msg}`;
  c.appendChild(d);
  while(c.children.length>240) c.removeChild(c.firstChild);
  c.scrollTop=c.scrollHeight;
}
if($('#btnClearLog')) $('#btnClearLog').onclick=()=>{ if($('#console')) $('#console').innerHTML=''; };

/* ================= RENDER FUNCTIONS ================= */
function riskTag(r){return r==='High'?'<span class="tag t-high">High</span>':r==='Medium'?'<span class="tag t-md">Medium</span>':'<span class="tag t-lo">Low</span>';}
function resTag(r){return r==='Known Attack'?'<span class="res known">Known Attack</span>':r==='Unknown Attack'?'<span class="res unknown">Unknown Attack</span>':'<span class="res">Normal</span>';}

function renderKpi(){
  // kTotal/kKnown/kUnknown/kNormal/kHigh/kInc/kProc มาจาก fetchStats() (server) แล้ว
  // ฟังก์ชันนี้อัปเดตเฉพาะค่าที่เป็น local/session จริงๆ (ค่าล่าสุดของ "หน้านี้ตอนนี้")
  if($('#tbRt')) $('#tbRt').textContent=state.lastRt+' ms';
  if($('#lProc')) $('#lProc').innerHTML=state.lastRt+'<small>ms</small>';
  if($('#lPps')) $('#lPps').textContent=(state.rate||0).toFixed(1);
  if($('#lMl')) $('#lMl').innerHTML=state.lastMl+'<small>ms</small>';
  if($('#kRate')) $('#kRate').textContent=(state.rate||0).toFixed(1)+' โฟลว์/วินาที';
  if($('#ledProt')) $('#ledProt').classList.toggle('red',state.high>0);
  if($('#txtProt')) $('#txtProt').textContent=state.high>0?'พบภัยคุกคาม':'กำลังเฝ้าระวัง';
  renderRank();
}

function renderLive(){
  if(!$('#tbLive')) return;
  const fr=$('#fRes').value,fp=$('#fProto').value,fk=$('#fRisk').value,q=$('#fQ').value.trim().toLowerCase();
  const rows=state.live.filter(f=>(!fr||f.result===fr)&&(!fp||f.proto===fp)&&(!fk||f.risk===fk)&&(!q||f.src.includes(q)||f.dst.includes(q))).slice(0,60);
  const tb=$('#tbLive');
  if(!rows.length){tb.innerHTML='<tr><td colspan="7"><div class="empty">รอทราฟฟิกเรียลไทม์จากระบบ...</div></td></tr>';return;}
  tb.innerHTML=rows.map(f=>`<tr class="click" data-dbid="" data-inc="${f.id}">
    <td class="mono">${hhmmss(f.t)}</td><td class="mono">${f.src}</td><td class="mono">${f.dst}:${f.dport}</td>
    <td>${f.proto}</td><td>${resTag(f.result)}</td>
    <td class="mono">${f.result==='Unknown Attack'?(f.ifScore??'—'):(f.rfProb==null?'—':(f.rfProb*100).toFixed(1)+'%')}</td>
    <td>${riskTag(f.risk)}</td></tr>`).join('');
  bindRows(tb);
}
if($('#tbLive')){
  ['#fRes','#fProto','#fRisk','#fQ'].forEach(s=>{ if($(s)) $(s).oninput=renderLive; });
}

function renderAlerts(){
  if(!$('#tbAlerts')) return;
  const tb=$('#tbAlerts');
  if(!state.alerts.length){tb.innerHTML='<tr><td colspan="4"><div class="empty">ยังไม่มีการแจ้งเตือน ระบบกำลังเฝ้าดูทราฟฟิกอยู่</div></td></tr>';return;}
  tb.innerHTML=state.alerts.map(f=>`<tr class="click" data-dbid="" data-inc="${f.id}">
    <td class="mono">${hhmmss(f.t)}</td><td class="mono">${f.src}</td><td>${f.attack}</td>
    <td>${riskTag(f.risk)}</td></tr>`).join('');
  bindRows(tb);
}
if($('#btnClearAlerts')) $('#btnClearAlerts').onclick=()=>{state.alerts=[];renderAlerts();};

function renderRank(){
  if(!$('#rkSrc') && !$('#rkDst')) return;
  const draw=(obj,el)=>{
    if(!$(el)) return;
    const arr=Object.entries(obj).sort((a,b)=>b[1]-a[1]).slice(0,5);
    if(!arr.length){$(el).innerHTML='<div class="empty">ยังไม่มีข้อมูล</div>';return;}
    const max=arr[0][1];
    $(el).innerHTML=arr.map(([ip,c],i)=>`<div class="rank"><span class="n">${i+1}</span>
      <div><div class="ip">${ip}</div><div class="bar"><i style="width:${c/max*100}%"></i></div></div>
      <span class="c">${c}</span></div>`).join('');
  };
  draw(state.srcCount,'#rkSrc'); draw(state.dstCount,'#rkDst');
}

function fillTypes(types){
  if(!$('#gType')) return;
  const set = types || [...new Set(state.incidents.map(f=>f.attack))];
  const sel=$('#gType'), cur=sel.value;
  sel.innerHTML='<option value="">ประเภทการโจมตีทั้งหมด</option>'+set.map(t=>`<option value="${esc(t)}"${t===cur?' selected':''}>${esc(t)}</option>`).join('');
}

/* ปุ่มเลขหน้า: แสดงหน้าแรก/หน้าสุดท้าย และหน้าใกล้เคียงหน้าปัจจุบัน (ตัวเลขอื่นย่อด้วย …) */
function pagerHTML(page, pages){
  const nums = [...new Set([1, pages, page-2, page-1, page, page+1, page+2].filter(n => n >= 1 && n <= pages))].sort((a,b) => a-b);
  let html = `<button ${page<=1?'disabled':''} data-pg="${page-1}">‹</button>`, prev = 0;
  nums.forEach(n => {
    if (n - prev > 1) html += '<span style="padding:0 6px;color:var(--muted)">…</span>';
    html += `<button class="${n===page?'on':''}" data-pg="${n}">${n}</button>`; prev = n;
  });
  return html + `<button ${page>=pages?'disabled':''} data-pg="${page+1}">›</button>`;
}

function renderLogs(){
  if(!$('#tbLogs')) return;
  const rows = state.incidents, total = state.logTotal, pages = Math.max(1, state.logPages);
  if($('#gCount')) $('#gCount').textContent = total.toLocaleString()+' รายการ';
  const tb=$('#tbLogs');
  if(!rows.length){
    const filtered = logParams().toString() !== '';
    tb.innerHTML=`<tr><td colspan="8"><div class="empty">${filtered ? 'ไม่พบเหตุการณ์ที่ตรงกับตัวกรอง' : 'ยังไม่มีเหตุการณ์ถูกบันทึก'}</div></td></tr>`;
    if($('#pager')) $('#pager').innerHTML='';
    return;
  }
  tb.innerHTML=rows.map(f=>`<tr class="click" data-dbid="${f.db_id}" data-inc="${f.id}">
    <td class="mono">#${f.db_id}</td><td class="mono">${dstr(f.t)} ${hhmmss(f.t)}</td><td class="mono">${esc(f.src)}</td>
    <td><strong>${esc(f.attack)}</strong></td><td>${esc(f.method)}</td><td class="mono">${f.score}</td><td>${riskTag(f.risk)}</td>
    <td><span class="more">ดูรายละเอียด</span></td></tr>`).join('');
  bindRows(tb);
  if($('#pager')){
    $('#pager').innerHTML = pagerHTML(state.page, pages) + `<span class="pager-info">หน้า ${state.page} / ${pages}</span>`;
    $$('#pager button[data-pg]').forEach(b=>b.onclick=()=>{ state.page=+b.dataset.pg; fetchIncidentsPage(); });
  }
}
if($('#tbLogs')){
  ['#gFrom','#gTo','#gType','#gRisk'].forEach(s=>{ if($(s)) $(s).oninput=()=>{ state.page=1; fetchIncidentsPage(); }; });
  if($('#gQ')) $('#gQ').oninput=()=>{ clearTimeout(logDebounce); logDebounce=setTimeout(()=>{ state.page=1; fetchIncidentsPage(); }, 300); };
}

function bindRows(tb){
  tb.querySelectorAll('[data-inc]').forEach(tr=>tr.onclick=()=>{
    const dbId = tr.dataset.dbid;
    if (dbId) {
      // นำทางไปหน้ารายละเอียดจริง (route แยกต่างหากแล้ว ไม่ใช่ view-switch แบบเดิม)
      location.href = `/incidents/${dbId}`;
    } else {
      toast('รายการนี้ยังไม่ถูกบันทึกลงฐานข้อมูล ยังไม่มีหน้ารายละเอียด');
    }
  });
}

/* ================= INCIDENT DETAIL (REAL API CALL) ================= */
function openDetailFromDB(dbId){
  fetch(`/api/incidents/${dbId}`)
    .then(res => res.json())
    .then(data => {
      const f = { ...mapIncident(data), recommendations: data.recommendations || [] };
      renderDetailScreen(f);
    })
    .catch(err => console.error("Error fetching detail:", err));
}

function renderDetailScreen(f){
  if($('#dTitle')) $('#dTitle').textContent=f.id+' · '+f.attack;
  if($('#dSub')) $('#dSub').textContent=`ตรวจพบเมื่อ ${dstr(f.t)} เวลา ${hhmmss(f.t)} · โมเดลประมวลผลใน ${f.proc} ms`;
  if($('#dTop')) $('#dTop').innerHTML=[
    ['ประเภทการโจมตี',f.attack],
    ['การจำแนก',resTag(f.result)],
    ['ระดับความเสี่ยง',`${riskTag(f.risk)} ${f.score}/100`],
    ['เวลาประมวลผลโมเดล',`${f.proc} ms`],
    ['วิธีตรวจจับ',f.method]
  ].map(([k,v])=>`<div class="dt-cell"><div class="k">${k}</div><div class="v">${v}</div></div>`).join('');

  if($('#dNet')) $('#dNet').innerHTML=[
    ['Source IP',f.src],['Destination IP',f.dst],['Protocol (จำลอง)','TCP'],
    ['เวลาประมวลผลโมเดล',`${f.proc} ms`],['ฐานข้อมูล','SQLite']
  ].map(([k,v])=>`<div><div class="k">${k}</div><div class="v">${v}</div></div>`).join('');

  const rfAct=f.method==='Random Forest', ifAct=f.method==='Isolation Forest';
  if($('#dPath')) $('#dPath').textContent=rfAct?'หยุดที่ชั้นที่ 1 — Random Forest':ifAct?'ผ่านชั้นที่ 1 → จับได้ที่ชั้นที่ 2':'ผ่านทั้งสองชั้น';
  if($('#dStage')) $('#dStage').innerHTML=`
    <div class="stg ${rfAct?'act':''}">
      <h4>ชั้นที่ 1 — Random Forest</h4><div class="sm">Supervised · Known Attacks</div>
      <div class="row"><span>ผลจำแนก</span><b>${rfAct?f.attack:'BENIGN'}</b></div>
      <div class="row"><span>สรุป</span><b>${rfAct?'พบการโจมตี':'ส่งต่อ'}</b></div>
    </div>
    <div class="stg ${ifAct?'act':''}">
      <h4>ชั้นที่ 2 — Isolation Forest</h4><div class="sm">Unsupervised · Anomaly Detection</div>
      <div class="row"><span>สรุป</span><b>${ifAct?'พบความผิดปกติ':rfAct?'ไม่ได้ตรวจ (พบแล้วที่ชั้นที่ 1)':'ปกติ'}</b></div>
    </div>
    <div class="stg sum">
      <h4>ผลสรุป</h4><div class="sm">Risk Assessment Engine</div>
      <div class="row"><span>คะแนนความเสี่ยง</span><b>${f.score}/100</b></div>
      <div class="row"><span>ระดับ</span><b>${f.risk}</b></div>
    </div>`;

  const recList = f.recommendations || [
    `คำแนะนำ: บล็อกไอพีต้นทาง ${f.src} บน Firewall ทันที`,
    "ตรวจสอบ Traffic Payload ผ่าน Wireshark"
  ];

  if($('#dRecs')){
    $('#dRecs').innerHTML=recList.map(text=>`<button class="rec"><div class="t">${text}</div></button>`).join('');
    $$('#dRecs .rec').forEach(b=>b.onclick=()=>toast('ทำตามคำแนะนำ: '+b.querySelector('.t').textContent));
  }

  // แสดงเฉพาะเวลาที่วัดได้จริงของเหตุการณ์นี้: เวลาประมวลผลของโมเดล (processing_time_ms) เทียบเป้าหมายขั้น Hybrid Detection 100 ms (750 ms คืองบรวมทั้ง 7 ขั้นตอน)
  // ระบบไม่ได้บันทึกเวลาแยกตามขั้นตอนต่อเหตุการณ์ (เดิมแสดงค่าที่แบ่งตามสัดส่วนคงที่ซึ่งไม่ใช่ค่าที่วัดได้) จึงไม่แสดง
  if($('#dBudget')){
    const totalProc = Number(f.proc) || 0;
    const target = 100;
    $('#dBudget').innerHTML = `<span class="${totalProc > target ? 'over' : ''}">เวลาประมวลผลโมเดล: ${totalProc.toFixed(1)} / ${target} ms</span>`
      + `<span>ไม่มีข้อมูลเวลาแยกตามขั้นตอนของเหตุการณ์นี้</span>`;
  }
  // ไม่ต้อง go('vDetail') แล้ว เพราะตอนนี้หน้านี้คือ incident_detail.html แยกเฉพาะอยู่แล้ว
}

/* ================= CHARTS ================= */
let charts=null;
// สีกราฟอ่านจากตัวแปรใน style.css จึงตรงกับการ์ดและตาราง และเปลี่ยนตามธีมสว่าง/มืด
function chartColors(){
  const css=getComputedStyle(document.documentElement), v=n=>css.getPropertyValue(n).trim();
  return {series:[v('--c-normal'),v('--c-known'),v('--c-unknown')], ink:v('--ink'), muted:v('--muted'), line:v('--line-2'), paper:v('--paper')};
}
document.addEventListener('themechange',()=>{
  if(!charts) return;
  const c=chartColors(), {line,pie}=charts;
  line.data.datasets.forEach((d,i)=>{ d.borderColor=d.backgroundColor=c.series[i]; });
  Object.assign(pie.data.datasets[0],{backgroundColor:c.series,borderColor:c.paper});
  [line,pie].forEach(ch=>{ ch.options.plugins.legend.labels.color=c.ink; });
  line.options.scales.x.ticks.color=line.options.scales.y.ticks.color=c.muted;
  line.options.scales.y.grid.color=c.line;
  line.update('none'); pie.update('none');
});
function initCharts(){
  if(!$('#chLine') || !$('#chPie')) return;
  const c=chartColors();
  const line=new Chart($('#chLine'),{
    type:'line',
    data:{labels:[],datasets:[
      {label:'Normal',data:[],borderColor:c.series[0],backgroundColor:c.series[0],cubicInterpolationMode:'monotone',borderWidth:2,pointRadius:0},
      {label:'Known Attack',data:[],borderColor:c.series[1],backgroundColor:c.series[1],cubicInterpolationMode:'monotone',borderWidth:2,pointRadius:0},
      {label:'Unknown Attack',data:[],borderColor:c.series[2],backgroundColor:c.series[2],cubicInterpolationMode:'monotone',borderWidth:2,pointRadius:0}]},
    options:{responsive:true,maintainAspectRatio:false,animation:{duration:280},interaction:{mode:'index',intersect:false},
      plugins:{legend:{position:'bottom',labels:{boxWidth:8,boxHeight:8,usePointStyle:true,pointStyle:'circle',color:c.ink,font:{family:'Kanit',size:13}}}},
      scales:{x:{grid:{display:false},ticks:{maxRotation:0,autoSkipPadding:16,font:{family:'IBM Plex Mono',size:11},color:c.muted}},
              y:{beginAtZero:true,border:{display:false},grid:{color:c.line},ticks:{precision:0,font:{family:'IBM Plex Mono',size:11},color:c.muted}}}}
  });
  const pie=new Chart($('#chPie'),{
    type:'doughnut',
    data:{labels:['Normal','Known Attack','Unknown Attack'],
      datasets:[{data:[0,0,0],backgroundColor:c.series,borderColor:c.paper,borderWidth:2}]},
    options:{responsive:true,maintainAspectRatio:false,cutout:'68%',animation:{duration:300},
      plugins:{legend:{position:'bottom',labels:{boxWidth:10,boxHeight:10,usePointStyle:true,pointStyle:'circle',color:c.ink,font:{family:'Kanit',size:13}}}}}
  });
  charts={line,pie};
  // กราฟวาดบน canvas จึงไม่เปลี่ยนฟอนต์เองเมื่อฟอนต์โหลดเสร็จทีหลัง ต้องสั่งวาดใหม่
  Promise.all([document.fonts.load('13px Kanit'),document.fonts.load("11px 'IBM Plex Mono'")])
    .then(()=>{ line.update('none'); pie.update('none'); }).catch(()=>{});
}

function tick(){
  const s=state.series;
  s.label.push(hhmmss(new Date())); s.n.push(state.tickN); s.k.push(state.tickK); s.u.push(state.tickU);
  state.rate=(state.tickN+state.tickK+state.tickU)/3;
  const keep=+($('#selWin')?.value||60)/3;
  while(s.label.length>keep){s.label.shift();s.n.shift();s.k.shift();s.u.shift();}
  state.tickN=state.tickK=state.tickU=0;
  if(charts){
    charts.line.data.labels=s.label;
    charts.line.data.datasets[0].data=s.n;
    charts.line.data.datasets[1].data=s.k;
    charts.line.data.datasets[2].data=s.u;
    charts.line.update();
    // สัดส่วนวงกลม (pie) มาจาก /api/stats แทน (ดู fetchStats()) เพราะต้องการค่าสะสม
    // จริงทั้งหมด ไม่ใช่แค่ช่วงเวลาที่ผ่านมาเหมือนกราฟเส้น
  }
  renderKpi();
}

/* ================= EXPORT CSV FROM FLASK API ================= */
function exportCsvFromAPI(){
  const qs = $('#tbLogs') ? logParams().toString() : '';
  window.location.href = '/api/incidents/export/csv' + (qs ? '?' + qs : '');
  toast(qs ? 'กำลังดาวน์โหลด CSV ตามตัวกรองปัจจุบัน...' : 'กำลังดาวน์โหลดรายงาน CSV จากฐานข้อมูล SQLite...');
}
if($('#btnCsv')) $('#btnCsv').onclick = exportCsvFromAPI;   // หน้า Logs
if($('#btnCsv2')) $('#btnCsv2').onclick = exportCsvFromAPI; // หน้า Settings
if($('#btnPdf')) $('#btnPdf').onclick = () => window.print();

/* ================= PAGE-SPECIFIC INITIALIZATION ================= */
// แต่ละหน้าตอนนี้เป็นคนละ page load กัน เช็คจาก element เฉพาะของหน้านั้นๆ ว่าต้อง
// เริ่มทำอะไรบ้าง แทนการรันทุกอย่างรวดเดียวเหมือนตอนเป็น SPA

// หน้า Logs: ตั้งค่าเริ่มต้นของ date filter + โหลดข้อมูลจาก DB ครั้งแรก
if ($('#tbLogs')) {
  fetchLogsFromDB();   // ช่วงวันที่เว้นว่างไว้ = แสดงทุกรายการ ผู้ใช้เลือกช่วงเองได้
}

// Settings: toggle switch แบบ visual เฉยๆ (ยังไม่บันทึกค่าจริงลง backend)
$$('[data-sw]').forEach(b=>b.onclick=()=>{
  b.classList.toggle('on');
  toast(b.classList.contains('on') ? 'เปิดใช้งานแล้ว' : 'ปิดใช้งานแล้ว');
});

// Settings: ล้างบันทึกเหตุการณ์ที่เก่ากว่า 90 วัน (ยิง DELETE จริงที่ backend)
if ($('#btnPurge')) {
  $('#btnPurge').onclick = () => {
    if (!confirm('ยืนยันการลบบันทึกเหตุการณ์ที่เก่ากว่า 90 วัน? การกระทำนี้ย้อนกลับไม่ได้')) return;
    fetch('/api/incidents/purge', { method: 'POST' })
      .then(res => res.json())
      .then(r => {
        if (r.error) { toast('เกิดข้อผิดพลาด: ' + r.error); return; }
        toast(`ลบข้อมูลเก่าแล้ว ${r.deleted} รายการ`);
        fetchStats();
      })
      .catch(() => toast('เกิดข้อผิดพลาดขณะล้างข้อมูล'));
  };
}

// Train: เริ่มฝึกโมเดลจริง (subprocess ฝั่ง backend) + poll สถานะทุก 3 วินาที
let trainPollT = null;
function pollTrainStatus(){
  fetch('/api/train/status')
    .then(res => res.json())
    .then(s => {
      if ($('#trainLog') && s.log && s.log.length) {
        $('#trainLog').textContent = s.log[s.log.length - 1];
      }
      if (s.status === 'done') {
        clearInterval(trainPollT);
        if ($('#btnTrain')) { $('#btnTrain').disabled = false; $('#btnTrain').textContent = 'เริ่มฝึกโมเดล'; }
        toast('ฝึกโมเดลเสร็จสมบูรณ์ โมเดลใหม่พร้อมใช้งานแล้ว');
      } else if (s.status === 'error') {
        clearInterval(trainPollT);
        if ($('#btnTrain')) { $('#btnTrain').disabled = false; $('#btnTrain').textContent = 'เริ่มฝึกโมเดล'; }
        toast('ฝึกโมเดลล้มเหลว ดูรายละเอียดที่ข้อความด้านล่างปุ่ม');
      }
    })
    .catch(() => {});
}
if ($('#btnTrain')) {
  $('#btnTrain').onclick = () => {
    fetch('/api/train/start', { method: 'POST' })
      .then(res => res.json())
      .then(r => {
        if (r.error) { toast(r.error); return; }
        $('#btnTrain').disabled = true;
        $('#btnTrain').textContent = 'กำลังฝึกโมเดล...';
        if ($('#trainLog')) $('#trainLog').textContent = 'เริ่มฝึกโมเดลแล้ว กำลังประมวลผล (อาจใช้เวลาหลายนาที ห้ามปิดหน้านี้)...';
        clearInterval(trainPollT);
        trainPollT = setInterval(pollTrainStatus, 3000);
      })
      .catch(() => toast('เริ่มฝึกโมเดลไม่สำเร็จ'));
  };
  // เผื่อ refresh หน้าขณะมีการฝึกค้างอยู่ ให้ต่อ polling ทันทีแทนที่จะรอกดปุ่มใหม่
  fetch('/api/train/status').then(res => res.json()).then(s => {
    if (s.status === 'running') {
      $('#btnTrain').disabled = true;
      $('#btnTrain').textContent = 'กำลังฝึกโมเดล...';
      trainPollT = setInterval(pollTrainStatus, 3000);
    }
  }).catch(() => {});
}

// หน้า Notifications: เคลียร์จุดแดงที่กระดิ่ง + ดึงประวัติแจ้งเตือนจริงจาก DB
if ($('#tbNoti')) {
  if($('#bellDot')) $('#bellDot').classList.remove('on');
  fetchNotifications();
}

// หน้า Incident Detail: อ่าน incident id ที่ฝังมาจาก Flask (data-incident-id) แล้วโหลดรายละเอียดอัตโนมัติ
if ($('#vDetail')) {
  const incId = $('#vDetail').dataset.incidentId;
  if (incId) openDetailFromDB(incId);
}

// ทุกหน้าในแอป: ดึงตัวเลขสะสมจาก server ทันทีที่โหลดหน้า (ไม่ต้องรอ engine เริ่ม)
// แล้วรีเฟรชทุก 5 วินาที เผื่อมีทราฟฟิกใหม่จากแท็บ/เครื่องอื่นที่เปิดพร้อมกัน
if ($('#app')) {
  fetchStats();
  setInterval(fetchStats, 5000);
}

// หน้า Dashboard และ Live Monitoring: เริ่ม engine จำลองทราฟฟิกต่อเนื่อง
if ($('#chLine') || $('#tbLive')) {
  startEngine();
} else if ($('#app')) {
  // หน้าอื่นๆ ในแอป (Logs/Notifications/Settings/Train/Profile) ยังโชว์นาฬิกาที่ topbar ได้
  // โดยไม่ต้องเปิด loop จำลองทราฟฟิกใหม่ทุกครั้งที่เข้าหน้า ปุ่มและไฟสถานะจึงต้องบอกว่ายังไม่ได้รับ
  if($('#btnFeed')) $('#btnFeed').textContent='เริ่มรับทราฟฟิก';
  if($('#ledConn')) $('#ledConn').classList.add('red');
  if($('#clock')) setInterval(()=>{ if($('#clock')) $('#clock').textContent=hhmmss(new Date()); },1000);
  if($('#clock')) $('#clock').textContent=hhmmss(new Date());
}

/* ================= PROFILE & SETTINGS API ================= */
// อัปเดตโปรไฟล์
if ($('#btnSaveProfile')) {
  $('#btnSaveProfile').onclick = () => {
    const username = $('#pfUsername').value.trim();
    const email = $('#pfEmail').value.trim();
    
    fetch('/api/profile/update', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ username, email })
    })
    .then(res => res.json())
    .then(data => {
      if (data.success) {
        toast('✅ ' + data.message);
        // อัปเดตตัวอักษรย่อที่มุมขวาบน
        if ($('.avatar')) $('.avatar').textContent = username.substring(0, 2).toUpperCase();
      } else {
        toast('❌ ' + data.error);
      }
    })
    .catch(() => toast('❌ เกิดข้อผิดพลาดในการเชื่อมต่อ'));
  };
}

// เปลี่ยนรหัสผ่าน
if ($('#btnChangePassword')) {
  $('#btnChangePassword').onclick = () => {
    const old_password = $('#pfOldPass').value;
    const new_password = $('#pfNewPass').value;
    const confirm_password = $('#pfConfirmPass').value;

    if (new_password !== confirm_password) {
      toast('❌ รหัสผ่านใหม่และการยืนยันไม่ตรงกัน');
      return;
    }

    fetch('/api/profile/change-password', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ old_password, new_password })
    })
    .then(res => res.json())
    .then(data => {
      if (data.success) {
        toast('✅ ' + data.message);
        $('#pfOldPass').value = '';
        $('#pfNewPass').value = '';
        $('#pfConfirmPass').value = '';
      } else {
        toast('❌ ' + data.error);
      }
    })
    .catch(() => toast('❌ เกิดข้อผิดพลาดในการเชื่อมต่อ'));
  };
}

/* ===== SYSTEM INFO: ข้อมูลจริงของระบบ (ฝึกล่าสุด, ผล Test, contamination, สถานะการแจ้งเตือน) จาก /api/system/info ===== */
function getSavedSpeed(){ try { return localStorage.getItem('nids_speed'); } catch(e) { return null; } }
function saveSpeed(v){ try { localStorage.setItem('nids_speed', v); } catch(e) {} }
(function initSpeedSelect(){
  const sel = $('#setSpeed'); if (!sel) return;
  const saved = getSavedSpeed();
  if (saved && [...sel.options].some(o => o.value === saved)) sel.value = saved;
  sel.addEventListener('change', () => saveSpeed(sel.value));
})();

const pctText = v => (typeof v === 'number' && isFinite(v)) ? (v * 100).toFixed(2) + '%' : '—';
function setText(sel, text){ const el = $(sel); if (el) el.textContent = text; }
function setBadge(sel, text, cls){ const el = $(sel); if (!el) return; el.textContent = text; el.className = 'tag ' + cls; }

function applySystemInfo(info){
  const when = info.trained_at ? new Date(info.trained_at) : null;
  const whenTxt = (when && !isNaN(when)) ? `${dstr(when)} ${pad(when.getHours())}:${pad(when.getMinutes())}` : null;
  setText('#sideTrained', whenTxt ? `ฝึกล่าสุด ${whenTxt}` : 'ยังไม่พบไฟล์โมเดล');
  setText('#setTrained', whenTxt || '—');
  setText('#setDb', info.db_name || '—');

  const n = info.notifications || {};
  setBadge('#stLine', n.line ? 'เปิดใช้งานอยู่' : 'ยังไม่ได้ตั้งค่า', n.line ? 't-lo' : 't-md');
  setBadge('#stEmail', n.email ? 'เปิดใช้งานอยู่' : 'ยังไม่ได้ตั้งค่า', n.email ? 't-lo' : 't-md');
  const every = s => s >= 60 && s % 60 === 0 ? `${s / 60} นาที` : `${s} วินาที`;
  const un = n.unknown;
  if (n.digest) {
    const high = n.digest.enabled ? `สรุปเหตุการณ์ High ทุก ${every(n.digest.interval_sec)}` : 'ส่งเหตุการณ์ High ทีละรายการ';
    const unk = un && un.interval_sec > 0 ? ` และสรุป Unknown ระดับ Medium แยกอีกฉบับทุก ${every(un.interval_sec)}` : '';
    setText('#stEmailDesc', `${high}${unk} (ส่งเฉพาะช่วงที่มีเหตุการณ์) ไปยังผู้รับที่ตั้งไว้ในไฟล์ .env (EMAIL_TO)`);
  }
  const ll = n.line_limits, el = n.email_limits;
  if (ll && el) {
    const dg = n.digest;
    const perType = s => s > 0 ? `1 ข้อความ/${s} วินาที ต่อประเภทโจมตี` : 'ไม่จำกัดความถี่';
    const cap = ll.max_per_day > 0 ? `สูงสุด ${ll.max_per_day}/วัน (วันนี้ส่งแล้ว ${ll.sent_today})` : 'ไม่จำกัดต่อวัน';
    const unkLimit = un ? (un.interval_sec > 0 ? `\nอีเมล Unknown (Medium): ทุก ${every(un.interval_sec)} · รอส่ง ${un.pending_events} เหตุการณ์` : '\nUnknown (Medium): ปิดการแจ้งเตือน') : '';
    if (dg && dg.enabled) {
      const rep = dg.line_repeat_sec > 0 ? `ชนิดใหม่ภายใน ${every(dg.interval_sec)} · ชนิดเดิมซ้ำทุก ${every(dg.line_repeat_sec)}` : `ทุก ${every(dg.interval_sec)}`;
      setText('#stLimits', `LINE: ${rep}\n${cap} · ข้ามไป ${ll.suppressed}\nอีเมล High: ทุก ${every(dg.interval_sec)} · รอส่ง ${dg.pending_events} เหตุการณ์${unkLimit}`);
    } else {
      setText('#stLimits', `LINE: ${perType(ll.cooldown_sec)} · ${cap} · ข้ามไป ${ll.suppressed}\nอีเมล: ${perType(el.cooldown_sec).replace('ข้อความ', 'ฉบับ')} · ข้ามไป ${el.suppressed}${unkLimit}`);
    }
  }
  const lineIn = $('#pfLineId'); if (lineIn) lineIn.value = n.line_user_masked || 'ยังไม่ได้ตั้งค่า';

  const c = info.contamination;
  const contTxt = (c && c.value != null) ? String(c.value) : '—';
  setText('#setContVal', contTxt); setText('#trCont', contTxt);
  setText('#trBudget', (c && c.fpr_budget != null) ? (c.fpr_budget * 100).toFixed(2) + '%' : '—');

  const t = info.training || {};
  setText('#trTopK', t.top_k ? `Top-${t.top_k}` : '—');
  setText('#trSmote', t.smote_target ? `เป้า ${Number(t.smote_target).toLocaleString('en-US')} ต่อคลาส` : '—');
  setText('#trRf', t.rf_trees ? `${t.rf_trees} ต้นไม้` : '—');
  setText('#trRows', info.replay_rows ? Number(info.replay_rows).toLocaleString('en-US') : '—');
  setText('#trainTag', info.model_tag || 'ยังไม่ได้ลงทะเบียนโมเดล');

  const m = info.metrics, u = info.unknown_detection;
  $$('[data-m]').forEach(el => {
    const [model, key] = el.dataset.m.split('|');
    el.textContent = pctText(m && m[model] ? m[model][key] : null);
  });
  $$('[data-u]').forEach(el => { el.textContent = pctText(u ? u[el.dataset.u] : null); });
  // ROC-AUC / PR-AUC จาก models/extra_metrics.json (แสดงเป็นทศนิยม 4 ตำแหน่ง ไม่ใช่เปอร์เซ็นต์)
  const xm = info.extra_metrics;
  $$('[data-a]').forEach(el => {
    const [model, key] = el.dataset.a.split('|');
    const v = xm && xm[model] ? xm[model][key] : null;
    el.textContent = (typeof v === 'number' && isFinite(v)) ? v.toFixed(4) : '—';
  });
  setText('#trLoaoN', u ? String(u.n_classes) : '—');
  if (!m && $('#trMetricNote')) {
    setText('#trMetricNote', 'ยังไม่พบ models/test_metrics.json — รัน main_train.py ก่อน');
    $('#trMetricNote').closest('details').open = true;
  }
}
fetch('/api/system/info').then(r => r.ok ? r.json() : null).then(info => { if (info) applySystemInfo(info); }).catch(() => {});

/* Verification uses the same strict SSH and HTTPS checks as normal connections. */
(function () {
  'use strict';
  const {api,qs} = BM;
  const layout = `
    <section class="card setup-card">
      <ol class="setup-steps"><li>1　准备相机</li><li>2　验证连接</li><li>3　开始看护</li></ol>
      <div id="setupError" role="alert" hidden></div>
      <div id="prepare">
        <h2>先把相机和电脑连到同一局域网</h2>
        <section class="ws-summary" id="qrPanel" hidden>
          <strong>扫码配对 · CAM 0.3.12 起</strong>
          <p>在相机「设备设置」点「扫码配对电脑」。用电脑摄像头对准屏幕，或选一张配对码照片。仅在本机识别，二维码一次有效，息屏即失效。</p>
          <div class="workspace-line">
            <button class="btn primary" id="qrCamera">打开摄像头扫码</button>
            <button class="btn ghost small" id="qrPhoto">从图片识别</button>
            <input type="file" id="qrFile" hidden accept="image/png,image/jpeg,image/webp">
          </div>
          <video hidden muted playsinline id="qrVideo" width="320"></video>
          <p role="status" id="qrNote"></p>
        </section>
        <div class="ws-summary"><strong id="setupCheck">正在检查本机环境…</strong><p id="setupDetail"></p></div>
        <p class="ws-muted">已配对可直接选择相机。旧版相机需要预先配置 SSH 密钥并核对主机身份。</p>
        <div class="workspace-line"><button class="btn primary" id="setupNext" disabled>选择相机</button>
          <button class="btn ghost small" id="setupRecheck">重新检查</button></div>
      </div>
      <div id="verify" hidden>
        <h2>找到你的松果 CAM</h2>
        <fieldset class="ws-address" id="setupModes"><legend>查找方式</legend>
          <label><input type="radio" name="setupMode" id="setupAuto"> 自动查找</label>
          <label><input type="radio" name="setupMode" id="setupManual"> 指定 IP</label>
          <div class="workspace-line" id="setupIpLine">
            <label>相机的局域网 IPv4 地址<input id="setupIp" inputmode="decimal" autocomplete="off" maxlength="15"></label>
          </div>
        </fieldset>
        <label id="adminMode" hidden><input type="checkbox" id="adminCheck"> 使用已有 SSH 管理权限重新验证，成功后替换本机扫码凭据</label>
        <p class="ws-muted" id="setupHint"></p>
        <div class="ws-summary"><strong>验证通过才会保存</strong>
          <p id="setupVerifyInfo">核对 SSH 身份、相机证书、访问权限和看护状态。连接成功将清理原连接的临时缓存，保留相机录像和看护框。</p></div>
        <div class="workspace-line"><button id="setupTest" class="btn primary">验证并连接</button>
          <button id="setupBack" class="btn ghost small">上一步</button></div>
      </div>
      <div id="finish" hidden>
        <h2 id="setupResult"></h2><p class="ws-muted" id="setupVersion"></p>
        <div class="ws-summary"><strong>开始看护前</strong><p>在设备管理中核对看护框，再到记录页确认宝宝档案。连接引导不会开启实景、听音、哭声提示、录像或云端服务。</p></div>
        <a class="ws-row" href="#/device">核对看护框与设备开关 <span>设备管理 ›</span></a>
        <a class="ws-row" href="#/care">确认宝宝档案 <span>记录 ›</span></a>
        <div class="workspace-line"><a id="setupWatch" class="btn primary" href="#/nursery">进入看护台</a></div>
      </div>
      <div class="workspace-line"><a class="link" href="#/system">系统设置 ›</a>
        <a class="link spacer" href="#/nursery" id="setupSkip">稍后设置 ›</a></div>
    </section>`;
  function render(view) {
    view.innerHTML = layout;
    const get = id => qs('#'+id,view);
    let state, closed=false, busy=false, timer;
    const field=get('setupIp'), manual=get('setupManual');
    const video=get('qrVideo'), note=get('qrNote'), file=get('qrFile');
    let scan=0, scanTimer, scanning=false;
    function stopScan() {
      scan++; clearTimeout(scanTimer); scanning=false;
      video.srcObject?.getTracks().forEach(track=>track.stop());
      video.srcObject=null; video.hidden=true;
      get('qrCamera').textContent='打开摄像头扫码';
      note.textContent='';
    }
    function decode(source,w,h) {
      const canvas=document.createElement('canvas'), ratio=Math.min(1,1280/Math.max(w,h));
      canvas.width=Math.round(w*ratio); canvas.height=Math.round(h*ratio);
      const ctx=canvas.getContext('2d',{willReadFrequently:true});
      ctx.drawImage(source,0,0,canvas.width,canvas.height);
      const {data,width,height}=ctx.getImageData(0,0,canvas.width,canvas.height);
      return jsQR(data,width,height,{inversionAttempts:'dontInvert'})?.data;
    }
    async function connectCode(code) {
      stopScan();
      if (!/^BM1\|[\d.]{7,15}\|[\d.]{7,15}\|[a-f0-9]{64}\|[\w-]{32}$/.test(code||'')) {
        error('没有找到松果 CAM 配对码，请将完整二维码放在画面中央。');return;
      }
      if (busy || closed || !confirm('配对 '+code.split('|')[1]+' 并切换到这台相机？凭据将加密保存在当前 Windows 账户下。')) return;
      busy=true; controls(); error(); note.textContent='正在核对相机证书和看护服务…';
      try {
        const result=await api('/api/setup',{code,expected:state.address.ip,epoch:state.epoch,confirm:true},{timeout:30000});
        if (!closed) {step(1);ready(result);}
      } catch(e) { busy=false;if(!closed){ controls();error(e.message); } }
      finally {note.textContent='';}
    }
    get('qrPhoto').onclick=()=>{stopScan();file.click();};
    file.onchange=async()=>{
      const f=file.files[0], id=scan;file.value='';
      if (!f) return;
      try {
        if (f.size>16000000 || !/^image\/(jpeg|png|webp)$/.test(f.type)) throw Error();
        const pic=await createImageBitmap(f);
        try { if(id===scan) connectCode(decode(pic,pic.width,pic.height)); }
        finally {pic.close();}
      } catch(e) {error('请选择 16 MB 以内的清晰 JPG、PNG 或 WebP 图片。');}
    };
    get('qrCamera').onclick=async()=>{
      if (scanning) return stopScan();
      stopScan(); error(); scanning=true;
      const id=scan;
      get('qrCamera').textContent='停止扫码';
      try {
        const stream=await navigator.mediaDevices.getUserMedia({video:{facingMode:'environment'},audio:false});
        if (id!==scan) return stream.getTracks().forEach(t=>t.stop());
        video.srcObject=stream; video.hidden=false; await video.play();
        const until=performance.now()+90000;
        const read=()=>{
          if (id!==scan) return;
          if (performance.now()>until) {stopScan();error('扫码超时，请重新打开相机上的配对码。');return;}
          try {
            const code=video.readyState>=2 && decode(video,video.videoWidth,video.videoHeight);
            if(code) return connectCode(code);
          } catch(e) {stopScan();error('无法读取画面，请改用配对码图片。');return;}
          scanTimer=setTimeout(read,240);
        };
        read();
      } catch(e) {if (id===scan){stopScan();error('摄像头不可用或未授权，可选择配对码照片。');}}
    };
    const hide=()=>{if(document.hidden || BM.parked()) stopScan();};
    document.addEventListener('visibilitychange',hide);
    document.addEventListener('desktopvisibility',hide);
    function error(msg='') {
      get('setupError').hidden=!msg;
      get('setupError').textContent=msg;
    }
    function step(n) {
      stopScan();
      error();
      ['prepare','verify','finish'].forEach((id,i)=>{
        get(id).hidden=i!==n;
        const mark=view.querySelectorAll('.setup-steps li')[i];
        if (i===n) mark.setAttribute('aria-current','step');
        else mark.removeAttribute('aria-current');
      });
      get('setupSkip').hidden=n===2;
    }
    function controls() {
      const a=state?.address;
      get('setupIpLine').hidden=!manual.checked;
      get('setupModes').disabled=busy;
      get('setupRecheck').disabled=get('setupBack').disabled=busy;
      get('qrPanel').hidden=!a || state.demo || a.override || !!a.warning;
      get('qrCamera').disabled=get('qrPhoto').disabled=busy;
      get('adminMode').hidden=!(a?.qr && a.ssh);
      get('adminCheck').disabled=busy;
      get('setupNext').disabled=busy || !a || !(a.ssh || a.qr) || !!a.warning || (a.override && !state.online);
      get('setupTest').disabled=busy || (manual.checked && !field.value.trim());
      get('setupTest').textContent=busy?'正在校验…':state?.demo?'模拟验证并连接':'验证并连接';
      get('setupHint').textContent=manual.checked?'只需 IP，无需端口或网址。':
        '使用电脑上已有的相机局域网名称或配对地址。首次连接没有配置时，请选择指定 IP。';
    }
    function finish(data) {
      step(2);
      get('setupResult').textContent=data.demo?'演示连接成功':'松果 CAM 已通过校验';
      get('setupVersion').textContent=(data.demo?'演示相机':data.host)+' · 相机应用 '+data.camera+
        (data.demo?' · 设置仅在本次演示中有效':' · 已核对看护服务');
    }
    function ready(result, retries=24) {
      if (closed) return;
      if (result.online) {
        busy=false;
        controls();
        finish(result);
        return;
      }
      if (!result.connecting || !retries) {
        busy=false;
        step(0);
        get('setupCheck').textContent='已保存地址，尚未收到最新状态';
        get('setupDetail').textContent=result.error || '请稍后重新检查连接。';
        state=result;
        field.value=result.address.ip;
        controls();
        return;
      }
      get('setupTest').textContent='校验通过，正在同步…';
      timer=setTimeout(async()=>{
        try {
          const fresh=await api('/api/system');
          if (fresh.epoch!==result.epoch) throw Error('相机连接已更换，请重新检查。');
          ready(fresh,retries-1);
        } catch (e) {
          if (!closed) {busy=false; controls(); step(0); error(e.message);}
        }
      },500);
    }
    async function check() {
      stopScan();
      busy=true; error(); controls();
      try {
        const data=await api('/api/system');
        if (closed) return;
        state=data;
        get('adminCheck').checked=false;
        const a=data.address;
        field.value=a.ip;
        manual.checked=!!a.ip || a.first;
        get('setupAuto').checked=!manual.checked;
        get('setupCheck').textContent=data.demo?'演示模式 · 不访问真实相机':
          a.qr?'已扫码配对':!a.ssh?'旧版连接缺少 OpenSSH 客户端':data.online?'已连接 · '+data.host:'已找到 OpenSSH 客户端';
        get('setupDetail').textContent=a.warning || (a.override?'地址由 BABYMIND_CAM_IP 管理。'+(data.online?'':'请先检查该地址并等待连接。'):
          data.demo?'所有设置都只在本次演示中生效。':a.ssh || a.qr?'下一步将核对相机身份和看护服务。':'新版相机可直接扫码，无需安装 OpenSSH。');
        if(a.qr) get('setupVerifyInfo').textContent='使用本机加密保存的配对凭据，核对相机证书与看护状态。';
        get('setupNext').textContent=a.override?'使用当前连接':'选择相机';
        if (data.demo) get('setupVerifyInfo').textContent='模拟校验地址，不改变实际相机配置。';
      } catch (e) { state=null; if (!closed) error(e.message); }
      finally { busy=false; if (!closed) controls(); }
    }
    get('setupModes').oninput=controls;
    get('setupRecheck').onclick=check;
    get('setupNext').onclick=()=>state.address.override?finish(state):step(1);
    get('setupBack').onclick=()=>{step(0);check();};
    get('setupTest').onclick=async()=>{
      if (busy) return;
      const ip=manual.checked?field.value.trim():'';
      if (manual.checked && !ip) return;
      if (!state.demo && !confirm('验证通过后保存连接设置并切换相机，继续吗？')) return;
      busy=true; error(); controls();
      try {
        const result=await api('/api/setup',{ip,expected:state.address.ip,epoch:state.epoch,confirm:true,...(get('adminCheck').checked?{admin:true}:{})},{timeout:30000});
        ready(result);
      } catch (e) {
        busy=false;
        if (!closed) controls();
        if (!closed) error(e.message+(e.code==='stale'?' 请返回上一步重新检查。':''));
      }
    };
    step(0); check();
    return ()=>{closed=true;stopScan();clearTimeout(timer);
      document.removeEventListener('visibilitychange',hide);
      document.removeEventListener('desktopvisibility',hide);};
  }
  BM.pages['/setup']={render};
})();

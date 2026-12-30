/* App settings never start media or make external requests for capability checks. */
(function () {
  'use strict';
  const {api,el,clear,qs,toast} = BM;
  const layout = `
    <div class="workspace-line card">
      <div><h2 id="systemName">松果看护</h2><p class="ws-muted" id="systemAbout"></p></div>
      <button type="button" class="btn ghost small spacer" id="systemRefresh">重新检查</button>
    </div>
    <div id="systemNotice" role="status" hidden></div>
    <div class="workspace-grid">
      <article class="card">
        <div class="card-head"><h2>相机连接</h2><a class="link spacer" href="#/setup">连接引导 ›</a><span id="sysStatus" class="pill"></span></div>
        <div class="ws-summary"><strong id="sysHost">读取中…</strong><p id="sysInfo"></p></div>
        <div class="workspace-line">
          <button class="btn small" id="reconnect" disabled>重新连接</button>
          <a class="link spacer" href="#/device">管理看护框与录像 ›</a>
        </div>
        <hr>
        <fieldset class="ws-address" disabled>
          <legend>连接已配对的松果 CAM</legend>
          <label><input type="radio" name="addressMode" value="auto" id="useAuto"> 自动查找</label>
          <label><input type="radio" name="addressMode" value="manual" id="useManual"> 指定 IP</label>
          <label id="ipLine" hidden>相机当前的局域网 IPv4 地址
            <input id="cameraIp" type="text" inputmode="decimal" autocomplete="off" maxlength="15" placeholder="从相机的设备设置中查看">
          </label>
        </fieldset>
        <p class="ws-muted" id="addressHint"></p>
        <button id="saveAddress" class="btn primary small" disabled>保存并重新连接</button>
        <details class="ws-help">
          <summary>连接不上怎么办？</summary>
          <p>确认相机和电脑连接同一局域网，相机正在运行宝宝看护。若地址变化，输入设备上显示的新 IP，保留已有的配对身份。</p>
          <p>首次连接可在连接引导里扫码配对。手动修改地址会保留原相机的配对身份。</p>
        </details>
      </article>
      <div class="ws-stack">
        <article class="card">
          <div class="card-head"><h2>看护连接</h2><span class="pill spacer" id="linkRecoveries"></span></div>
          <div id="watchStats"></div>
          <p class="ws-muted" id="linkNote"></p>
        </article>
        <article class="card">
          <div class="card-head"><h2>功能检查</h2><a class="link spacer" href="#/ai">AI 与隐私 ›</a></div>
          <div id="readiness"></div>
          <p class="ws-muted">检查本机配置和相机版本，不发起云端请求，不开启摄像头预览或麦克风。</p>
        </article>
        <article class="card">
          <div class="card-head"><h2>本次会话</h2><button class="btn small ghost spacer" disabled id="clearClips">清理缓存</button></div>
          <strong id="cacheCount">正在读取…</strong>
          <p class="ws-muted">清理暂存的录像和解读会停止当前检索与解读。原始录像、照护记录、提醒和密钥均保留。</p>
        </article>
        <article class="card">
          <div class="card-head"><h2>在线升级</h2><span class="pill spacer">签名校验</span></div>
          <p class="ws-muted">仅在点击检查时访问更新源。相机升级需要管理电脑的 SSH 配对，会短暂中断看护。</p>
          <label class="update-source">版本清单地址
            <input type="url" id="updateUrl" placeholder="https://…/latest.json" autocomplete="off" maxlength="512">
          </label>
          <div class="workspace-line">
            <button class="btn primary small" id="checkOnline" disabled>检查更新</button>
            <button class="btn small ghost" id="clearSource" disabled>清除地址</button>
          </div>
          <p class="ws-muted" role="status" id="updateNote">正在读取更新设置…</p>
          <div id="updateItems"></div>
        </article>
        <article class="card">
          <div class="card-head"><h2>电脑端版本管理</h2><span class="pill spacer">离线检查</span></div>
          <p class="ws-muted">选择可信来源的 .release.json 版本说明，可同时选中对应的 Setup.exe 核对文件。文件只在浏览器内读取。</p>
          <div class="workspace-line">
            <button class="btn small" id="checkRelease" disabled>选择版本文件</button>
            <input id="releaseFiles" type="file" multiple accept=".json,.exe" hidden>
          </div>
          <p class="ws-muted" role="status" id="releaseInfo"></p>
          <p class="ws-muted">双击新版安装包进行升级。要回退，请重新打开安装包，选择已安装的旧版。便携版可直接打开原目录。</p>
        </article>
      </div>
    </div>`;

  function render(view) {
    view.innerHTML = layout;
    const get = id => qs('#'+id,view);
    const auto = get('useAuto'), manual = get('useManual'), field = get('cameraIp');
    let state, closed = false, busy = false, timer, dirty = false;
    function notice(msg) {
      get('systemNotice').hidden = !msg;
      get('systemNotice').textContent = msg || '';
    }
    function controls() {
      const address = state?.address;
      const locked = !address || !!address.warning || address.override || busy;
      qs('.ws-address',view).disabled = locked;
      get('ipLine').hidden = !manual.checked;
      get('saveAddress').disabled = locked || (manual.checked && !field.value.trim()) ||
        address.ip === (manual.checked ? field.value.trim() : '');
      get('reconnect').disabled = !state || busy || state.connecting;
      get('clearClips').disabled = !state || busy;
      get('systemRefresh').disabled = busy;
      get('checkRelease').disabled = !state;
    }
    function paint(data) {
      state = data;
      const address = data.address;
      get('systemName').textContent = '松果看护 · 电脑端 '+data.version;
      get('systemAbout').textContent = data.demo ? '演示模式 · 仅模拟连接设置，退出后还原' :
        '本机服务 · '+(data.desktop ? '独立窗口与托盘' : '网页或独立窗口');
      get('sysStatus').className = 'pill spacer '+(data.online?'good':'warn');
      get('sysStatus').textContent = data.online ? '已连接' : data.connecting ? '正在连接' : '离线';
      get('sysHost').textContent = data.demo ? '演示相机' : data.host || '松果 CAM';
      const link=data.link;
      get('linkRecoveries').textContent='断线恢复 '+link.recoveries+' 次';
      const stats=clear(get('watchStats'));
      for (const [key,title] of [['pose','动作点位'],['frame','实景画面']]) {
        const ms=link.timings[key], line=el('div','ws-row');
        line.append(el('span','',title),el('span','',ms?ms.median+' / '+ms.p95+' 毫秒':'暂无请求'));
        stats.append(line);
      }
      const detail=link.retry_in?'约 '+link.retry_in+' 秒后自动重试。':
        link.last_recovery!=null?'最近一次恢复用时 '+link.last_recovery+' 秒。':'';
      get('linkNote').textContent=detail+'显示近 5 分钟各自最近 120 次成功请求的中位耗时和第 95 百分位耗时。仅统计电脑读取相机的时间。';
      get('sysInfo').textContent = data.online ? '相机应用 '+data.camera :
        data.connecting ? '正在核对设备身份和连接状态…' : data.error || '请检查网络和配对设置。';
      if (!dirty) {
        field.value = address.ip;
        manual.checked = !!address.ip;
        auto.checked = !address.ip;
      }
      get('addressHint').textContent = address.warning || (address.override ?
        '地址由环境变量 BABYMIND_CAM_IP 管理，请在系统中修改。' :
        address.mdns ? '自动查找会使用已配置的局域网名称和配对地址。' :
        '未设置局域网名称时，自动查找会尝试原配对地址。');
      const list = clear(get('readiness'));
      function row(label, value, tone, path) {
        const item = el(path?'a':'div','ws-row');
        if (path) item.href='#/'+path;
        item.append(el('span','',label),el('span','pill '+tone,value+(path?' ›':'')));
        list.append(item);
      }
      row('配对工具',data.demo?'演示免配对':address.qr?'扫码配对':address.ssh?'已找到 SSH':'可扫码配对',address.ssh || address.qr?'good':'warn');
      row('照护记录与趋势',!data.online?'等待连接':data.care?'版本支持':'需升级',data.online&&data.care?'good':'plain','trends');
      row('听音与对讲',!data.online?'等待连接':data.demo?'合成演示':data.audio?'版本支持':'需 0.3.9+',data.audio&&data.online?'good':'plain','audio');
      row('本机模型',data.local?'文件齐全':'未配齐',data.local?'good':'plain','ai');
      row('MAP 云端',!data.cloud?'未开启':data.key?'已配置':'缺少密钥',data.cloud&&data.key?'good':'plain','ai');
      row('语音合成',data.voice?'已安装引擎':'可用 WAV 录音',data.voice?'good':'plain','story');
      get('cacheCount').textContent = data.clips+' 段录像 · '+data.reviews+' 条解读缓存';
      controls();
    }
    async function update(body) {
      if (busy || closed) return;
      clearTimeout(timer);
      busy=true;
      controls();
      try {
        const data = await api('/api/system',body,{timeout:18000});
        if (closed) return;
        if (body?.op==='address') dirty=false;
        paint(data);
        notice('');
        if (body) toast(body.op==='clear'?'本次录像与解读缓存已清理。':
          data.demo?'已在演示会话中应用。':'已提交连接请求，请查看连接状态。');
      } catch (err) {
        if (!closed) notice(err.message);
      } finally {
        busy=false;
        if (!closed) {
          controls();
          if (!state?.online && !dirty) timer=setTimeout(()=>update(),3000);
        }
      }
    }
    for (const input of [field,auto,manual]) input.oninput = () => { dirty=true; controls(); };
    get('systemRefresh').onclick = () => { dirty=false; update(); };
    function submit(op, prompt, extra={}) {
      if (!state || busy || !window.confirm(prompt)) return;
      update({op, epoch:state.epoch, confirm:true,...extra});
    }
    get('saveAddress').onclick = () => {
      const ip = manual.checked ? field.value.trim() : '';
      submit('address',state.demo?'仅在本次演示中模拟更改地址？':
        '将使用'+(ip || '自动查找')+'重新连接。会中断当前看护连接并清空本次录像和解读缓存，继续吗？',
        {ip,expected:state.address.ip});
    };
    get('reconnect').onclick = () => submit('reconnect','重新建立相机连接？会清空本次录像和解读缓存，不会重启相机。');
    get('clearClips').onclick = () => submit('clear','停止检索与解读并清理电脑端缓存？已保存的相机录像不受影响。');
    const files=get('releaseFiles'), info=get('releaseInfo');
    get('checkRelease').onclick=()=>files.click();
    files.onchange=async()=>{
      const chosen=Array.from(files.files);
      files.value='';
      const json=chosen.find(f=>f.name.endsWith('.release.json'));
      const exe=chosen.find(f=>/\.exe$/i.test(f.name));
      try {
        if (!json || json.size>65536 || chosen.length!==(exe?2:1))
          throw Error('请选择一份 .release.json，可同时选择一个安装包。');
        const meta=JSON.parse(await json.text());
        if (meta.name!=='BabyMind-PC' || typeof meta.version!=='string' ||
            !/^\d{1,6}\.\d{1,6}\.\d{1,6}$/.test(meta.version))
          throw Error('无法识别这份松果看护版本说明。');
        const current=state.version.split('.').map(Number);
        const delta=meta.version.split('.').map((v,i)=>Number(v)-current[i]).find(n=>n!==0);
        const result='版本 '+meta.version+(delta>0?' 比当前版本新':delta<0?' 低于当前版本':' 与当前版本一致');
        if (!exe) {info.textContent=result+'。尚未校验安装包。';return;}
        if (exe.name!==meta.setup || exe.size!==meta.setup_size || exe.size>128*1024*1024)
          throw Error('安装包名称或大小与版本说明不符，请重新核对。');
        info.textContent='正在核对文件…';
        const digest=await crypto.subtle.digest('SHA-256',await exe.arrayBuffer());
        const hex=Array.from(new Uint8Array(digest),n=>n.toString(16).padStart(2,'0')).join('');
        if (hex!==meta.setup_sha256) throw Error('安装包校验未通过，请勿运行。');
        info.textContent=result+'。安装包与版本说明的 SHA-256 一致。';
      } catch (err) {info.textContent=err instanceof SyntaxError?'版本说明格式有误。':err.message;}
    };
    const source=get('updateUrl'),note=get('updateNote'),items=get('updateItems');
    function locked(value) {
      get('checkOnline').disabled=get('clearSource').disabled=source.disabled=value;
      items.querySelectorAll('button').forEach(btn=>btn.disabled=value);
    }
    function offer(kind,item,epoch) {
      const row=document.createElement('div');
      row.className='ws-row';
      const name=kind==='pc'?'电脑端':'松果 CAM';
      row.textContent=name+' · '+(item.current||'未连接')+'　'+(item.newer?'→ '+item.version:
        item.current?'已是当前或更新版本':'可用 '+item.version);
      if (item.newer) {
        const button=document.createElement('button');
        button.className='btn small';
        button.textContent='升级 · '+(item.size/1048576).toFixed(1)+' MB';
        button.onclick=()=>{
          const msg=kind==='pc'?'将下载并启动安装向导。':'将备份并重启相机，期间看护暂停。请先关闭录像、哭声和听音，确认有人在现场照看。';
          if (confirm('升级'+name+'到 '+item.version+'？'+msg))
            run('install',{kind,epoch,version:item.version,sha256:item.sha256,confirm:true});
        };
        row.appendChild(button);
      }
      items.appendChild(row);
    }
    async function run(op,extra={}) {
      locked(true);items.replaceChildren();
      note.textContent=op==='install'?'正在下载、校验并安装，请保持程序运行…':'正在检查…';
      try {
        const result=await api('/api/updates',{op,url:source.value.trim(),...extra},{timeout:285000});
        if(closed)return;
        if (op==='clear') { source.value='';note.textContent='已清除更新源。'; }
        if (result.items) {
          note.textContent='签名已验证，更新源已保存。';
          for(const [kind,item] of Object.entries(result.items))offer(kind,item,result.epoch);
        }
        if(result.message)note.textContent=result.message;
      } catch(e) {note.textContent=e.message;}
      finally {locked(false);}
    }
    source.oninput=()=>{items.replaceChildren();note.textContent='通过签名校验后保存地址。';};
    get('checkOnline').onclick=()=>run('check');
    get('clearSource').onclick=()=>run('clear');
    locked(true);
    api('/api/updates').then(data=>{
      source.value=data.url;
      note.textContent=data.demo?'演示模式不连接更新源。':data.url?'点击检查获取可用版本。':'尚未配置更新源。';
      locked(!!data.demo);
    }).catch(e=>{note.textContent=e.message;});
    update();
    return () => {closed=true;clearTimeout(timer);};
  }
  BM.pages['/system'] = {render};
})();

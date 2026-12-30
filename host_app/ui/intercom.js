/* Foreground voice. No microphone, capture or speaker starts from rendering the page. */
(function () {
  'use strict';
  const {api,qs,toast} = BM;
  const mic = '<svg viewBox="0 0 32 32" aria-hidden="true" fill="none" stroke="currentColor" stroke-width="2.3" stroke-linecap="round"><rect x="11" y="3" width="10" height="17" rx="5"/><path d="M7 15a9 9 0 0 0 18 0M16 24v5M12 29h8"/></svg>';
  const html = `
    <div class="audio-note" role="status" id="audioNote">正在检查相机音频功能…</div>
    <div class="grid-2 even voice-grid">
      <article class="card voice-card">
        <div class="card-head"><h2>实时听音</h2><span id="listenState" class="pill spacer">已关闭</span></div>
        <div class="voice-center">
          <div class="voice-wave" id="listenArt">
            <svg viewBox="0 0 160 80" fill="none" stroke="currentColor" stroke-width="5" stroke-linecap="round" aria-hidden="true">
              <path d="M8 36v8m12-19v30m12-38v46m12-33v20m12-38v56m12-45v34m12-50v66m12-48v30m12-38v46m12-34v22m12-32v42m12-34v26m12-17v8"/>
            </svg>
          </div>
          <button class="btn primary voice-toggle" id="listenBtn" disabled>开始听音</button>
          <p id="listenTip" class="voice-detail">在相机端确认后才可听音。</p>
        </div>
        <label class="voice-slider">电脑音量<input id="listenGain" type="range" min="0" max="100" value="35"><output id="gainText">35%</output></label>
      </article>
      <article class="card voice-card">
        <div class="card-head"><h2>按住对讲</h2><span id="talkState" class="pill spacer">麦克风关闭</span></div>
        <div class="voice-center">
          <button class="voice-ptt" id="talkButton" disabled aria-pressed="false">${mic}<strong id="talkLabel">按住说话</strong></button>
          <button class="btn small voice-cancel" id="talkStop" hidden>立即结束对讲</button>
          <p id="talkTip" class="voice-detail">松开结束，单次最长 30 秒。对讲时会停止听音。</p>
        </div>
        <label class="voice-slider">相机音量<input id="sendGain" type="range" min="0" max="100" value="20"><output id="sendText">20%</output></label>
      </article>
    </div>
    <article class="card">
      <div class="card-head"><h2>远程安抚</h2><span class="pill" id="voiceSpeaker">正在连接</span><a class="link spacer" href="#/story">睡前故事 ›</a></div>
      <div class="ambience-line">
        <label class="sound-choice"><input type="radio" name="soothe" value="rain" checked>
          <svg viewBox="0 0 32 32" fill="none" stroke="currentColor" stroke-linecap="round" stroke-width="2"><path d="M8 20a6 6 0 1 1 0-12 8 8 0 0 1 15 3 5 5 0 1 1 1 10M12 18l-3 7m9-7-4 10m10-10-3 7"/></svg>
          <span>细雨声<small>均匀沙沙声</small></span></label>
        <label class="sound-choice"><input type="radio" name="soothe" value="wind">
          <svg viewBox="0 0 32 32" fill="none" stroke="currentColor" stroke-linecap="round" stroke-width="2"><path d="M4 11h12a4 4 0 1 0-4-4M3 16h22a4 4 0 1 0-4-4M6 21h13a4 4 0 1 1-4 4"/></svg>
          <span>柔风声<small>低沉的风声</small></span></label>
        <select id="voiceLength" aria-label="安抚声时长"><option value="15">15 秒</option><option value="30">30 秒</option><option value="60">1 分钟</option></select>
        <button class="btn primary" id="soothePlay" disabled>在相机播放</button>
        <button class="btn ghost" id="voiceStop" disabled>停止播放</button>
      </div>
      <p class="hint">安抚声由电脑生成，使用上方的相机音量。离开页面后播放会持续到结束，可在这里或睡前故事页停止。</p>
    </article>
    <p class="voice-inline-error" role="alert" id="voiceError" hidden></p>
    <p class="hint voice-privacy">听音和对讲仅在当前页面使用。离开页面、隐藏窗口或收起到托盘会断开。音频不写入录像，也不发往云端。</p>`;


  const compactHtml = `
    <section class="watch-voice" aria-label="双向通话">
      <div class="watch-voice-head">
        <div><h3>双向通话</h3><span id="voiceDevice" class="pill plain">检查中</span></div>
        <a class="link" href="#/audio">更多音频 ›</a>
      </div>
      <p class="watch-voice-note" id="audioNote" role="status">正在检查相机音频功能…</p>
      <div class="watch-voice-actions">
        <div class="watch-voice-item">
          <div class="watch-voice-status">
            <span class="watch-voice-label">听相机</span><span id="listenState" class="pill">已关闭</span>
          </div>
          <button class="btn ghost watch-listen" id="listenBtn" disabled>
            <span id="listenText">开始听音</span>
          </button>
          <div class="voice-wave watch-wave" id="listenArt" aria-hidden="true">
            <svg viewBox="0 0 160 80" fill="none" stroke="currentColor" stroke-width="5" stroke-linecap="round">
              <path d="M8 36v8m12-19v30m12-38v46m12-33v20m12-38v46m12-45v34m12-50v66m12-48v30m12-38v46m12-34v22m12-32v42m12-34v26m12-17v8"/>
            </svg>
          </div>
          <label class="watch-volume">电脑音量<input id="listenGain" aria-label="电脑听音音量" type="range" min="0" max="100" value="35"><output id="gainText">35%</output></label>
          <p id="listenTip" class="watch-voice-tip">需先在相机端授权。</p>
        </div>
        <div class="watch-voice-item">
          <div class="watch-voice-status">
            <span class="watch-voice-label">向相机说</span><span id="talkState" class="pill">麦克风关闭</span>
          </div>
          <div class="watch-talk-row">
            <button class="voice-ptt watch-ptt" id="talkButton" disabled aria-pressed="false">${mic}<strong id="talkLabel">按住说话</strong></button>
            <button class="btn small voice-cancel" id="talkStop" hidden>立即结束</button>
          </div>
          <label class="watch-volume">相机音量<input id="sendGain" aria-label="相机播音音量" type="range" min="0" max="100" value="20"><output id="sendText">20%</output></label>
          <p id="talkTip" class="watch-voice-tip">松开结束 · 对讲时停止听音。</p>
        </div>
      </div>
      <div class="watch-voice-playing" id="watchPlayer" hidden>
        <span id="voiceSpeaker" class="pill">相机播放中</span><button class="btn ghost small" id="voiceStop" disabled>停止播放</button>
      </div>
      <p class="voice-inline-error" role="alert" id="voiceError" hidden></p>
      <p class="watch-voice-privacy">默认关闭麦克风。离开页面、隐藏窗口或收起托盘即断开。</p>
    </section>`;

  // One foreground controller, shared by the watch and advanced audio pages.
  // In-flight session starts/stops settle before another entry can open media.
  let activeVoice=null;
  const settling=new Set();
  const voiceVolumes={listen:35,send:20};
  function settle(promise) {
    const p=Promise.resolve(promise);
    settling.add(p);
    const done=()=>{ settling.delete(p); activeVoice?.paint(); };
    p.then(done,done);
    return p;
  }

  function mountVoice(view,{compact=false}={}) {
    activeVoice?.dispose();
    view.innerHTML = compact ? compactHtml : html;
    const get = id => qs('#'+id,view);
    const listen = get('listenBtn'), talk = get('talkButton'), level = get('sendGain');
    const wave = get('listenArt').querySelector('path'), idleWave = wave.getAttribute('d');
    get('listenGain').value=String(voiceVolumes.listen);
    level.value=String(voiceVolumes.send);
    get('gainText').textContent=voiceVolumes.listen+'%';
    get('sendText').textContent=voiceVolumes.send+'%';
    const reducedMotion = matchMedia('(prefers-reduced-motion: reduce)');
    function drawSignal(samples) {
      if (reducedMotion.matches) return;
      let path = '';
      for (let i=0;i<13;i++) {
        const from = Math.floor(i * samples.length / 13);
        const to = Math.floor((i+1) * samples.length / 13);
        let power = 0;
        for (let j=from;j<to;j++) power += samples[j]*samples[j];
        const rms = Math.sqrt(power / Math.max(1,to-from));
        const height = Math.min(35, 2 + Math.round(14 * Math.log1p(50 * rms)));
        path += 'M'+(8+i*12)+' '+(40-height)+'v'+height*2;
      }
      wave.setAttribute('d',path);
    }
    let closed = false, status = null, listening, speaking, busy = false, timer, serial = 0;
    const foreground = () => !closed && !document.hidden && !BM.parked();

    const clearError=()=>{ const e=get('voiceError');e.textContent='';e.hidden=true; };
    const fail=err=>{
      if (closed) return;
      const message=err?.message || '音频连接已断开。';
      const e=get('voiceError');
      e.textContent=message;e.hidden=false;
      toast(message,'err');
    };
    function pill(id, text, good) {
      const node = get(id);
      node.textContent = text;
      node.className = good ? 'pill spacer good' : 'pill spacer';
    }

    function paint() {
      if (closed) return;
      const ready = status && status.state !== 'unsupported';
      const playing = status?.state === 'playing', transmitting = status?.state === 'talking';
      const grant = status?.listen;
      const switching=settling.size>0;
      const deviceState=get('voiceDevice');
      if (deviceState) {
        deviceState.textContent=!status?'相机未连接':!ready?'音频待升级':status.demo?'演示设备':'相机在线';
        deviceState.className='pill '+(ready?'good':'plain');
      }
      get('audioNote').textContent = !status ? '相机未连接，正在重试…'
        : !ready ? '当前相机未提供音频接口，请升级看护应用。'
        : status.demo ? compact?'演示模式 · 合成音频，不访问真实麦克风或相机。':'演示模式 · 使用合成噪声模拟听音和对讲，不访问真实麦克风或相机。'
        : !status.intercom ? '听音和对讲需要相机端 0.3.9。当前版本可使用相机播放。'
        : compact?'已配对相机 · 音频不保存、不上云。':'松果 CAM · 仅在已配对设备之间传送声音。';
      pill('listenState',listening ? listening.live ? '听音中' : '连接中' : grant?.active ? '相机听音已占用' : '已关闭',!!listening);
      // Compact view has the same actual toggle and can always stop a local stream.
      listen.textContent = listening ? '停止听音' : '开始听音';
      listen.setAttribute('aria-pressed',String(!!listening));
      listen.disabled = !listening && (!foreground() || !ready || !grant?.allowed ||
        grant.mic !== 'on' || grant.active || !!speaking || transmitting || switching);
      get('listenArt').classList.toggle('active', !!listening?.live);
      get('listenTip').textContent = !status ? '等待相机连接，听音已关闭。'
        : !ready ? '相机当前不支持听音。'
        : status.demo ? '点击后电脑会播放轻微的模拟噪声。'
        : grant?.active && !listening ? '相机听音已被占用，等待原会话结束。'
        : switching && !listening ? '正在释放上次音频连接，请稍候。'
        : !grant?.allowed ? '请在相机的「设备设置」中点「允许电脑听音」。'
        : grant.mic !== 'on' ? '等待相机麦克风就绪…'
        : '本次听音授权还剩 ' + Math.ceil(grant.seconds/60) + ' 分钟，可在相机上随时撤销。';
      talk.disabled = !speaking && (!foreground() || !ready || !status.intercom || busy || playing || transmitting || switching);
      get('talkStop').hidden=!speaking;
      talk.setAttribute('aria-pressed', String(!!speaking));
      get('talkLabel').textContent = !speaking ? '按住说话' : speaking.ending ? '发送中' : speaking.id ? '松开结束' : '准备中';
      pill('talkState', !speaking ? transmitting?'相机对讲中':'麦克风关闭' : speaking.ending?'结束中':!speaking.id?'正在连接':status?.demo?'模拟对讲':'正在对讲',!!speaking);
      get('talkTip').textContent = !ready ? '连接支持音频的相机后可对讲。'
        : playing ? '请先停止相机播放，再按住对讲。'
        : switching && !speaking ? '上次连接正在释放。'
        : compact ? '松开结束 · 最长30秒 · 对讲时停止听音。' : '松开结束，单次最长 30 秒。对讲时会停止听音。';
      level.disabled = !!speaking || busy;
      if (!compact) {
        get('soothePlay').disabled = !ready || playing || transmitting || !!speaking || busy || switching;
        get('voiceStop').disabled = !ready || busy || !!speaking || !(playing || transmitting);
        get('voiceSpeaker').textContent = !ready ? '暂不可用' : playing ? '播放中 · 剩 ' + Math.ceil(status.remaining) + ' 秒'
          : transmitting ? '对讲中' : status.state === 'error' ? status.error || '播放异常' : '扬声器空闲';
      } else {
        get('watchPlayer').hidden=!playing;
        get('voiceStop').disabled=!playing || busy || !!speaking;
        if (playing) get('voiceSpeaker').textContent='相机播放中 · 剩 '+Math.ceil(status.remaining)+' 秒';
      }
    }
    async function poll() {
      clearTimeout(timer);
      const ticket = ++serial;
      try {
        const s = await api('/api/story/status',undefined,{timeout:3200});
        if (closed || ticket !== serial) return;
        if (status && s.epoch !== status.epoch) {
          const wasActive=!!(listening||speaking);
          stopAll();if (wasActive) fail(new Error('相机连接已变化，原音频会话已停止。'));
        }
        status = s;
        if (listening && (!s.listen?.allowed || s.listen?.mic !== 'on')) {
          stopListen();fail(new Error('相机听音授权已撤销或麦克风不可用。'));
        }
        if (speaking && s.state==='error') abandon(s,new Error(s.error || '相机对讲已中断。'));
      } catch (_) {
        if (closed || ticket !== serial) return;
        const wasActive=!!(listening||speaking);
        status = null;
        stopAll();
        if (wasActive) fail(new Error('相机音频连接已中断，已停止听音和对讲。'));
      }
      if (closed || ticket!==serial) return;
      paint();
      timer = setTimeout(poll, status?.state === 'playing' || listening || speaking ? 1000 : 2500);
    }
    function stopListen() {
      if (!listening) return;
      const live = listening;
      listening = null;
      clearTimeout(live.watch);
      live.abort.abort();
      if (live.reader) settle(live.reader.cancel()).catch(()=>{});
      settle(live.ctx.close()).catch(()=>{});
      wave.setAttribute('d',idleWave);
      paint();
    }
    get('listenGain').oninput = e => {
      voiceVolumes.listen=Number(e.target.value);
      get('gainText').textContent = e.target.value+'%';
      if (listening) listening.gain.gain.value = Number(e.target.value)/100;
    };
    level.oninput = () => { voiceVolumes.send=Number(level.value);get('sendText').textContent = level.value+'%'; };
    listen.onclick = async () => {
      if (listening) { stopListen();poll();return; }
      if (!foreground() || !status || listen.disabled) return;
      clearError();
      let ctx;
      try { ctx=new AudioContext({latencyHint:'interactive'}); }
      catch (err) { fail(err);return; }
      const gain = ctx.createGain();
      gain.gain.value = Number(get('listenGain').value)/100;
      gain.connect(ctx.destination);
      const live = listening = {ctx, gain, abort:new AbortController(), live:false};
      const epoch = status.epoch;
      function watch() {
        clearTimeout(live.watch);
        live.watch=setTimeout(()=>{
          if (live===listening) {
            fail(new Error('听音长时间没有收到音频，已停止，请检查相机网络和授权。'));
            stopListen();poll();
          }
        },4500);
      }
      watch();paint();
      try {
        await ctx.resume();
        if (live !== listening) return;
        const stream = await settle(api('/api/audio/listen',{consent:true,epoch},{stream:true,signal:live.abort.signal}));
        if (live!==listening) { settle(stream.cancel()).catch(()=>{});return; }
        const reader = live.reader = stream.getReader();
        let next = 0, tail;
        const queued=new Set();
        while (live === listening && foreground()) {
          const result = await reader.read();
          if (result.done || live !== listening) break;
          let bytes = result.value;
          if (bytes?.length) watch();
          if (tail !== undefined) {
            const joined = new Uint8Array(bytes.length+1);
            joined[0] = tail; joined.set(bytes,1); bytes = joined;
          }
          tail = bytes.length%2 ? bytes[bytes.length-1] : undefined;
          const frames = bytes.length >> 1;
          if (!frames) continue;
          const data = new DataView(bytes.buffer,bytes.byteOffset,bytes.length);
          // Packet bursts should catch up to the newest audio. Avoid
          // dropping fresh samples behind an already-stale playback queue.
          const length = Math.min(frames, 3200);
          const now=ctx.currentTime;
          if (next+length/16000>now+.26) {
            for (const old of queued) old.stop();
            queued.clear();
            next=0;
          }
          const buffer = ctx.createBuffer(1,length,16000);
          const dest = buffer.getChannelData(0);
          for (let i=0; i<length; i++) dest[i] = data.getInt16((frames-length+i)*2,true)/32768;
          drawSignal(dest);
          const source = ctx.createBufferSource();
          source.buffer = buffer;
          source.connect(gain);
          if (next <= ctx.currentTime) next = ctx.currentTime+.055;
          queued.add(source);
          source.onended=()=>{queued.delete(source);source.disconnect();};
          source.start(next);
          next += length/16000;
          if (!live.live) { live.live = true; paint(); }
        }
        if (live === listening) fail(new Error('听音已结束，请检查相机授权和网络。'));
      } catch (err) { if (live === listening) fail(err); }
      finally { if (live === listening) { stopListen(); poll(); } }
    };

    const send = (s,op,extra={}) => api('/api/audio/talk',{op,id:s.id,epoch:s.epoch,...extra},{timeout:3200});
    function release(s) {
      clearTimeout(s.limit);
      clearTimeout(s.flush);
      s.stream?.getTracks().forEach(track => track.stop());
      try { s.source?.disconnect(); } catch (_) { /* already released */ }
      try { s.worklet?.disconnect(); } catch (_) { /* already released */ }
      if (s.ctx.state !== 'closed') settle(s.ctx.close()).catch(()=>{});
    }
    function abandon(s, err) {
      if (s !== speaking) return;
      speaking = null;
      release(s);
      if (s.id) settle(send(s,'cancel')).catch(()=>{});
      if (err) fail(err);
      paint();
      if (!closed) poll();
    }
    async function pump(s) {
      if (s.running || s !== speaking || !s.id) return;
      s.running = true;
      try {
        while (s.queue.length && s === speaking) {
          const samples = s.queue.shift();
          const pcm = btoa(String.fromCharCode(...new Uint8Array(samples.buffer)));
          await send(s,'push',{pcm, seq:s.seq++});
        }
        if (s.ended && s === speaking) {
          await settle(send(s,'finish'));
          if (speaking === s) {
            speaking = null;
            paint();
            poll();
          }
        }
      } catch (err) { abandon(s,err); }
      finally { s.running = false; }
    }
    function finish(s) {
      if (s !== speaking || s.ended) return;
      release(s);
      s.ended = true;
      pump(s);
    }
    function stopTalk(cancel=false) {
      const s = speaking;
      if (!s) return;
      if (cancel || !s.id || !s.worklet) { abandon(s); return; }
      if (s.ending) return;
      s.ending = true;
      clearTimeout(s.limit);
      s.stream?.getTracks().forEach(track => track.stop());
      s.source?.disconnect();
      s.worklet.port.postMessage('flush');
      s.flush = setTimeout(() => finish(s),120);
      paint();
    }
    async function startTalk() {
      if (speaking || !foreground() || document.documentElement.hasAttribute('data-bm-native-inactive') || talk.disabled || !status) return;
      clearError();
      stopListen();
      let ctx;
      try { ctx=new AudioContext({latencyHint:'interactive'}); } catch (err) { fail(err);return; }
      const s = speaking = {ctx, epoch:status.epoch, demo:status.demo, queue:[], seq:0};
      paint();
      try {
        await ctx.resume();
        if (s !== speaking) return;
        await ctx.audioWorklet.addModule('/capture.js');
        if (s !== speaking) return;
        if (!s.demo) {
          s.stream = await navigator.mediaDevices.getUserMedia({audio:{
            channelCount:1, echoCancellation:true, noiseSuppression:true, autoGainControl:false}});
          if (s !== speaking) { release(s); return; }
          s.source = ctx.createMediaStreamSource(s.stream);
        } else {
          const simulated = ctx.createBuffer(1,ctx.sampleRate,ctx.sampleRate);
          const data = simulated.getChannelData(0);
          for (let i=0;i<data.length;i++) data[i] = (Math.random()-.5)*.02;
          s.source = ctx.createBufferSource();
          s.source.buffer = simulated;
          s.source.loop = true;
          s.source.start();
        }
        // If this entry is left while start is outstanding, settle() includes
        // the late cancellation before another entry is allowed to start.
        await Promise.allSettled([...settling]);
        if (s!==speaking || !foreground()) return;
        const res = await settle(api('/api/audio/talk',
          {op:'start',epoch:s.epoch,volume:Number(level.value),consent:true},{timeout:4000})
          .then(async response=>{
            s.id=response.id;
            if (s!==speaking || !foreground()) {
              try { await send(s,'cancel'); } catch (_) { /* server deadline also applies */ }
            }
            return response;
          }));
        if (s !== speaking || !foreground()) return;
        s.worklet = new AudioWorkletNode(ctx,'voice-capture');
        s.worklet.port.onmessage = e => {
          if (s !== speaking || s.ended) return;
          if (!e.data) { finish(s); return; }
          if (s.queue.length >= 3) { abandon(s,new Error('网络延迟过高，对讲已停止。')); return; }
          s.queue.push(e.data);
          pump(s);
        };
        s.source.connect(s.worklet);
        s.worklet.connect(ctx.destination);
        s.limit = setTimeout(() => { if (speaking === s) stopTalk(); },29900);
        paint();
      } catch (err) {
        if (s === speaking) abandon(s, new Error(err.name === 'NotAllowedError' ?
          '没有获得电脑麦克风权限，请在系统或浏览器设置中允许。' : err.message || '对讲启动失败。'));
      }
    }
    get('talkStop').onclick=()=>stopTalk(true);
    talk.onpointerdown = e => {
      if (!e.isPrimary || e.button !== 0) return;
      e.preventDefault();
      talk.setPointerCapture(e.pointerId);
      startTalk();
    };
    talk.onpointerup = e => { if (e.isPrimary) stopTalk(); };
    talk.onpointercancel = () => stopTalk(true);
    talk.onlostpointercapture = () => { if (!speaking?.ending) stopTalk(true); };
    talk.oncontextmenu = e => e.preventDefault();
    talk.onkeydown = e => {
      if (e.key === ' ' || e.key === 'Enter') { e.preventDefault(); if (!e.repeat) startTalk(); }
    };
    talk.onkeyup = e => { if (e.key === ' ' || e.key === 'Enter') stopTalk(); };
    talk.onblur = () => { if (!speaking?.ending) stopTalk(true); };
    function stopAll() { stopListen(); stopTalk(true); }
    function visibility() { if (!foreground()) stopAll(); else poll(); }
    const blur = () => stopTalk(true);
    window.addEventListener('blur',blur);
      document.addEventListener('desktopblur',blur);
    window.addEventListener('pagehide',stopAll);
    document.addEventListener('visibilitychange',visibility);
    document.addEventListener('desktopvisibility',visibility);
    async function playback(path, body) {
      busy = true;
      paint();
      try { await api(path,body,{timeout:25000}); }
      catch (err) { fail(err); }
      finally { busy = false; if (!closed) poll(); }
    }
    if (!compact) get('soothePlay').onclick = () => {
      const seconds = Number(get('voiceLength').value);
      const kind = qs('input[name="soothe"]:checked',view).value;
      const volume = Number(level.value);
      if (!status.demo && !window.confirm('确定在相机端以 ' + volume + '% 音量播放 ' + seconds + ' 秒安抚声？')) return;
      stopListen();
      playback('/api/audio/soothe',{kind,volume,seconds,epoch:status.epoch,confirm:true});
    };
    get('voiceStop').onclick = () => { if(status) playback('/api/story/stop',{epoch:status.epoch}); };
    function dispose() {
      if (closed) return;
      closed = true;
      clearTimeout(timer);
      stopAll();
      window.removeEventListener('blur',blur);
      document.removeEventListener('desktopblur',blur);
      window.removeEventListener('pagehide',stopAll);
      document.removeEventListener('visibilitychange',visibility);
      document.removeEventListener('desktopvisibility',visibility);
      if (activeVoice===entry) activeVoice=null;
    }
    function connection(online) {
      if (closed) return;
      if (!online) {
        const wasActive=!!(listening||speaking);
        status=null;stopAll();paint();
        if (wasActive) fail(new Error('相机已离线，音频会话已停止。'));
      }
      poll();
    }
    const entry={dispose,paint,connection};
    activeVoice=entry;
    paint();poll();
    return entry;
  }
  BM.mountVoiceControls=mountVoice;
  BM.pages['/audio'] = {render(view) { return mountVoice(view).dispose; }};
})();

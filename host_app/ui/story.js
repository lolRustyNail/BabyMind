/* 睡前故事：预设/MiniCPM5 生成短故事、本地 VoxCPM2 声音克隆与设计、推送松果 CAM 扬声器播放。 */
(function () {
  'use strict';

  const BM = window.BM;
  if (!BM) return;
  const { el, clear, api, qs } = BM;

  async function prepareStory(file) {
    if (!/\.wav$/i.test(file.name) || file.size > 48*1024*1024) throw new Error('请选择 48 MB 以内的 WAV 录音。');
    const buf = await file.arrayBuffer();
    const tag = new TextDecoder().decode(buf.slice(0,12));
    if (!tag.startsWith('RIFF') || !tag.endsWith('WAVE')) throw new Error('请选择有效的 WAV 录音。');
    const decoded = await new OfflineAudioContext(1, 1, 16000).decodeAudioData(buf);
    if (decoded.duration > 180) throw new Error('故事录音最长 3 分钟。');
    const wave = new ArrayBuffer(44 + decoded.length*2), header = new DataView(wave);
    const ascii = (at, s) => { for (let i=0;i<s.length;i++) header.setUint8(at+i,s.charCodeAt(i)); };
    ascii(0,'RIFF'); header.setUint32(4,wave.byteLength-8,true); ascii(8,'WAVEfmt ');
    header.setUint32(16,16,true); header.setUint16(20,1,true); header.setUint16(22,1,true);
    header.setUint32(24,16000,true); header.setUint32(28,32000,true);
    header.setUint16(32,2,true); header.setUint16(34,16,true);
    ascii(36,'data'); header.setUint32(40,wave.byteLength-44,true);
    const channels = Array.from({length:decoded.numberOfChannels},(_,i)=>decoded.getChannelData(i));
    for (let i=0;i<decoded.length;i++) {
      let v = 0;
      for (const channel of channels) v += channel[i];
      header.setInt16(44+2*i, Math.round(Math.min(1,Math.max(-1,v/channels.length))*32767),true);
    }
    const pcm = new Uint8Array(wave);
    const blocks = [];
    for (let i=0;i<pcm.length;i+=8192) blocks.push(String.fromCharCode(...pcm.subarray(i,i+8192)));
    return btoa(blocks.join(''));
  }

  const SKELETON = `
  <div id="storyNotice" aria-live="polite"></div>
  <div class="story-grid">
    <article class="card">
      <div class="card-head">
        <h2>故事内容</h2>
        <span class="spacer"></span>
        <span class="muted" id="storyCount">0/500 字</span>
      </div>
      <div class="story-templates" id="storyTemplates"></div>
      <div class="story-row">
        <input id="storyTheme" type="text" maxlength="60" placeholder="输入主题，如：小兔子和月亮 / 晚安小火车" aria-label="故事主题">
      </div>
      <div class="story-row">
        <select id="storyModel" aria-label="故事生成方式"><option value="template">离线模板</option></select>
        <button class="btn primary small" id="storyGenBtn" type="button">生成故事</button>
        <a class="link" href="#/ai">模型设置</a>
      </div>
      <p id="storyError" role="alert" hidden></p>
      <textarea id="storyText" class="story-text" rows="6" maxlength="500" placeholder="选择上方预设，或输入想讲给宝宝听的睡前故事…" aria-label="故事正文"></textarea>
      <div class="muted story-hint" id="storySource">离线模板无需模型。选择本机模型时，主题和正文仅在电脑上处理。</div>
    </article>

    <article class="card">
      <div class="card-head">
        <h2>故事音频</h2>
        <span class="spacer"></span>
        <span class="pill plain" id="voxPill">检查中…</span>
      </div>
      <div class="story-mode">
        <label><input type="radio" name="storyMode" value="file" checked> 已录好的故事</label>
        <label><input type="radio" name="storyMode" value="clone"> 家长声音克隆</label>
        <label><input type="radio" name="storyMode" value="design"> 声音设计（无需录音）</label>
        <label><input type="radio" name="storyMode" value="chime"> 轻柔测试音</label>
      </div>
      <div id="storyFileBox" class="story-box">
        <input type="file" id="storyFile" accept=".wav,audio/wav" aria-label="选择故事 WAV 录音">
        <div class="muted story-hint">选择 3 分钟以内的 WAV 录音，可直接试听并推送到相机。录音只在本次运行中暂存，不会作为克隆参考音。</div>
      </div>
      <div id="voiceCloneBox" class="story-box">
        <div class="story-row">
          <span class="muted" id="voiceInfo">尚未上传家长参考录音</span>
          <span class="spacer"></span>
          <button class="btn ghost small" id="voiceUploadBtn" type="button">上传 WAV 录音</button>
          <button class="btn ghost small" id="voiceDelBtn" type="button" hidden>删除</button>
          <input id="voiceFile" type="file" accept=".wav,audio/wav" hidden>
        </div>
        <div class="muted story-hint">参考录音（建议 5–15 秒安静环境）仅保存在本机，绝不上传云端，可随时删除。</div>
      </div>
      <div id="voiceDescBox" class="story-box">
        <label class="muted" for="voiceDesc">语气与音色描述</label>
        <input id="voiceDesc" type="text" maxlength="100" value="温柔缓慢、轻声细语的睡前讲故事声音">
      </div>
      <div class="story-row">
        <button class="btn primary small" id="synthBtn" type="button">合成并试听</button>
        <span class="muted" id="synthStatus" aria-live="polite"></span>
      </div>
      <audio id="storyAudio" class="story-audio" controls hidden></audio>
    </article>

    <article class="card story-play-card">
      <div class="card-head">
        <h2>推送到松果 CAM 播放</h2>
        <span class="spacer"></span>
        <span class="pill plain" id="speakerPill">空闲</span>
      </div>
      <div class="story-row">
        <label class="muted" for="storyVol">音量</label>
        <input id="storyVol" type="range" min="0" max="100" step="5" value="20">
        <strong id="storyVolText">20%</strong>
        <span class="spacer"></span>
        <button class="btn primary small" id="playCamBtn" type="button" disabled>发送到相机播放</button>
        <button class="btn ghost small" id="stopCamBtn" type="button">停止</button>
      </div>
      <div class="muted story-hint" id="speakerStatus">正在检查相机扬声器…</div>
    </article>
  </div>`;

  function render(view) {
    view.innerHTML = SKELETON;
    let stopped = false;
    let pollTimer = 0, epoch, pollId = 0;
    let audioId = '', revision = 0, speakerState = 'unknown', sending = false;

    const textEl = qs('#storyText');
    const countEl = qs('#storyCount');
    const synthStatus = qs('#synthStatus');
    const audioEl = qs('#storyAudio');
    const playCamBtn = qs('#playCamBtn');
    const volEl = qs('#storyVol');
    const volText = qs('#storyVolText');

    function buttons() {
      playCamBtn.disabled = sending || !audioId || ['talking','unsupported','unknown','playing'].includes(speakerState);
      qs('#stopCamBtn').disabled = sending || !['talking','playing'].includes(speakerState);
    }
    function invalidate() {
      revision++;
      audioId = '';
      audioEl.pause();
      audioEl.removeAttribute('src');
      audioEl.hidden = true;
      synthStatus.textContent = '';
      buttons();
    }

    function currentMode() {
      const picked = view.querySelector('input[name="storyMode"]:checked');
      return picked ? picked.value : 'clone';
    }

    function updateCount() {
      if (currentMode() !== 'file') invalidate();
      countEl.textContent = `${(textEl.value || '').length}/500 字`;
    }

    function updateModeUI() {
      const m = currentMode();
      invalidate();
      qs('#storyFileBox').hidden = m !== 'file';
      qs('#storyFile').value = '';
      qs('#synthBtn').hidden = m === 'file';
      qs('#voiceCloneBox').hidden = m !== 'clone';
      qs('#voiceDescBox').hidden = m === 'chime' || m === 'file';
    }

    function updateVoice(info) {
      const pill = qs('#voxPill');
      const voiceInfo = qs('#voiceInfo');
      const delBtn = qs('#voiceDelBtn');
      if (!info) return;
      pill.className = 'pill ' + (info.available ? 'good' : 'plain');
      pill.textContent = info.available ? 'VoxCPM2 已安装' : 'VoxCPM2 未安装';
      if (info.exists) {
        voiceInfo.textContent = `已保存参考录音（${info.duration || 0} 秒 · ${info.sampleRate || 16000} Hz）`;
        delBtn.hidden = false;
      } else {
        voiceInfo.textContent = '尚未上传家长参考录音';
        delBtn.hidden = true;
      }
      const notice = qs('#storyNotice');
      clear(notice);
      if (!info.available) {
        notice.append(BM.noticeBox('VoxCPM2 尚未安装',
          '可直接导入录好的故事，或选择轻柔测试音。声音克隆和声音设计需要使用已配置 VoxCPM2 的源码环境，详见项目语音说明。', 'quiet'));
      }
    }

    function updateSpeaker(st) {
      if (!st) return;
      const pill = qs('#speakerPill');
      const box = qs('#speakerStatus');
      if (Number.isInteger(st.epoch)) epoch = st.epoch;
      speakerState = st.state;
      buttons();
      if (st.state === 'talking') {
        pill.className = 'pill good';
        pill.textContent = '对讲中';
        box.textContent = '请结束对讲后再播放故事。';
      } else if (st.state === 'playing') {
        pill.className = 'pill good';
        pill.textContent = `播放中 · 剩 ${st.remaining || 0}s`;
        box.textContent = (st.demo ? '演示模拟 · ' : '') + `正在松果 CAM 上播放（音量 ${st.volume ?? 20}%）。`;
      } else if (st.state === 'unsupported') {
        pill.className = 'pill warn';
        pill.textContent = '需升级固件';
        box.textContent = st.error || '当前相机固件尚未开启睡前故事播音接口。';
      } else if (st.state === 'error') {
        pill.className = 'pill warn';
        pill.textContent = '异常';
        box.textContent = st.error || '相机播音出错。';
      } else {
        pill.className = 'pill plain';
        pill.textContent = '空闲';
        box.textContent = '发送前可以先在电脑上试听。';
      }
    }

    async function loadInit() {
      try {
        const res = await api('/api/story/templates');
        if (stopped) return;
        const box = qs('#storyTemplates');
        clear(box);
        (res.templates || []).forEach((tpl, idx) => {
          const btn = el('button', 'filter-chip', tpl.title);
          btn.type = 'button';
          btn.addEventListener('click', () => {
            textEl.value = tpl.text;
            updateCount();
            qs('#storySource').textContent = `当前来源：内置预设「${tpl.title}」`;
          });
          box.append(btn);
          if (idx === 0 && !textEl.value) {
            textEl.value = tpl.text;
            updateCount();
          }
        });
        updateVoice(res.voice);
        const picker = qs('#storyModel');
        const add = (label,value,available) => {
          const opt = new Option(label,value);
          opt.disabled = !available;
          picker.add(opt);
        };
        add('本机 · '+res.localName+(res.localText ? '' : '（未安装）'),'local',res.localText);
        for (const name of res.cloudModels) {
          add('云端 · '+name+(res.cloudText ? '' : res.demo ? '（演示禁用）' : '（未授权）'),name,res.cloudText);
        }
        const key = res.demo ? 'storyModelDemo' : 'storyModel';
        const previous = localStorage.getItem(key);
        if (Array.from(picker.options).some(o=>o.value===previous && !o.disabled)) picker.value=previous;
        else if (res.localText) picker.value='local';
        picker.onchange = () => localStorage.setItem(key,picker.value);
      } catch (err) {
        if (!stopped) BM.toast((err && err.message) || '读取故事模板失败。', 'err');
      }
      pollSpeaker();
    }

    async function pollSpeaker() {
      if (stopped) return;
      const ticket = ++pollId;
      try {
        const st = await api('/api/story/status');
        if (stopped || ticket !== pollId) return;
        updateSpeaker(st);
        pollTimer = setTimeout(pollSpeaker, st.state === 'playing' ? 1200 : 6000);
      } catch (_) {
        if (!stopped && ticket === pollId) {
          updateSpeaker({state:'unsupported',error:'暂时无法连接相机，正在重试。'});
          qs('#speakerPill').textContent = '未连接';
          pollTimer = setTimeout(pollSpeaker, 6000);
        }
      }
    }

    textEl.addEventListener('input', updateCount);
    qs('#voiceDesc').addEventListener('input',invalidate);
    volEl.addEventListener('input', () => { volText.textContent = volEl.value + '%'; });
    view.querySelectorAll('input[name="storyMode"]').forEach((r) => r.addEventListener('change', updateModeUI));
    updateModeUI();

    qs('#storyFile').onchange = async e => {
      invalidate();
      const file = e.target.files[0], token = revision;
      if (!file) return;
      synthStatus.textContent = '正在准备本地录音…';
      try {
        const wavBase64 = await prepareStory(file);
        if (stopped || token !== revision) return;
        const result = await api('/api/story/import',{wavBase64},{timeout:18000});
        if (stopped || token !== revision) return;
        audioId = result.audioId;
        audioEl.src = 'data:audio/wav;base64,'+wavBase64;
        audioEl.hidden = false;
        synthStatus.textContent = '可以试听 · '+result.duration+' 秒';
        buttons();
      } catch (err) {
        if (!stopped && token === revision) synthStatus.textContent = err.message || '无法读取录音。';
      }
    };

    async function generate() {
      const theme = (qs('#storyTheme').value || '').trim();
      if (!theme) { BM.toast('请先输入一个故事主题。', 'err'); return; }
      const picker = qs('#storyModel'), selected = picker.value;
      const provider = ['local','template'].includes(selected) ? selected : 'map';
      const cloudConfirmed = provider === 'map';
      if (cloudConfirmed && !window.confirm('将主题「' + theme + '」和写作提示词发送给 MAP · '+selected+' 生成故事？不发送录音或已有正文。')) return;
      const btn = qs('#storyGenBtn');
      const error = qs('#storyError');
      error.hidden = true;
      const original = textEl.value;
      picker.disabled = btn.disabled = true;
      btn.textContent = '生成中…';
      try {
        const res = await api('/api/story/generate', { theme, provider, model:cloudConfirmed ? selected : undefined, cloudConfirmed },
          { timeout: provider === 'local' ? 165000 : 70000 });
        if (stopped) return;
        if (textEl.value !== original) {
          error.textContent = '正文已被编辑，已保留你的修改。';
          error.hidden = false;
          return;
        }
        textEl.value = res.text || '';
        updateCount();
        qs('#storySource').textContent = `当前来源：${res.source || '已生成'}`;
      } catch (err) {
        if (!stopped) {
          error.textContent = (err.message || '生成故事失败。') + ' 已保留原正文。';
          error.hidden = false;
        }
      } finally {
        picker.disabled = btn.disabled = false;
        btn.textContent = '生成故事';
      }
    }
    qs('#storyGenBtn').onclick = generate;

    qs('#voiceUploadBtn').addEventListener('click', () => qs('#voiceFile').click());
    qs('#voiceFile').addEventListener('change', (ev) => {
      const file = ev.target.files && ev.target.files[0];
      if (!file) return;
      if (file.size > 10 * 1024 * 1024) {
        BM.toast('参考录音请控制在 10 MB 以内。', 'err');
        return;
      }
      const reader = new FileReader();
      reader.onload = async () => {
        const raw = String(reader.result || '');
        const b64 = raw.includes(',') ? raw.split(',')[1] : raw;
        try {
          const info = await api('/api/story/voice', { wavBase64: b64 }, { timeout: 30000 });
          if (stopped) return;
          updateVoice(info);
          invalidate();
          BM.toast('已保存参考录音到本机（未上传云端）。');
        } catch (err) {
          if (!stopped) BM.toast((err && err.message) || '上传参考录音失败。', 'err');
        } finally {
          ev.target.value = '';
        }
      };
      reader.readAsDataURL(file);
    });

    qs('#voiceDelBtn').addEventListener('click', async () => {
      try {
        const info = await api('/api/story/voice', undefined, { method: 'DELETE' });
        if (!stopped) {
          updateVoice(info);
          invalidate();
          BM.toast('已删除本机参考录音。');
        }
      } catch (err) {
        if (!stopped) BM.toast((err && err.message) || '删除失败。', 'err');
      }
    });

    qs('#synthBtn').addEventListener('click', async () => {
      const btn = qs('#synthBtn');
      btn.disabled = true;
      invalidate();
      const token = revision;
      synthStatus.textContent = '正在合成音频…';
      try {
        const res = await api('/api/story/synthesize', {
          text: textEl.value || '晚安',
          mode: currentMode(),
          voiceDesc: qs('#voiceDesc').value || '',
        }, { timeout: 180000 });
        if (stopped || token !== revision) return;
        audioEl.src = 'data:audio/wav;base64,' + res.wavBase64;
        audioEl.hidden = false;
        audioId = res.audioId;
        buttons();
        synthStatus.textContent = `已合成 · ${res.engine || '本机'} · ${res.duration || 0} 秒`;
      } catch (err) {
        if (!stopped) {
          synthStatus.textContent = (err && err.message) || '合成失败。';
          BM.toast(synthStatus.textContent, 'err');
        }
      } finally {
        btn.disabled = false;
      }
    });

    playCamBtn.addEventListener('click', async () => {
      if (!audioId || sending) return;
      audioEl.pause();
      sending = true;
      buttons();
      try {
        const st = await api('/api/story/play', { volume: Number(volEl.value), audioId, epoch }, { timeout: 25000 });
        if (!stopped) {
          pollId++;
          updateSpeaker(st);
          BM.toast(st.demo ? '演示播放已开始。' : '已发送到松果 CAM 播放。');
          clearTimeout(pollTimer);
          pollTimer = setTimeout(pollSpeaker, 1000);
        }
      } catch (err) {
        if (!stopped) BM.toast((err && err.message) || '发送到相机失败。', 'err');
      } finally { sending = false; if (!stopped) buttons(); }
    });

    qs('#stopCamBtn').addEventListener('click', async () => {
      try {
        const st = await api('/api/story/stop', {epoch});
        if (!stopped) {
          pollId++;
          clearTimeout(pollTimer);
          updateSpeaker(st);
          pollTimer = setTimeout(pollSpeaker, 1500);
        }
      } catch (err) {
        if (!stopped) BM.toast((err && err.message) || '停止播放失败。', 'err');
      }
    });

    loadInit();
    return function cleanup() {
      stopped = true;
      audioEl.pause();
      audioEl.removeAttribute('src');
      clearTimeout(pollTimer);
    };
  }

  BM.pages['/story'] = { render };
})();

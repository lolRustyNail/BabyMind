"""Native host deactivation regression with synthetic PTT audio only.

Delivers WM_ACTIVATE to the exact QA-owned HWND, never sends global Alt+Tab.
Tests the real host -> DOM -> audio pipeline, including a delayed start response.
Run: python -m validation.native_focus --host <native exe> --work-dir <new dir>
"""
import argparse
import json
import os
from pathlib import Path
import subprocess
import threading
import time

from validation import native_window as qa


def run(host, work):
    from host_app.ai.service import AIService
    from host_app.demo import DemoDevice
    from host_app.story import StoryManager
    from host_app.service import Service
    from host_app.server import HostServer, STATIC
    work = Path(work).resolve()
    work.mkdir(parents=True, exist_ok=False)
    config = work / "config"; config.mkdir()
    profile = work / "profile"; profile.mkdir()
    os.environ["BABYMIND_CONFIG_DIR"] = str(config)
    os.environ["HF_HUB_OFFLINE"] = os.environ["TRANSFORMERS_OFFLINE"] = "1"
    service = Service(device=DemoDevice(), demo=True,
                      story=StoryManager(directory=config/"story", demo=True),
                      ai=AIService(demo=True, directory=config/"ai", env={}))
    service.poll_once()
    ops = []
    delayed = threading.Event()
    unblock = threading.Event()
    original = service.intercom.talk
    def observed(payload):
        op = payload.get("op")
        ops.append(op)
        response = original(payload)
        if op == "start" and delayed.is_set():
            unblock.wait(3)
        return response
    service.intercom.talk = observed
    server = HostServer(service)
    # Test instrumentation only in this isolated in-memory synthetic server.
    # The production package has no QA bridge or remote-debugging port.
    key = "/qa-focus-step"
    STATIC[key] = ("qa-focus-step", "text/plain")
    server._ui["qa-focus-step"] = b"0"
    server._ui["app.js"] += b"""
;window.addEventListener('load',()=>{
  location.hash='#/nursery';
  navigator.mediaDevices.getUserMedia=()=>Promise.reject(new Error('QA prohibits hardware'));
  let previous='0';
  setInterval(async()=>{
    let cmd;try{cmd=await(await fetch('/qa-focus-step')).text();}catch{return;}
    const b=document.getElementById('talkButton');
    if(!b||b.disabled||cmd===previous||cmd==='0')return;
    previous=cmd;
    const type=cmd.startsWith('hold')?'keydown':'keyup';
    b.dispatchEvent(new KeyboardEvent(type,{key:' ',bubbles:true,cancelable:true}));
  },70);
});
"""
    server.start(); service.start()
    marker = work/"ready"; proc = None
    try:
        env=dict(os.environ)
        env["WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS"]="--mute-audio --autoplay-policy=no-user-gesture-required --disable-background-networking"
        with open(os.devnull,"wb") as silent:
            proc=subprocess.Popen([str(Path(host).resolve()),"--profile",str(profile),"--ready",str(marker),
                "--width","1000","--height","720"],stdin=subprocess.PIPE,stdout=silent,stderr=silent,env=env,
                creationflags=subprocess.CREATE_NO_WINDOW)
            proc.stdin.write((server.url+"\n").encode());proc.stdin.close()
            qa.until(lambda:marker.is_file() and marker.read_text()=="ready",20,"host not ready")
            hwnd=qa.until(lambda:qa.owned_window(proc.pid),6)
            def activation(active):
                qa.check_owner(hwnd,proc.pid)
                response=qa.WP()
                if not qa.send_timeout(hwnd,6,1 if active else 0,0,3,1500,qa.c.byref(response)):
                    raise RuntimeError("WM_ACTIVATE failed")
            def step(s):server._ui["qa-focus-step"]=s.encode()
            activation(True);step("hold1")
            qa.until(lambda:"push" in ops,12,"active synthetic PTT not established")
            activation(False)
            qa.until(lambda:"cancel" in ops,4,"active PTT not cancelled on WM_ACTIVATE loss")
            stop=len(ops);step("release1");time.sleep(.25);activation(True);time.sleep(.7)
            assert len(ops)==stop,(ops,"active session revived")
            prior=list(ops); delayed.set();step("hold2")
            qa.until(lambda:ops[len(prior):]==["start"],7,"delayed synthetic PTT not started")
            activation(False);step("release2");time.sleep(.3)
            activation(True);time.sleep(.15);unblock.set()
            qa.until(lambda:"cancel" in ops[len(prior):],3,"late start not cancelled")
            time.sleep(.7)
            assert ops[len(prior):]==["start","cancel"],ops[len(prior):]
            result={"active_stopped":True,"no_resume_after_reactivation":True,
                    "late_start_ops":ops[len(prior):],"synthetic_active_chunks":prior.count("push"),
                    "scope":"WebView2 with owned HWND WM_ACTIVATE; no physical Alt+Tab or microphone"}
            (work/"result.json").write_text(json.dumps(result,indent=2),encoding="utf8")
            qa.cmd(hwnd,proc.pid,0xf060);assert proc.wait(timeout=8)==0
            print(json.dumps(result))
    finally:
        unblock.set()
        if proc is not None and proc.poll() is None:
            proc.terminate();proc.wait(timeout=6)
        STATIC.pop(key,None);server.close()
if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--host",type=Path,required=True)
    parser.add_argument("--work-dir",type=Path,required=True)
    args=parser.parse_args();run(args.host,args.work_dir)
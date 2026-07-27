"""Minimal Chrome DevTools smoke test for Gravel Rush 3D."""

from __future__ import annotations

import json
import os
import base64
import shutil
import socket
import subprocess
import tempfile
import time
from pathlib import Path

import requests
import websocket


CHROME = Path(r"C:\Program Files\Google\Chrome\Application\chrome.exe")
URL = os.environ.get("GRAVEL_RUSH_URL", "https://madd1in.github.io/gravel-rush-3d/")


def main() -> None:
    game_url = URL
    track_id = os.environ.get("GRAVEL_RUSH_TRACK", "forest")
    mobile = os.environ.get("GRAVEL_RUSH_MOBILE") == "1"
    portrait = os.environ.get("GRAVEL_RUSH_ORIENTATION") == "portrait"
    capture_wrong_way = os.environ.get("GRAVEL_RUSH_CAPTURE_WRONG_WAY") == "1"
    server_proc = None
    if os.environ.get("GRAVEL_RUSH_LOCAL") == "1":
        with socket.socket() as probe:
            probe.bind(("127.0.0.1", 0))
            server_port = probe.getsockname()[1]
        game_url = f"http://127.0.0.1:{server_port}/"
        server_proc = subprocess.Popen(
            ["python", "-m", "http.server", str(server_port), "--bind", "127.0.0.1"],
            cwd=Path(__file__).resolve().parent.parent,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            creationflags=subprocess.CREATE_NO_WINDOW,
        )
        for _ in range(40):
            try:
                if requests.get(game_url, timeout=1).status_code == 200:
                    break
            except requests.RequestException:
                time.sleep(0.1)
        else:
            raise RuntimeError("Local test server did not start")
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
    profile = Path(tempfile.mkdtemp(prefix="gravel-rush-smoke-"))
    chrome_args = [
        str(CHROME),
        "--headless=new",
        "--disable-gpu",
        "--no-first-run",
        "--no-default-browser-check",
        "--remote-allow-origins=*",
        f"--remote-debugging-port={port}",
        f"--user-data-dir={profile}",
    ]
    if mobile:
        viewport = "390,844" if portrait else "844,390"
        chrome_args.extend([f"--window-size={viewport}", "--touch-events=enabled", "--force-device-scale-factor=1"])
    else:
        chrome_args.append("--window-size=1280,800")
    chrome_args.append(game_url)
    proc = subprocess.Popen(
        chrome_args,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        creationflags=subprocess.CREATE_NO_WINDOW,
    )
    ws = None
    try:
        tabs = None
        for _ in range(60):
            try:
                targets = requests.get(f"http://127.0.0.1:{port}/json", timeout=1).json()
                tabs = [target for target in targets if target.get("type") == "page" and target.get("url", "").startswith(game_url)]
                if tabs:
                    break
            except requests.RequestException:
                time.sleep(0.25)
        if not tabs:
            raise RuntimeError("Chrome DevTools did not start")

        ws = websocket.create_connection(tabs[0]["webSocketDebuggerUrl"], timeout=15)
        next_id = 0
        events: list[dict] = []

        def command(method: str, params: dict | None = None) -> dict:
            nonlocal next_id
            next_id += 1
            command_id = next_id
            ws.send(json.dumps({"id": command_id, "method": method, "params": params or {}}))
            while True:
                message = json.loads(ws.recv())
                if message.get("id") == command_id:
                    if message.get("error"):
                        raise RuntimeError(f"CDP {method} failed: {message['error']}")
                    return message
                events.append(message)

        command("Runtime.enable")
        command("Page.enable")
        if mobile:
            width, height = ((390, 844) if portrait else (844, 390))
            command(
                "Emulation.setDeviceMetricsOverride",
                {"width": width, "height": height, "deviceScaleFactor": 1, "mobile": True},
            )
            command("Emulation.setTouchEmulationEnabled", {"enabled": True, "maxTouchPoints": 5})
            command("Page.reload")
        deadline = time.time() + 75
        while time.time() < deadline:
            ready = command(
                "Runtime.evaluate",
                {
                    "expression": "document.readyState === 'complete' && !!document.getElementById('startBtn')",
                    "returnByValue": True,
                },
            )
            if ready.get("result", {}).get("result", {}).get("value") is True:
                break
            time.sleep(0.25)

        if time.time() >= deadline:
            details = command(
                "Runtime.evaluate",
                {
                    "expression": "JSON.stringify({href:location.href,ready:document.readyState,title:document.title,start:!!document.getElementById('startBtn'),three:typeof THREE,gameState:typeof state})",
                    "returnByValue": True,
                },
            )
            raise RuntimeError(f"Game page did not load: {game_url} {details}")

        command(
            "Runtime.evaluate",
            {"expression": f"selectedTrackId={json.dumps(track_id)};document.getElementById('startBtn').click()"},
        )
        time.sleep(8)
        ws.settimeout(35)
        if mobile:
            controls = command(
                "Runtime.evaluate",
                {
                    "expression": "(()=>{const b=document.getElementById('tLeft');b.dispatchEvent(new PointerEvent('pointerdown',{pointerId:41,bubbles:true}));const down=touch.left&&b.classList.contains('pressed');b.dispatchEvent(new PointerEvent('pointerup',{pointerId:41,bubbles:true}));return down&&!touch.left&&!b.classList.contains('pressed');})()",
                    "returnByValue": True,
                },
            )
            if controls.get("result", {}).get("result", {}).get("value") is not True:
                raise RuntimeError(f"Mobile control press/release failed: {controls}")
            print("mobileControls=passed")
        wrong_way = command(
            "Runtime.evaluate",
            {
                "expression": "(()=>{const i=player.trackIndex,d=trackDirs[i],old={vx:player.vx,vz:player.vz,t:player.wrongWayTimer,a:player.wrongWayActive};player.wrongWayTimer=0;player.wrongWayActive=false;document.getElementById('wrongWay').classList.remove('show');player.vx=-d.x*16;player.vz=-d.z*16;updateWrongWayState(player,1.1);const shown=player.wrongWayActive&&document.getElementById('wrongWay').classList.contains('show');player.vx=d.x*16;player.vz=d.z*16;updateWrongWayState(player,1);const cleared=!player.wrongWayActive&&!document.getElementById('wrongWay').classList.contains('show');player.vx=old.vx;player.vz=old.vz;player.wrongWayTimer=old.t;player.wrongWayActive=old.a;document.getElementById('wrongWay').classList.toggle('show',old.a);return shown&&cleared;})()",
                "returnByValue": True,
            },
        )
        if wrong_way.get("result", {}).get("result", {}).get("value") is not True:
            raise RuntimeError(f"Wrong-way warning trigger/recovery failed: {wrong_way}")
        print("wrongWayWarning=passed")
        if capture_wrong_way:
            command("Runtime.evaluate", {"expression": "document.getElementById('wrongWay').classList.add('show')"})
        result = command(
            "Runtime.evaluate",
            {
                "expression": "JSON.stringify((()=>{const rect=id=>{const r=document.getElementById(id).getBoundingClientRect();return{x:Math.round(r.x),y:Math.round(r.y),w:Math.round(r.width),h:Math.round(r.height)}};const overlap=(a,b)=>a.x<b.x+b.w&&a.x+a.w>b.x&&a.y<b.y+b.h&&a.y+a.h>b.y;const right=rect('tRight'),oil=rect('tOil');return{state,track:currentTrackCfg&&currentTrackCfg.id,cars:cars.length,hasPlayer:!!player,isTouch,touchHidden:document.getElementById('touch').classList.contains('hidden'),menuHidden:document.getElementById('menu').classList.contains('hidden'),countdownHidden:document.getElementById('countdown').classList.contains('hidden'),music:audioMgr.musicAudio.currentSrc,cityTileReady:cityGroundAtlas.complete,cityPropsReady:cityPropsAtlas.complete,rallyTileReady:rallySurfaceAtlas.complete,vehicleDetailReady:vehicleDetailAtlas.complete,vehicleOpticsReady:vehicleOpticsAtlas.complete,racewayLandmarksReady:racewayLandmarksAtlas.complete,wrongWayElement:!!document.getElementById('wrongWay'),cameraDistance:Number(camera.position.distanceTo(player.pos).toFixed(2)),landscapeHalf:LANDSCAPE_HALF,landscapeBaseReady:worldGroup.children.some(x=>x.userData&&x.userData.landscapeBase),raceLandmarkCount,viewport:{w:innerWidth,h:innerHeight},rightOilOverlap:overlap(right,oil),rightButton:right,oilButton:oil}})())",
                "returnByValue": True,
            },
        )
        evaluated = result.get("result", {})
        if evaluated.get("exceptionDetails"):
            print(json.dumps(evaluated["exceptionDetails"], indent=2))
            raise SystemExit(1)
        result_value = evaluated.get("result", {}).get("value", "no result")
        print(result_value)
        state_payload = json.loads(result_value)
        if state_payload.get("cameraDistance", 99) > 8.5:
            raise RuntimeError(f"Chase camera is too far from the car: {state_payload['cameraDistance']}")
        if not state_payload.get("landscapeBaseReady") or state_payload.get("landscapeHalf", 0) < 120:
            raise RuntimeError(f"Expanded landscape did not initialize: {state_payload}")
        if state_payload.get("raceLandmarkCount", 0) < 6 or not state_payload.get("racewayLandmarksReady"):
            raise RuntimeError(f"Raceway landmarks did not initialize: {state_payload}")

        screenshot_path = os.environ.get("GRAVEL_RUSH_SCREENSHOT")
        if screenshot_path:
            shot = command("Page.captureScreenshot", {"format": "png", "captureBeyondViewport": False})
            Path(screenshot_path).write_bytes(base64.b64decode(shot["result"]["data"]))
            print(f"screenshot={screenshot_path}")

        errors = []
        for event in events:
            method = event.get("method")
            if method == "Runtime.exceptionThrown":
                details = event["params"]["exceptionDetails"]
                errors.append(details.get("exception", {}).get("description") or details.get("text"))
            elif method == "Runtime.consoleAPICalled" and event["params"].get("type") == "error":
                errors.append(" ".join(str(arg.get("value", arg.get("description", ""))) for arg in event["params"]["args"]))
        if errors:
            print("Browser errors:")
            print("\n".join(errors))
            raise SystemExit(1)
    finally:
        if ws:
            ws.close()
        proc.terminate()
        try:
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            proc.kill()
        if profile.exists():
            shutil.rmtree(profile, ignore_errors=True)
        if server_proc:
            server_proc.terminate()
            try:
                server_proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                server_proc.kill()


if __name__ == "__main__":
    main()

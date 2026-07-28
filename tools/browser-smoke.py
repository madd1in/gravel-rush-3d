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
    capture_jump = os.environ.get("GRAVEL_RUSH_CAPTURE_JUMP") == "1"
    check_all_tracks = os.environ.get("GRAVEL_RUSH_CHECK_ALL_TRACKS") == "1"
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
                    "expression": "document.readyState !== 'loading' && !!document.getElementById('startBtn') && typeof THREE === 'object' && typeof state === 'string'",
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
        time.sleep(float(os.environ.get("GRAVEL_RUSH_WAIT", "8")))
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
                "expression": "(()=>{const i=player.trackIndex,d=trackDirs[i],old={vx:player.vx,vz:player.vz,l:player.lateral,t:player.wrongWayTimer,a:player.wrongWayActive};player.lateral=0;player.wrongWayTimer=0;player.wrongWayActive=false;document.getElementById('wrongWay').classList.remove('show');player.vx=-d.x*16;player.vz=-d.z*16;updateWrongWayState(player,1.1);const shown=player.wrongWayActive&&document.getElementById('wrongWay').classList.contains('show');player.vx=d.x*16;player.vz=d.z*16;updateWrongWayState(player,1);const cleared=!player.wrongWayActive&&!document.getElementById('wrongWay').classList.contains('show');player.vx=old.vx;player.vz=old.vz;player.lateral=old.l;player.wrongWayTimer=old.t;player.wrongWayActive=old.a;document.getElementById('wrongWay').classList.toggle('show',old.a);return shown&&cleared;})()",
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
                "expression": "JSON.stringify((()=>{const rect=id=>{const r=document.getElementById(id).getBoundingClientRect();return{x:Math.round(r.x),y:Math.round(r.y),w:Math.round(r.width),h:Math.round(r.height)}};const overlap=(a,b)=>a.x<b.x+b.w&&a.x+a.w>b.x&&a.y<b.y+b.h&&a.y+a.h>b.y;const meshCount=o=>{let n=0;o.traverse(x=>{if(x.isMesh&&x.visible)n++});return n};const right=rect('tRight'),oil=rect('tOil'),aiMeshes=cars.filter(c=>!c.isPlayer).map(c=>meshCount(c.mesh));return{state,track:currentTrackCfg&&currentTrackCfg.id,cars:cars.length,hasPlayer:!!player,isTouch,touchHidden:document.getElementById('touch').classList.contains('hidden'),menuHidden:document.getElementById('menu').classList.contains('hidden'),countdownHidden:document.getElementById('countdown').classList.contains('hidden'),music:audioMgr.musicAudio.currentSrc,cityTileReady:cityGroundAtlas.complete,cityPropsReady:cityPropsAtlas.complete,rallyTileReady:rallySurfaceAtlas.complete,vehicleDetailReady:vehicleDetailAtlas.complete,vehicleOpticsReady:vehicleOpticsAtlas.complete,performanceDetailReady:performanceDetailAtlas.complete,dreamcastArcadeReady:dreamcastArcadeAtlas.complete,snowPerformanceReady:snowPerformanceAtlas.complete,racewayLandmarksReady:racewayLandmarksAtlas.complete,biomeFoliageReady:biomeFoliageAtlas.complete,wrongWayElement:!!document.getElementById('wrongWay'),cameraDistance:Number(camera.position.distanceTo(player.pos).toFixed(2)),cameraGroundGap:Number(cameraGroundGap.toFixed(2)),landscapeHalf:landscapeHalfActive,landscapeBaseReady:worldGroup.children.some(x=>x.userData&&x.userData.landscapeBase),safeTerrainReady:worldGroup.children.some(x=>x.userData&&x.userData.safeTerrain),roadUndersideReady:worldGroup.children.some(x=>x.userData&&x.userData.roadUnderside),trackBuildMs,trackClearance:trackClearanceStats,terrainCorridor:terrainCorridorStats,terrainCarves:terrainCarveCount,sceneryRejects:sceneryRejectCount,mountainInstances:mountainInstanceCount,mountainClearance:mountainClearanceMin,raceLandmarkCount,actionSetpieceCount,arcadeSectionCount,jumpZoneCount:jumpZones.length,jumpSlopeMin:Number(Math.min(...jumpZones.map(z=>z.launchSlope||0)).toFixed(3)),vegetationInstanceCount,airPhysicsReady:typeof player.airVelY==='number',landingPhysicsReady:typeof player.landingCompression==='number',driftAssistReady:typeof player.driftAssist==='number',speedFxReady:!!document.getElementById('speedlines'),windAudioReady:!!audioMgr.windGain,playerMeshes:meshCount(player.mesh),aiMeshMax:Math.max(...aiMeshes),groundingOffset:Number((player.mesh.position.y-player.pos.y).toFixed(3)),drawCalls:renderer.info.render.calls,triangles:renderer.info.render.triangles,pixelRatio:renderer.getPixelRatio(),shadowEnabled:renderer.shadowMap.enabled,frameTimeAvg:Number(frameTimeAvg.toFixed(2)),qualityAdjustments,viewport:{w:innerWidth,h:innerHeight},rightOilOverlap:overlap(right,oil),rightButton:right,oilButton:oil}})())",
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
        if state_payload.get("track") == "snow" and state_payload.get("landscapeHalf", 0) < 400:
            raise RuntimeError(f"Snow landscape is still too narrow: {state_payload}")
        if state_payload.get("track") in ("snow", "ice") and not state_payload.get("roadUndersideReady"):
            raise RuntimeError(f"Cold-weather road underside did not initialize: {state_payload}")
        if state_payload.get("cameraGroundGap", -99) < 0.45:
            raise RuntimeError(f"Downhill road or camera clearance did not initialize: {state_payload}")
        clearance = state_payload.get("trackClearance", {})
        if not state_payload.get("safeTerrainReady") or clearance.get("roadConflicts", 1) != 0 or clearance.get("minCenterline", 0) < 20:
            raise RuntimeError(f"Track or terrain clearance is unsafe: {state_payload}")
        if state_payload.get("track") == "forest" and state_payload.get("terrainCarves", 0) < 1:
            raise RuntimeError(f"Forest terrain clearance did not carve overlapping landscape: {state_payload}")
        if state_payload.get("terrainCorridor", {}).get("intrusions", 1) != 0:
            raise RuntimeError(f"Terrain still protrudes into the road corridor: {state_payload}")
        expected_mountains = 12 if state_payload.get("isTouch") else 24
        if state_payload.get("mountainInstances", 0) < expected_mountains or state_payload.get("mountainClearance", 0) < 44:
            raise RuntimeError(f"Background hills entered the track corridor: {state_payload}")
        if state_payload.get("raceLandmarkCount", 0) < 6 or not state_payload.get("racewayLandmarksReady"):
            raise RuntimeError(f"Raceway landmarks did not initialize: {state_payload}")
        if state_payload.get("jumpZoneCount", 0) < 3 or not state_payload.get("airPhysicsReady"):
            raise RuntimeError(f"Jump system did not initialize: {state_payload}")
        if state_payload.get("vegetationInstanceCount", 0) < 100 or not state_payload.get("biomeFoliageReady"):
            raise RuntimeError(f"Vegetation pass did not initialize: {state_payload}")
        if state_payload.get("actionSetpieceCount", 0) < 4 or state_payload.get("arcadeSectionCount", 0) < 2 or not state_payload.get("performanceDetailReady") or not state_payload.get("dreamcastArcadeReady") or not state_payload.get("snowPerformanceReady"):
            raise RuntimeError(f"Action setpieces or performance atlas did not initialize: {state_payload}")
        if state_payload.get("jumpSlopeMin", 0) < 0.075 or not state_payload.get("landingPhysicsReady"):
            raise RuntimeError(f"Ramp-coupled jump physics did not initialize: {state_payload}")
        if state_payload.get("groundingOffset", 0) > -0.04:
            raise RuntimeError(f"Vehicle grounding offset was not applied: {state_payload}")
        if state_payload.get("isTouch") and (state_payload.get("shadowEnabled") or state_payload.get("aiMeshMax", 99) > 24 or state_payload.get("playerMeshes", 999) > 68):
            raise RuntimeError(f"Mobile rendering budget was exceeded: {state_payload}")
        draw_call_budget = 300 if state_payload.get("isTouch") else 400
        if state_payload.get("drawCalls", 9999) > draw_call_budget or state_payload.get("triangles", 999999) > 70000:
            raise RuntimeError(f"Scene rendering budget was exceeded: {state_payload}")
        if not state_payload.get("driftAssistReady") or not state_payload.get("speedFxReady") or not state_payload.get("windAudioReady"):
            raise RuntimeError(f"Driving feel systems did not initialize: {state_payload}")

        evolution = command(
            "Runtime.evaluate",
            {
                "expression": "JSON.stringify((()=>{const hills=worldGroup.children.find(x=>x.userData&&x.userData.backgroundHills);return{alpineWeatherReady:alpineWeatherAtlas.complete&&alpineWeatherAtlas.naturalWidth>0,alpineArchitectureReady:alpineArchitectureAtlas.complete&&alpineArchitectureAtlas.naturalWidth>0,terrainClosure:terrainClosureStats,mountainShape:hills&&hills.userData.mountainShape,weatherEffectsReady:!!weatherSnowPoints&&!!weatherRainLines,weatherDrops:weatherDrops.length,roadWeatherReady:!!activeRoadMaterial,landscapeHalf:landscapeHalfActive,tunnelSections:tunnelSectionCount,underpasses:underpassCount,alpineBuildings:alpineBuildingCount,alpineTrees:alpineTreeCount,hotelReady:worldGroup.children.some(x=>x.userData&&x.userData.alpineHotel)}})())",
                "returnByValue": True,
            },
        )
        evolution_payload = json.loads(evolution.get("result", {}).get("result", {}).get("value", "{}"))
        print(f"evolution={json.dumps(evolution_payload)}")
        if not evolution_payload.get("alpineWeatherReady") or not evolution_payload.get("alpineArchitectureReady") or not evolution_payload.get("weatherEffectsReady") or not evolution_payload.get("roadWeatherReady"):
            raise RuntimeError(f"Alpine weather assets or effects did not initialize: {evolution_payload}")
        if evolution_payload.get("weatherDrops", 0) < (160 if state_payload.get("isTouch") else 400):
            raise RuntimeError(f"Weather particle pool is incomplete: {evolution_payload}")
        if state_payload.get("track") in ("snow", "ice"):
            closure = evolution_payload.get("terrainClosure", {})
            if not closure.get("closed") or closure.get("maxCrossGrade", 999) > 0.34 or evolution_payload.get("mountainShape") != "ridge":
                raise RuntimeError(f"Cold-weather terrain is not grounded naturally: {evolution_payload}")
            min_tunnel = 5 if state_payload.get("isTouch") else 8
            min_trees = 300 if state_payload.get("isTouch") else 520
            min_buildings = 3 if state_payload.get("isTouch") else 5
            if evolution_payload.get("tunnelSections", 0) < min_tunnel or evolution_payload.get("underpasses", 0) < 1:
                raise RuntimeError(f"Alpine tunnel or underpass set pieces are missing: {evolution_payload}")
            if evolution_payload.get("alpineBuildings", 0) < min_buildings or not evolution_payload.get("hotelReady"):
                raise RuntimeError(f"Alpine hotel or chalet cluster is incomplete: {evolution_payload}")
            if evolution_payload.get("alpineTrees", 0) < min_trees:
                raise RuntimeError(f"Alpine vegetation is still too sparse: {evolution_payload}")

        weather_test = command(
            "Runtime.evaluate",
            {
                "expression": "JSON.stringify((()=>{const samples=[];for(const p of[0,0.46,0.92]){weatherState.forcedProgress=p;updateWeather(3);renderer.render(scene,camera);samples.push({p,stage:weatherState.stage,storm:Number(weatherState.storm.toFixed(2)),precip:Number(weatherState.precip.toFixed(2)),night:Number(weatherState.night.toFixed(2)),lightning:Number(weatherState.lightning.toFixed(2)),fogFar:Number(scene.fog.far.toFixed(1)),precipVisible:weatherSnowPoints.visible||weatherRainLines.visible,nightCloud:!!weatherCloudNight&&weatherCloudNight.visible,drawCalls:renderer.info.render.calls,triangles:renderer.info.render.triangles})}weatherState.forcedProgress=null;updateWeather(3);return samples})())",
                "returnByValue": True,
            },
        )
        weather_payload = json.loads(weather_test.get("result", {}).get("result", {}).get("value", "[]"))
        print(f"weatherEvolution={json.dumps(weather_payload)}")
        if len(weather_payload) != 3:
            raise RuntimeError(f"Weather timeline did not produce three stages: {weather_payload}")
        clear, storm, night = weather_payload
        if clear.get("stage") != 0 or clear.get("storm", 1) > 0.06 or clear.get("night", 1) > 0.06:
            raise RuntimeError(f"Opening weather is not clear daylight: {weather_payload}")
        if storm.get("stage") != 1 or storm.get("precip", 0) < 0.8 or not storm.get("precipVisible"):
            raise RuntimeError(f"Mid-race precipitation did not develop: {weather_payload}")
        if night.get("stage") != 2 or night.get("storm", 0) < 0.95 or night.get("night", 0) < 0.95 or night.get("lightning", 0) < 0.95 or not night.get("nightCloud"):
            raise RuntimeError(f"Final-lap night thunderstorm did not develop: {weather_payload}")
        weather_draw_budget = 300 if state_payload.get("isTouch") else 400
        if night.get("drawCalls", 9999) > weather_draw_budget or night.get("triangles", 999999) > 70000:
            raise RuntimeError(f"Night storm exceeded the rendering budget: {weather_payload}")

        if state_payload.get("track") in ("snow", "ice"):
            downhill = command(
                "Runtime.evaluate",
                {
                    "expression": "JSON.stringify((()=>{const n=trackPoints.length;const slopes=trackPoints.map((p,i)=>{const q=trackPoints[(i+5)%n],run=Math.max(1,Math.hypot(q.x-p.x,q.z-p.z));return{i,grade:(q.y-p.y)/run}}).sort((a,b)=>a.grade-b.grade).slice(0,10);let minGap=999,worst=null;camMode=0;for(const s of slopes){const i=s.i,p=trackPoints[i],d=trackDirs[i];player.pos.copy(p);player.pos.y+=0.05;player.roadY=p.y;player.groundY=p.y;player.trackIndex=i;player.angle=trackYaws[i];player.vx=d.x*34;player.vz=d.z*34;player.fSpeed=34;player.latSpeed=0;player.lateral=0;player.onRoad=true;player.airborne=false;player.steerSmooth=0;player.driftAssist=0;camYaw=player.angle;camera.position.set(p.x-d.x*6.4,p.y+3,p.z-d.z*6.4);for(let f=0;f<12;f++)updateCamera(1/60);if(cameraGroundGap<minGap){minGap=cameraGroundGap;worst=s}}return{minGap:Number(minGap.toFixed(2)),worstIndex:worst.i,worstGrade:Number(worst.grade.toFixed(3))}})())",
                    "returnByValue": True,
                },
            )
            downhill_payload = json.loads(downhill.get("result", {}).get("result", {}).get("value", "{}"))
            print(f"downhillCamera={json.dumps(downhill_payload)}")
            if downhill_payload.get("minGap", -99) < 1.05:
                raise RuntimeError(f"Camera clipped into a steep downhill section: {downhill_payload}")

        screenshot_path = os.environ.get("GRAVEL_RUSH_SCREENSHOT")
        if screenshot_path:
            alpine_preview = os.environ.get("GRAVEL_RUSH_ALPINE_PREVIEW")
            if alpine_preview:
                preview_fraction = {"tunnel": 0.29, "hotel": 0.45, "bridge": 0.57}.get(alpine_preview, 0.29)
                preview_offset = {"tunnel": -13, "hotel": -8, "bridge": -11}.get(alpine_preview, -13)
                command(
                    "Runtime.evaluate",
                    {
                        "expression": f"(()=>{{const n=trackPoints.length,idx=(pickStructureIndex({preview_fraction})+({preview_offset})+n)%n,p=trackPoints[idx];player.pos.copy(p);player.pos.y+=0.05;player.angle=trackYaws[idx];player.vx=player.vz=0;player.fSpeed=0;player.trackIndex=idx;updateCarVisual(player,0.016);for(let i=0;i<18;i++)updateCamera(0.12);renderer.render(scene,camera)}})()"
                    },
                )
            weather_preview = os.environ.get("GRAVEL_RUSH_WEATHER_PREVIEW")
            if weather_preview:
                preview_value = max(0.0, min(1.0, float(weather_preview)))
                command(
                    "Runtime.evaluate",
                    {"expression": f"weatherState.forcedProgress={preview_value};updateWeather(3);renderer.render(scene,camera)"},
                )
            if capture_jump:
                launched = command(
                    "Runtime.evaluate",
                    {
                        "expression": "(()=>{const z=jumpZones[0],p=trackPoints[z.index],d=trackDirs[z.index];player.pos.set(p.x,p.y+0.05,p.z);player.trackIndex=z.index;player.angle=trackYaws[z.index];player.vx=d.x*38;player.vz=d.z*38;player.airborne=false;player.airtime=0;player.airVelY=0;player.jumpCooldown=0;camYaw=player.angle;camera.position.set(p.x-d.x*6.4,p.y+3.1,p.z-d.z*6.4);updateTrackInfo(player,1/60,true);return player.airborne})()",
                        "returnByValue": True,
                    },
                )
                if launched.get("result", {}).get("result", {}).get("value") is not True:
                    raise RuntimeError(f"Jump preview did not launch: {launched}")
                time.sleep(0.28)
            shot = command("Page.captureScreenshot", {"format": "png", "captureBeyondViewport": False})
            Path(screenshot_path).write_bytes(base64.b64decode(shot["result"]["data"]))
            print(f"screenshot={screenshot_path}")
            if weather_preview:
                command("Runtime.evaluate", {"expression": "weatherState.forcedProgress=null;updateWeather(3)"})

        mechanics = command(
            "Runtime.evaluate",
            {
                "expression": "JSON.stringify((()=>{const input={throttle:1,brake:0,steer:1,handbrake:true,boost:false,oil:false};const c={isPlayer:false,spinTime:0,phase:0,steerSmooth:0,throttleSmooth:1,angle:0,vx:0,vz:36,fSpeed:36,latSpeed:0,baseMaxSpeed:62,boostMaxSpeed:92,enginePower:46,brakePower:55,reversePower:14,reverseMax:12,steerRate:3.3,boost:100,tempBoostTime:0,shieldTime:0,onRoad:true,slope:0,boostPrevPhys:false,dirt:0,pitchAccel:0,pos:new THREE.Vector3(),airborne:false,driftAssist:0};for(let i=0;i<36;i++)updateCarPhysics(c,{...input},1/60);const driftSlip=Number(Math.abs(c.latSpeed).toFixed(2)),driftAssist=Number(c.driftAssist.toFixed(2)),driftYawDeg=Number((Math.abs(c.angle)*180/Math.PI).toFixed(1));const air={...c,airborne:true,onRoad:true,angle:0,vx:9,vz:34,latSpeed:9,fSpeed:34,steerSmooth:0,throttleSmooth:0,boostPrevPhys:false};updateCarPhysics(air,{throttle:0,brake:0,steer:0,handbrake:false,boost:false,oil:false},1/60);const airLatRetention=Number((Math.abs(air.latSpeed)/9).toFixed(3));const zone=jumpZones[0],p=trackPoints[zone.index],d=trackDirs[zone.index],j={pos:new THREE.Vector3(p.x,p.y+0.05,p.z),trackIndex:zone.index,vx:d.x*32,vz:d.z*32,onRoad:true,jumpCooldown:0,airborne:false,airtime:0,airVelY:0,checkpoints:new Array(8).fill(false),lastProgress:0,lap:0,finished:false,gradient:0};updateTrackInfo(j,1/60);const jumpTriggered=j.airborne,jumpVelocity=j.airVelY;let maxJumpGap=0;for(let i=0;i<120&&j.airborne;i++){j.pos.x+=j.vx/60;j.pos.z+=j.vz/60;updateTrackInfo(j,1/60);maxJumpGap=Math.max(maxJumpGap,j.pos.y-j.groundY)}return{driftSlip,driftAssist,driftYawDeg,airLatRetention,jumpTriggered,jumpVelocity:Number(jumpVelocity.toFixed(2)),jumpLanded:jumpTriggered&&!j.airborne,maxJumpGap:Number(maxJumpGap.toFixed(2))}})())",
                "returnByValue": True,
            },
        )
        mechanics_value = mechanics.get("result", {}).get("result", {}).get("value", "{}")
        mechanics_payload = json.loads(mechanics_value)
        print(f"mechanics={mechanics_value}")
        if mechanics_payload.get("driftSlip", 0) < 5 or mechanics_payload.get("driftAssist", 0) < 0.8:
            raise RuntimeError(f"Drift assist is too weak: {mechanics_payload}")
        if mechanics_payload.get("driftYawDeg", 999) > 105:
            raise RuntimeError(f"Drift assist spins too aggressively: {mechanics_payload}")
        if mechanics_payload.get("airLatRetention", 0) < 0.97:
            raise RuntimeError(f"Airborne momentum is being damped too aggressively: {mechanics_payload}")
        if not mechanics_payload.get("jumpTriggered") or mechanics_payload.get("jumpVelocity", 0) < 4:
            raise RuntimeError(f"Jump physics did not trigger: {mechanics_payload}")
        if not mechanics_payload.get("jumpLanded") or mechanics_payload.get("maxJumpGap", 0) < 0.5:
            raise RuntimeError(f"Jump did not produce and complete real airtime: {mechanics_payload}")

        handling = command(
            "Runtime.evaluate",
            {
                "expression": "JSON.stringify((()=>{const oldState=state;state='menu';const c={isPlayer:true,spinTime:0,phase:0,steerSmooth:0,throttleSmooth:1,angle:0,vx:0,vz:36,fSpeed:36,latSpeed:0,baseMaxSpeed:62,boostMaxSpeed:92,enginePower:46,brakePower:55,reversePower:14,reverseMax:12,steerRate:3.55,boost:100,tempBoostTime:0,shieldTime:0,onRoad:true,slope:0,boostPrevPhys:false,dirt:0,pitchAccel:0,pos:new THREE.Vector3(),airborne:false,driftAssist:0,trackIndex:0};for(let i=0;i<24;i++)updateCarPhysics(c,{throttle:0,brake:0,steer:0.65,handbrake:false,boost:false,oil:false},1/60);const turnYawDeg=Math.abs(c.angle)*180/Math.PI;for(let i=0;i<10;i++)updateCarPhysics(c,{throttle:0,brake:0,steer:0,handbrake:false,boost:false,oil:false},1/60);state=oldState;return{turnYawDeg:Number(turnYawDeg.toFixed(1)),steerResidual:Number(Math.abs(c.steerSmooth).toFixed(3))}})())",
                "returnByValue": True,
            },
        )
        handling_payload = json.loads(handling.get("result", {}).get("result", {}).get("value", "{}"))
        print(f"handling={json.dumps(handling_payload)}")
        if not 25 <= handling_payload.get("turnYawDeg", 0) <= 70 or handling_payload.get("steerResidual", 1) > 0.08:
            raise RuntimeError(f"Progressive steering response is outside its control window: {handling_payload}")

        storm_handling = command(
            "Runtime.evaluate",
            {
                "expression": "JSON.stringify((()=>{const oldState=state;state='menu';weatherState.forcedProgress=0.92;updateWeather(3);weatherState.gust=2.5;const c={isPlayer:false,spinTime:0,phase:0,steerSmooth:0,throttleSmooth:0,angle:0,vx:0,vz:36,fSpeed:36,latSpeed:0,baseMaxSpeed:62,boostMaxSpeed:92,enginePower:46,brakePower:55,reversePower:14,reverseMax:12,steerRate:3.3,boost:100,tempBoostTime:0,shieldTime:0,onRoad:true,slope:0,boostPrevPhys:false,dirt:0,pitchAccel:0,pos:new THREE.Vector3(),airborne:false,driftAssist:0};updateCarPhysics(c,{throttle:0,brake:0,steer:0,handbrake:false,boost:false,oil:false},1/60);const result={weatherSlip:Number(c.weatherSlip.toFixed(2)),gustLat:Number(Math.abs(c.latSpeed).toFixed(3))};weatherState.forcedProgress=null;updateWeather(3);state=oldState;return result})())",
                "returnByValue": True,
            },
        )
        storm_handling_payload = json.loads(storm_handling.get("result", {}).get("result", {}).get("value", "{}"))
        print(f"stormHandling={json.dumps(storm_handling_payload)}")
        if storm_handling_payload.get("weatherSlip", 0) < 1 or storm_handling_payload.get("gustLat", 0) <= 0:
            raise RuntimeError(f"Storm weather is not affecting vehicle handling: {storm_handling_payload}")

        if check_all_tracks:
            all_tracks = command(
                "Runtime.evaluate",
                {
                    "expression": "JSON.stringify(TRACKS.map(cfg=>{buildTrack(cfg);return{id:cfg.id,buildMs:trackBuildMs,jumps:jumpZones.length,minSlope:Number(Math.min(...jumpZones.map(z=>z.launchSlope||0)).toFixed(3)),vegetation:vegetationInstanceCount,landmarks:raceLandmarkCount,action:actionSetpieceCount,arcade:arcadeSectionCount,clearance:trackClearanceStats.minCenterline,conflicts:trackClearanceStats.roadConflicts,terrainIntrusions:terrainCorridorStats.intrusions,terrainCarves:terrainCarveCount,sceneryRejects:sceneryRejectCount,mountains:mountainInstanceCount,mountainClearance:mountainClearanceMin}}))",
                    "returnByValue": True,
                },
            )
            all_tracks_value = all_tracks.get("result", {}).get("result", {}).get("value", "[]")
            all_tracks_payload = json.loads(all_tracks_value)
            print(f"allTracks={all_tracks_value}")
            if len(all_tracks_payload) != 7 or any(
                track.get("jumps", 0) < 3
                or track.get("vegetation", 0) < 100
                or track.get("landmarks", 0) < 6
                or track.get("action", 0) < 4
                or track.get("arcade", 0) < 2
                or track.get("minSlope", 0) < 0.075
                or track.get("clearance", 0) < 20
                or track.get("conflicts", 1) != 0
                or track.get("terrainIntrusions", 1) != 0
                or track.get("mountains", 0) < (12 if mobile else 24)
                or track.get("mountainClearance", 0) < 44
                for track in all_tracks_payload
            ):
                raise RuntimeError(f"A track failed the environment checks: {all_tracks_payload}")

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

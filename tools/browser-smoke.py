"""Minimal Chrome DevTools smoke test for Gravel Rush 3D."""

from __future__ import annotations

import json
import os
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
    proc = subprocess.Popen(
        [
            str(CHROME),
            "--headless=new",
            "--disable-gpu",
            "--no-first-run",
            "--no-default-browser-check",
            "--remote-allow-origins=*",
            f"--remote-debugging-port={port}",
            f"--user-data-dir={profile}",
            game_url,
        ],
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
        result = command(
            "Runtime.evaluate",
            {
                "expression": "JSON.stringify({state,track:currentTrackCfg&&currentTrackCfg.id,cars:cars.length,hasPlayer:!!player,menuHidden:document.getElementById('menu').classList.contains('hidden'),countdownHidden:document.getElementById('countdown').classList.contains('hidden'),music:audioMgr.musicAudio.currentSrc,cityTileReady:cityGroundAtlas.complete,cityPropsReady:cityPropsAtlas.complete})",
                "returnByValue": True,
            },
        )
        evaluated = result.get("result", {})
        if evaluated.get("exceptionDetails"):
            print(json.dumps(evaluated["exceptionDetails"], indent=2))
            raise SystemExit(1)
        print(evaluated.get("result", {}).get("value", "no result"))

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

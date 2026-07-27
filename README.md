# Gravel Rush 3D

Ein browserbasiertes 3D-Rennspiel mit Three.js. Three.js wird lokal mitgeliefert, damit das Spiel nicht von einem externen CDN abhängt.

## Spielen

Die veröffentlichte Version läuft unter [madd1in.github.io/gravel-rush-3d](https://madd1in.github.io/gravel-rush-3d/).

Für einen lokalen Start:

```powershell
python -m http.server 8000
```

Danach `http://localhost:8000` öffnen.

## Assets

- Streckenspezifische MP3-Hintergrundmusik für Wald, Schnee/Eis, Wüste, Neon und Schlamm
- Stadt-Texturatlas für Fahrbahn, Pflaster und Randflächen der Neon-Strecke
- Stadt-Requisiten aus einem Sprite-Atlas entlang der Neon-Strecke
- Generierter 2×2-Rallye-Atlas für Waldschotter, Wüstenerde, Schlamm und Schnee/Eis

Die Rally Edition ergänzt außerdem Safe-Area-fähige mobile Daumensteuerung, eine ruhigere dynamische Chase-Kamera, geschwindigkeitsabhängige Lenkung und detailliertere Fahrzeugvarianten.

## Steuerung

- `WASD` oder Pfeiltasten: Lenken, Gas und Bremse
- `Leertaste`: Driften
- `Umschalt`: Boost
- `E`: Ölspur
- `C`: Kamera wechseln
- `P` oder `Esc`: Pause
- `R`: Neustart

Das Spiel unterstützt außerdem Touch-Steuerung auf Mobilgeräten.

## Browser-Smoke-Test

```powershell
python -m pip install -r requirements-dev.txt
$env:GRAVEL_RUSH_LOCAL='1'
python tools/browser-smoke.py
```

"""Find photographer-flash frames in a render (a white band or full white hit lasting 1-2 frames).
  vpy film_flashes.py RENDER.mp4 [threshold=14]      (decodes the whole file: run it on a proxy-size render)
Prints time + strength. LOOK at each hit: party lights also trigger it. Fix by slipping the clip past the flash."""
import sys
import cv2
v = cv2.VideoCapture(sys.argv[1]); th = float(sys.argv[2]) if len(sys.argv) > 2 else 14
fps = v.get(cv2.CAP_PROP_FPS); p = []
while True:
    ok, f = v.read()
    if not ok: break
    g = cv2.resize(cv2.cvtColor(f, cv2.COLOR_BGR2GRAY), (32, 12)).astype(float)
    p.append(g.reshape(4, -1).mean(1))          # 4 horizontal bands: rolling shutter flashes fill only some
for k in range(1, len(p) - 1):
    d = max(p[k][i] - max(p[k - 1][i], p[k + 1][i]) for i in range(4))
    if d > th: print(f"{int(k / fps // 60)}:{k / fps % 60:05.2f}  +{d:.0f}")

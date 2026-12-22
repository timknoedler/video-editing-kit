#!/usr/bin/env python3
"""Lock a performance match cut: same two people, same framing on both sides of every cut.

Measures the performers' heads straight from the SOURCE media (no render needed) at the first and last frames of every
dialogue clip in an xml_from_spec spec (plus samples in between), then solves Premiere Motion keyframes per clip
(uniform Scale + Position, linear) so that at every clip end both people land on ONE template:
  - duo midpoint (between the two people's face centres; face mesh every 5 frames + head tracking on every frame) on the sequence centre line, at a common height,
  - one common size: geometric blend of person spacing and face size (forehead-to-chin height, steady when heads turn), so a room shot from farther away
    (smaller faces) is scaled up to match the others,
  - one size per shot (ends lean at most --scale-slack toward their cut), mid-shot Position-only keys (at most 4) where
    camera drift would push the duo more than --tol px off the template.
Scale never drops below what covers the frame; it is capped at --smax (upscale softness).

Usage:
  vpy matchcut_lock.py measure SPEC SEQ OUT_MEAS.json [--media-root DIR]
  matchcut_lock.py solve   SPEC SEQ OUT_MEAS.json OUT_SPEC.json NEW_SEQ [--face-weight 0.7] [--tol 35] [--scale-slack 0.015] [--smax 145]
                           [--hk 3 --vk 8] [--ty 0.49] [--base-scale 127] [--size-gain 1.0]
  matchcut_lock.py verify RENDER.mp4 OUT_SPEC.json NEW_SEQ   (track the duo in a render, report every cut's jump)
  then: xml_from_spec.py OUT_SPEC.json OUT.xml  (dialogue "move" with "keys" -> editable Motion keyframes)
Pixel maths (checked vs Premiere 26.5 renders within 1.5 px): seq_px = (src_px - src_centre) * scale/100 + Position * seq_size,
for media whose displayed size equals the sequence size at 100% (here 3840x2160 rotation-90 clips in a 2160x3840 sequence).
XML center units for that media: h = (PosX - 0.5) * 3, v = (PosY - 0.5) * 8 (--hk/--vk; measured by import + readback).
Needs EXTRAS=ai (mediapipe) and the face model from shot_check.py's header. Built for exactly two people framed side by side.
Source media is only read."""
import json, os, sys, subprocess, argparse
import numpy as np

F = 30000 / 1001      # timeline rate; set_rate() takes it from the spec
MODEL = os.path.expanduser('~/mediapipe_models/face_landmarker.task')      # one manual download, see shot_check.py
EYE_R = [33, 133, 160, 159, 158, 144, 145, 153]       # subject's right eye ring
EYE_L = [362, 263, 387, 386, 385, 373, 374, 380]      # subject's left eye ring


def frames(path, t0, n, W, H):
    """n decoded frames from t0 (autorotated, full source size) as RGB arrays."""
    raw = subprocess.run(['ffmpeg', '-v', 'error', '-ss', f'{t0:.4f}', '-i', path, '-frames:v', str(n), '-f', 'rawvideo',
                          '-pix_fmt', 'rgb24', '-'], capture_output=True).stdout
    k = len(raw) // (W * H * 3)
    return [np.frombuffer(raw, np.uint8, W * H * 3, i * W * H * 3).reshape(H, W, 3) for i in range(k)]


class Eyes:
    def __init__(self):
        import mediapipe as mp, cv2
        from mediapipe.tasks.python import vision, BaseOptions
        self.mp, self.cv2 = mp, cv2
        self.lmk = vision.FaceLandmarker.create_from_options(vision.FaceLandmarkerOptions(
            base_options=BaseOptions(model_asset_path=MODEL), num_faces=4, min_face_detection_confidence=0.3))
        self.clahe = cv2.createCLAHE(2.0, (8, 8))

    def people(self, img, band=(0.25, 0.72)):
        """[(eye_mid_x, eye_mid_y, eye_dist)] per face found, source px. Log footage: CLAHE on luma, 2x tiles over the head band."""
        cv2 = self.cv2; H, W = img.shape[:2]
        yuv = cv2.cvtColor(img, cv2.COLOR_RGB2YUV); yuv[:, :, 0] = self.clahe.apply(yuv[:, :, 0]); img = cv2.cvtColor(yuv, cv2.COLOR_YUV2RGB)
        found = []; T = 520
        for y0 in range(int(H * band[0]), int(H * band[1]) - T // 2, T // 2):
            for x0 in range(0, W - T // 2, T // 2):
                tile = cv2.resize(img[y0:y0 + T, x0:x0 + T], None, fx=2, fy=2)
                th, tw = tile.shape[:2]
                r = self.lmk.detect(self.mp.Image(image_format=self.mp.ImageFormat.SRGB, data=np.ascontiguousarray(tile)))
                for pts in r.face_landmarks:
                    P = np.array([[x0 + p.x * tw / 2, y0 + p.y * th / 2] for p in pts])
                    if P[:, 0].min() < x0 + 2 or P[:, 0].max() > x0 + T - 2 or P[:, 1].min() < y0 + 2 or P[:, 1].max() > y0 + T - 2:
                        continue   # face cut by the tile edge: another tile has it whole
                    m = P.mean(0); fh = float(np.hypot(*(P[152] - P[10])))   # face height holds up when heads turn
                    if not any(abs(m[0] - q[0]) < fh for q in found): found.append((float(m[0]), float(m[1]), fh))
        return found

    def duo(self, img, ratio=(5.0, 8.0)):
        """The two performers: the left/right face pair at a similar height whose spacing is 5-8 face heights
        (skips bystanders in doorways / background)."""
        f = [q for q in self.people(img) if q[2] > 40]
        best = None
        for a in f:
            for b in f:
                if b[0] <= a[0]: continue
                fh = (a[2] + b[2]) / 2; r = np.hypot(b[0] - a[0], b[1] - a[1]) / fh
                if not (ratio[0] <= r <= ratio[1]) or abs(a[1] - b[1]) > 1.5 * fh or abs(a[2] - b[2]) > 0.35 * fh: continue
                sc = abs(r - 6.4) + abs(a[1] - b[1]) / fh - fh / 100
                if best is None or sc < best[0]: best = (sc, a, b)
        return (best[1], best[2]) if best else None


def set_rate(spec):
    global F
    r = float(spec.get('fps', 29.97)); n = round(r); F = n * 1000 / 1001 if abs(r - n * 1000 / 1001) < 0.01 else r
    return F


def clips(spec, seq):
    set_rate(spec)
    D = sorted(spec['sequences'][seq]['dialogue'], key=lambda d: d['at'])
    out = []
    for d in D:
        a = round(d['at'] * F); n = round((d['at'] + d['out'] - d['in']) * F) - a
        out.append(dict(clip=d['clip'], at_f=a, n=n, src_in=d['in']))
    return D, out


def stream(path, t0, n, W, H):
    """Yield n consecutive decoded RGB frames from t0 (one ffmpeg pipe)."""
    pr = subprocess.Popen(['ffmpeg', '-v', 'error', '-ss', f'{t0:.4f}', '-i', path, '-frames:v', str(n), '-f', 'rawvideo',
                           '-pix_fmt', 'rgb24', '-'], stdout=subprocess.PIPE)
    sz = W * H * 3
    for _ in range(n):
        b = pr.stdout.read(sz)
        if len(b) < sz: break
        yield np.frombuffer(b, np.uint8).reshape(H, W, 3)
    pr.stdout.close(); pr.wait()


def track_shot(E, path, t0, n, W, H, step=5):
    """Per-frame head anchors (L, R) + face heights for one shot: face mesh every `step` frames (and the 3 frames at each
    end), template tracking (half res, CLAHE) on every frame in between, forwards and backwards from the best detection."""
    cv2 = E.cv2; G = []; det = {}
    for k, im in enumerate(stream(path, t0, n, W, H)):
        g = cv2.resize(cv2.cvtColor(im, cv2.COLOR_RGB2GRAY), (W // 2, H // 2)); G.append(E.clahe.apply(g))
        if k % step == 0 or k < 3 or k >= n - 3:
            d = E.duo(im)
            if d: det[k] = d
    if not det: return None
    # init: detection nearest the shot middle
    k0 = min(det, key=lambda k: abs(k - len(G) / 2)); tr = {}
    for side in (0, 1):
        x, y, fh = det[k0][side]; half = int(fh * 0.9 / 2) + 6     # half-res template ~1.8 face heights wide
        pos = {k0: (x / 2, y / 2)}
        for direction in (1, -1):
            cx, cy = x / 2, y / 2; tpl = None; k = k0
            while 0 <= k < len(G):
                g = G[k]
                if tpl is None:
                    tpl = g[int(cy) - half:int(cy) + half, int(cx) - half:int(cx) + half].astype(np.float32)
                else:
                    R = 30; xa, ya = int(cx) - half - R, int(cy) - half - R
                    win = g[max(ya, 0):ya + 2 * half + 2 * R, max(xa, 0):xa + 2 * half + 2 * R].astype(np.float32)
                    if win.shape[0] > tpl.shape[0] and win.shape[1] > tpl.shape[1]:
                        res = cv2.matchTemplate(win, tpl, cv2.TM_CCOEFF_NORMED); _, _, _, mx = cv2.minMaxLoc(res)
                        cx = max(xa, 0) + mx[0] + half; cy = max(ya, 0) + mx[1] + half
                    if k in det and abs(det[k][side][0] / 2 - cx) < half:  # pull toward a fresh detection
                        cx = 0.5 * cx + 0.5 * det[k][side][0] / 2; cy = 0.5 * cy + 0.5 * det[k][side][1] / 2
                    new = g[int(cy) - half:int(cy) + half, int(cx) - half:int(cx) + half].astype(np.float32)
                    if new.shape == tpl.shape: tpl = 0.85 * tpl + 0.15 * new
                pos[k] = (cx, cy); k += direction
        tr[side] = pos
    fh = [float(np.median([d[s][2] for d in det.values()])) for s in (0, 1)]
    pts = [[k, [[tr[0][k][0] * 2, tr[0][k][1] * 2, fh[0]], [tr[1][k][0] * 2, tr[1][k][1] * 2, fh[1]]]] for k in range(len(G))]
    return pts, len(det)


def measure(args):
    spec = json.load(open(args.spec)); root = args.media_root or spec['media_root']
    D, C = clips(spec, args.seq); E = Eyes(); res = []
    for i, c in enumerate(C):
        path = os.path.join(root, c['clip']); W, H = _dims(path)
        out = track_shot(E, path, c['src_in'], c['n'], W, H)
        r = dict(i=i, clip=c['clip'], n=c['n'], W=W, H=H, pts=out[0] if out else [], ndet=out[1] if out else 0)
        print(i, c['clip'], 'detections', r['ndet'], 'frames', len(r['pts']), flush=True); res.append(r)
    json.dump(res, open(args.meas, 'w'))


def _dims(path):
    j = json.loads(subprocess.run(['ffprobe', '-v', 'error', '-select_streams', 'v', '-show_entries', 'stream=width,height:stream_side_data=rotation',
                                   '-of', 'json', path], capture_output=True, text=True).stdout)['streams'][0]
    w, h = j['width'], j['height']; rot = abs(int(next((s.get('rotation', 0) for s in j.get('side_data_list', [])), 0)))
    return (h, w) if rot in (90, 270) else (w, h)


def solve(args):
    spec = json.load(open(args.spec)); M = json.load(open(args.meas))
    seq = spec['sequences'][args.seq]; SW, SH = seq.get('width', spec['width']), seq.get('height', spec['height'])
    D, C = clips(spec, args.seq)

    def feat(d):  # duo midpoint, spacing, mean face height (source px)
        (lx, ly, ld), (rx, ry, rd) = d
        return np.array([(lx + rx) / 2, (ly + ry) / 2]), float(np.hypot(rx - lx, ry - ly)), (ld + rd) / 2

    def robust(pts):
        a = np.array([[*feat(d)[0], feat(d)[1], feat(d)[2]] for _, d in pts]); return np.median(a, 0)

    ends = []
    for r in M:
        st = [p for p in r['pts'] if p[0] < 3]; en = [p for p in r['pts'] if p[0] >= r['n'] - 3]
        ends.append((robust(st) if st else None, robust(en) if en else None))
    allv = np.array([e for se in ends for e in se if e is not None])
    w = args.face_weight
    # size measure per end, then template = median (so overall framing stays where the edit already sits)
    size = lambda v: (v[3] ** w) * (v[2] ** (1 - w))   # v = [mx, my, spacing, face height]: blend of face size and spacing
    # template = the median shot end at --base-scale (where the edit already sits), times --size-gain
    T_size = float(np.median([size(e) for se in ends for e in se if e is not None])) * args.base_scale / 100 * args.size_gain
    Ty = args.ty * SH
    print(f'template: size {T_size:.1f} px (face weight {w}), duo height {Ty:.0f} px of {SH}')

    def key_for(v, Wm, Hm, s=None):
        s = s or 100 * T_size / size(v)
        X = (SW / 2 - (v[0] - Wm / 2) * s / 100) / SW; Y = (Ty - (v[1] - Hm / 2) * s / 100) / SH
        # cover the frame: displayed media must reach every sequence edge
        need = 100 * max((SW / 2 + abs(X * SW - SW / 2)) / (Wm / 2), (SH / 2 + abs(Y * SH - SH / 2)) / (Hm / 2))
        if s < need:  # grow about the duo midpoint so it stays put
            k = need / s; s = need
            X = (SW / 2 - (v[0] - Wm / 2) * s / 100) / SW; Y = (Ty - (v[1] - Hm / 2) * s / 100) / SH
        return [min(s, args.smax), X, Y]

    out = []; newD = []
    for i, (r, (st, en)) in enumerate(zip(M, ends)):
        Wm, Hm, n = r['W'], r['H'], r['n']
        if st is None and en is None:
            print(i, r['clip'], 'NO FACES: keeps its static framing'); newD.append(dict(D[i])); out.append(None); continue
        st = st if st is not None else en; en = en if en is not None else st
        # one size per shot (median over every frame), ends may lean +-scale_slack toward their own cut: no visible zoom pumping
        allp = np.array([[*feat(d)[0], feat(d)[1], feat(d)[2]] for _, d in r['pts']]); s_med = 100 * T_size / size(np.median(allp, 0))
        cl = lambda v: float(np.clip(100 * T_size / size(v), s_med * (1 - args.scale_slack), s_med * (1 + args.scale_slack)))
        keys = {0: key_for(st, Wm, Hm, cl(st)), n - 1: key_for(en, Wm, Hm, cl(en))}
        # mid samples: Position-only key where camera drift pushes the duo more than --tol px off the template
        for _ in range(4):
            worst = None
            for k, d in r['pts']:
                if not (3 <= k < n - 3): continue
                ks = sorted(keys); a = max(x for x in ks if x <= k); b = min(x for x in ks if x >= k)
                if min(k - a, b - k) < 12: continue
                u = (k - a) / max(b - a, 1); sc, X, Y = [(1 - u) * keys[a][j] + u * keys[b][j] for j in range(3)]
                m = feat(d)[0]; err = np.hypot((m[0] - Wm / 2) * sc / 100 + X * SW - SW / 2, (m[1] - Hm / 2) * sc / 100 + Y * SH - Ty)
                if err > args.tol and (worst is None or err > worst[0]): worst = (err, k, sc)
            if not worst: break
            _, k, sc = worst; win = np.array([[*feat(d)[0], feat(d)[1], feat(d)[2]] for kk, d in r['pts'] if abs(kk - k) <= 4])
            keys[k] = key_for(np.median(win, 0), Wm, Hm, sc)
        K = [[k, *(round(float(x), n) for x, n in zip(keys[k], (2, 4, 4)))] for k in sorted(keys)]
        out.append(dict(i=i, clip=r['clip'], keys=K)); print(i, r['clip'], 'keys', K)
        d = dict(D[i]); d['scale'] = K[0][1]
        d['move'] = {'keys': [[k, s, round((X - 0.5) * args.hk, 5), round((Y - 0.5) * args.vk, 5)] for k, s, X, Y in K]}
        newD.append(d)
    # predicted jump per person at every cut (sequence px): outgoing last frame vs incoming first frame
    def place(i, k, d):
        K = out[i]['keys'] if out[i] else None
        if not K: return None
        a = max([x for x in K if x[0] <= k], key=lambda x: x[0]); b = min([x for x in K if x[0] >= k], key=lambda x: x[0])
        u = (k - a[0]) / max(b[0] - a[0], 1); sc, X, Y = [(1 - u) * a[j] + u * b[j] for j in (1, 2, 3)]
        return [((p[0] - M[i]['W'] / 2) * sc / 100 + X * SW, (p[1] - M[i]['H'] / 2) * sc / 100 + Y * SH) for p in d]
    J = []
    for i in range(len(M) - 1):
        e = [p for p in M[i]['pts'] if p[0] == M[i]['n'] - 1]; b = [p for p in M[i + 1]['pts'] if p[0] == 0]
        if not e or not b or not out[i] or not out[i + 1]: J.append(None); continue
        A = place(i, e[0][0], e[0][1]); B = place(i + 1, 0, b[0][1])
        J.append(round(max(np.hypot(A[s][0] - B[s][0], A[s][1] - B[s][1]) for s in (0, 1))))
    v = [j for j in J if j is not None]
    print('predicted worst-person jump per cut (seq px):', J, '| median', np.median(v) if v else None)
    sp = json.loads(json.dumps(spec)); s2 = sp['sequences'].pop(args.seq); s2['dialogue'] = newD
    sp['sequences'] = {args.new_seq: s2}; json.dump(sp, open(args.out_spec, 'w'), indent=1)
    json.dump(out, open(os.path.splitext(args.out_spec)[0] + '_motion.json', 'w'), indent=1)
    print('wrote', args.out_spec)


def verify(args):
    """Track the duo through a RENDER (sequence pixels) shot by shot and report the jump at every cut, in sequence px."""
    spec = json.load(open(args.spec)); D, C = clips(spec, args.seq); E = Eyes(); W, H = _dims(args.render)
    SW = spec['sequences'][args.seq].get('width', spec['width']); k = SW / W; ends = []
    for c in C:
        out = track_shot(E, args.render, c['at_f'] / F, c['n'], W, H)
        if not out: ends.append((None, None, None)); continue
        P = {kk: d for kk, d in out[0]}; pick = lambda kk: np.array([[p[0] * k, p[1] * k] for p in P[kk]]) if kk in P else None
        mids = np.array([(d[0][0] + d[1][0]) / 2 * k for d in P.values()])
        ends.append((pick(0), pick(c['n'] - 1), mids))
    J = []; X = []
    for i in range(len(C) - 1):
        a, b = ends[i][1], ends[i + 1][0]
        if a is None or b is None: J.append(None); X.append(None); continue
        J.append(round(float(np.max(np.hypot(*(a - b).T))))); X.append(round(float(abs(a[:, 0].mean() - b[:, 0].mean()))))
    v = [j for j in J if j is not None]
    if not v: sys.exit('could not find both people on both sides of any cut: verify needs a full-size render (faces at least 40 px tall)')
    print('cut times', [round(C[i + 1]['at_f'] / F, 2) for i in range(len(C) - 1)])
    print('worst-person jump per cut (seq px):', J, '| median', np.median(v), 'max', max(v))
    print('duo-centre sideways jump per cut  :', X)
    print('duo centre per shot (median x, sequence centre', SW / 2, '):', [round(float(np.median(e[2]))) if e[2] is not None else None for e in ends])


if __name__ == '__main__':
    ap = argparse.ArgumentParser(); sub = ap.add_subparsers(dest='cmd', required=True)
    m = sub.add_parser('measure'); m.add_argument('spec'); m.add_argument('seq'); m.add_argument('meas'); m.add_argument('--media-root')
    s = sub.add_parser('solve'); s.add_argument('spec'); s.add_argument('seq'); s.add_argument('meas'); s.add_argument('out_spec'); s.add_argument('new_seq')
    s.add_argument('--face-weight', type=float, default=0.7); s.add_argument('--tol', type=float, default=35); s.add_argument('--scale-slack', type=float, default=0.015); s.add_argument('--smax', type=float, default=145)
    s.add_argument('--hk', type=float, default=3); s.add_argument('--vk', type=float, default=8); s.add_argument('--ty', type=float, default=0.49); s.add_argument('--base-scale', type=float, default=127); s.add_argument('--size-gain', type=float, default=1.0)
    v = sub.add_parser('verify'); v.add_argument('render'); v.add_argument('spec'); v.add_argument('seq')
    a = ap.parse_args(); {'measure': measure, 'solve': solve, 'verify': verify}[a.cmd](a)

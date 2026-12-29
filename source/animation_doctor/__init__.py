# SPDX-License-Identifier: GPL-3.0-or-later
# Animation Doctor / Animation Doctor - Blender 5.x
# Install: Edit > Preferences > Get Extensions > arrow (top right) > Install from Disk > the .zip
# Use: 3D Viewport > N key > "Anim Doctor" tab > Scan > read the list > Fix
bl_info = {"name": "Animation Doctor", "author": "KinetiGlass", "version": (4, 1, 0), "blender": (5, 0, 0),
           "location": "View3D > Sidebar (N) > Anim Doctor", "category": "Animation",
           "description": "Finds animation mistakes and fixes what it can, keeping a backup"}
import bpy, math, os, re, time, textwrap
import numpy as np
from mathutils.kdtree import KDTree
from mathutils import Quaternion, Vector
from mathutils.bvhtree import BVHTree
from bpy_extras import anim_utils

AYAK = r"(foot|ayak|hoof|paw|toynak|pati)"
ONEK = "AD_"          # eklentinin olusturdugu her seyin on eki
AGIR = {"SIVRI", "TAKLA", "ISINLANMA", "AYAK", "YIRTIK", "KURK", "CARPIS", "ZEMIN", "HAVADA", "EKLEM", "DOSYA", "KAMERA", "TITREME", "YANIP", "UZUV", "GOMUK", "BASMIYOR", "UCUS", "IYILESME", "YORUNGE", "TEKER"}   # izleyicinin gorecegi kusurlar
ELLE = {"yerinde", "ucus", "denge"}   # toplu duzeltmeye girmez: bilerek yapilmis olabilir


# ---------------------------------------------------------------- yardimcilar
def egriler(kimlik):
    ad = kimlik.animation_data
    if not ad or not ad.action or not ad.action_slot: return []
    cb = anim_utils.action_get_channelbag_for_slot(ad.action, ad.action_slot)
    return list(cb.fcurves) if cb else []

def yedekle(kimlik):
    """Duzeltmeden once eylemin kopyasini saklar (bir kez)."""
    a = kimlik.animation_data.action
    if a.get("ad_yedek") and a["ad_yedek"] in bpy.data.actions: return
    k = a.copy(); k.name = a.name + "_BACKUP"; k.use_fake_user = True; a["ad_yedek"] = k.name

TUR_AD = {'IYILESME': 'Self-healing', 'YORUNGE': 'Orbiting wheels', 'TEKER': 'Broken wheel', 'UZUV': 'Limb in body', 'BURULMA': 'Twisted limb', 'GOMUK': 'Foot sinking', 'BASMIYOR': 'Foot floating', 'DENGE': 'Off balance', 'UCUS': 'Unreal jump', 'YERINDE': 'Walks in place', 'SIVRI': 'Spike', 'TAKLA': 'Rotation flip', 'TITREME': 'Jitter', 'ROBOT': 'Robotic', 'ISINLANMA': 'Teleport', 'AYAK': 'Foot sliding', 'ZEMIN': 'Ground penetration', 'HAVADA': 'Floating', 'CARPIS': 'Overlap', 'YIRTIK': 'Skin tear', 'ESNEME': 'Skin stretch', 'KURK': 'Hair detaching', 'EKLEM': 'Joint flip', 'DIZ': 'Knee pop', 'DONUK': 'Frozen', 'KAMERA': 'Camera', 'KADRAJ': 'Framing', 'YANIP': 'Flicker', 'ONBELLEK': 'Not baked', 'BITIS': 'Early end', 'DONGU': 'Loop seam', 'DOSYA': 'Missing file', 'BAG': 'Broken link', 'HATA': 'Check failed', 'AYAK?': 'No foot contact'}   # shown names of the finding types
TAVSIYE = {
    "UZUV": "Fix: the limb is rotated out by the smallest angle; undone if it does not help.", "BURULMA": "Fix: half of the twist moves to the parent bone, the tip stays in place.", "GOMUK": "Fix: the foot is placed on the surface it steps on.",
    "BASMIYOR": "Fix: the foot is lowered onto the surface.", "DENGE": "'Fix only this' moves the hips over the feet while the feet stay put. Leave it if the character leans or runs.", "UCUS": "'Fix only this' matches the jump to real gravity. Leave it if this is slow motion.",
    "YERINDE": "'Fix only this' moves the character forward at this speed. Leave it if walking in place is intended.",
    "SIVRI": "Fix: that frame is corrected from its neighbours.", "TAKLA": "Fix: the rotation takes the short way.", "TITREME": "Fix: only the shaking part is smoothed, other frames stay the same.",
    "ROBOT": "Fix: hard corners are eased. Leave it for machines or constant speed.", "ISINLANMA": "If this is not a deliberate cut, add keys in between.", "AYAK": "Fix: the foot is locked to the ground while planted.",
    "AYAK?": "The character may be walking in place, or the foot bone has another name.", "ZEMIN": "Fix: the character is raised only on the frames that need it.", "HAVADA": "Fix: the character is lowered to the ground. Leave it if it flies.",
    "CARPIS": "Move the objects apart or change the motion.", "YIRTIK": "Fix: bone weights spread to neighbours; undone if it does not help.", "ESNEME": "Fix: bone weights are smoothed.",
    "KURK": "Fix: each hair is attached to its own piece of skin.", "EKLEM": "Add a pole target or correct the rotation on that frame.", "DIZ": "Bring the foot closer or lower the hips so the leg never fully straightens.",
    "DONUK": "Add a little breathing or a weight shift.", "KAMERA": "Slow down or smooth the camera path, or move it away from the object.", "KADRAJ": "Turn the camera to the subject or move the object in front of it.",
    "YANIP": "Delete the key on that frame. Leave it if the flash is intended.", "ONBELLEK": "Bake the simulation before rendering.", "BITIS": "Shorten the scene or extend the motion.", "DONGU": "Make the last frame lead exactly into the first one.",
    "IYILESME": "Breaks and dents should last: keep the gap open or break the bond in the simulation. Leave it if the object is elastic, like rubber.", "YORUNGE": "Rotate each wheel around its own center. Leave it if the parts are meant to turn together.",
    "TEKER": "Bind all points of the wheel to the same bone or group.",
    "DOSYA": "File > External Data > Find Missing Files.", "BAG": "Fill in the empty target or delete the unused item.", "HATA": "This check could not run; do not treat the result as clean."}

def okunur(yol, i=0):
    """pose.bones["kol"].rotation_euler + 2 -> kol: Z dönüşü"""
    m = re.match(r'pose\.bones\["(.+?)"\]\.(.+)', yol); k, y = (m[1] + ": ", m[2]) if m else ("", yol); w = "quaternion" in y; ek = ("WXYZ" if w else "XYZ ")[min(i, 3)]
    return k + next((f"{ek} {a}" for q, a in (("rotation", "rotation"), ("location", "location"), ("scale", "scale")) if q in y), y)

def geri_al(s):
    """Eklentinin yaptigi butun duzeltmeleri geri alir."""
    n = 0
    for k in list(bpy.data.objects) + list(bpy.data.lights) + list(bpy.data.cameras):
        ad = k.animation_data
        if ad and ad.action and bpy.data.actions.get(ad.action.get("ad_yedek", "")):
            geri_al_eylem(k)
            n += 1
    for o in list(s.objects):
        if "ad_delta" in o:
            for c in [c for c in egriler(o) if c.data_path == "delta_location"]:
                try: o.keyframe_delete("delta_location", index=2, frame=0)
                except Exception: pass
                cb = anim_utils.action_get_channelbag_for_slot(o.animation_data.action, o.animation_data.action_slot); cb.fcurves.remove(c)
            o.delta_location.z = o["ad_delta"]; del o["ad_delta"]; n += 1
        if "ad_delta2" in o:
            if o.animation_data and o.animation_data.action:
                cb = anim_utils.action_get_channelbag_for_slot(o.animation_data.action, o.animation_data.action_slot)
                for c in [c for c in cb.fcurves if c.data_path == "delta_location"]: cb.fcurves.remove(c)
            o.delta_location = o["ad_delta2"]; del o["ad_delta2"]; n += 1
        for b in (o.pose.bones if o.type == 'ARMATURE' else []):
            for c in [c for c in b.constraints if c.name.startswith(ONEK)]: b.constraints.remove(c); n += 1
        if o.type == 'MESH' and bpy.data.meshes.get(o.get("ad_ag", "")): agirlik_yaz(o, *agirlik_oku(o, bpy.data.meshes[o["ad_ag"]])); del o["ad_ag"]; n += 1
        for m in list(o.modifiers):
            if m.name.startswith(ONEK): o.modifiers.remove(m); n += 1
        for ad_ in o.get("ad_kapali", "").split("|") if "ad_kapali" in o else []:
            if ad_ in o.modifiers: o.modifiers[ad_].show_viewport = o.modifiers[ad_].show_render = True
        if "ad_kapali" in o: del o["ad_kapali"]
    for o in [o for o in s.objects if o.type == 'EMPTY' and o.name.startswith(ONEK)]: bpy.data.objects.remove(o)
    return n

def medyan(v):
    v = sorted(v); return v[len(v) // 2] if v else 0.0

def esik(yol):
    if "rotation_quaternion" in yol: return .035
    if "rotation" in yol: return math.radians(3)
    return .01

class hafif:
    """O kontrolde gerekmeyen agir nesneleri gecici gizler (sonra eski hali doner)."""
    def __init__(k, s, *gerek, kemik=False): k.s, k.g, k.kemik = s, set(gerek), kemik
    def __enter__(k):
        k.L = [o for o in k.s.objects if o not in k.g and not o.hide_viewport and ((o.type == 'CURVES') or (k.kemik and o.type == 'MESH' and len(o.data.vertices) > 5000)) and not any(c.data_path == "hide_viewport" for c in egriler(o))]
        for o in k.L: o.hide_viewport = True
    def __exit__(k, *_):
        for o in k.L: o.hide_viewport = False

def ile(s, q, *gerek, kemik=False):
    with hafif(s, *gerek, kemik=kemik): return q()

class Bulgu:
    __slots__ = ("tur", "nesne", "kare", "mesaj", "onar", "kemik", "durum")
    def __init__(s, tur, nesne, kare, mesaj, onar=None, kemik=None):
        s.tur, s.nesne, s.kare, s.mesaj, s.onar, s.kemik, s.durum = tur, nesne, kare, mesaj, onar, kemik, ""
        if not kemik and nesne and nesne.type == 'ARMATURE': m = re.match(r"([^:]+): ", mesaj); s.kemik = m[1] if m and m[1] in nesne.pose.bones else None

def egri_tara(o, f0, f1):
    B = []; E = [c for c in egriler(o) if c.data_path.startswith(("location", "rotation", "scale", "delta_", "pose.bones"))]
    for c in E:
        kp = c.keyframe_points
        if len(kp) < 3 or c.mute: continue
        yer = okunur(c.data_path, c.array_index); et = esik(c.data_path)
        # 1) Euler takla: iki anahtar arasinda ~360 derece sicrama
        if "rotation_euler" in c.data_path:
            for a, b in zip(kp, kp[1:]):
                if abs(b.co.y - a.co.y) > math.radians(300) and b.co.x - a.co.x <= 3:
                    B.append(Bulgu("TAKLA", o, int(b.co.x), f"{yer}: rotation jumps 360 degrees", ("takla", c.data_path, c.array_index))); break
        # 2) tek karelik sivri ucus
        if any(k.interpolation == 'CONSTANT' for k in kp): continue
        F = range(max(f0, math.floor(kp[0].co.x)), min(f1, math.ceil(kp[-1].co.x)) + 1)
        v = [c.evaluate(f) for f in F]
        if len(v) < 5: continue
        sap = [abs(v[i] - (v[i - 1] + v[i + 1]) / 2) for i in range(1, len(v) - 1)]; sinir = max(et, 8 * medyan(sap)); ker = {round(k.co.x) for k in kp}
        i = 1
        while i < len(v) - 1:
            a, b = v[i] - v[i - 1], v[i + 1] - v[i]; kucuk, buyuk = min(abs(a), abs(b)), max(abs(a), abs(b))
            dis = max(abs(v[i - 1] - v[i - 2]) if i > 1 else 0, abs(v[i + 2] - v[i + 1]) if i < len(v) - 2 else 0)   # komsu adimlar: donus noktasi zıplama degildir
            if sap[i - 1] > sinir and a * b < 0 and kucuk > .5 * buyuk and kucuk > 3 * dis and F[i] in ker and not ("euler" in c.data_path and buyuk > math.radians(300)):
                B.append(Bulgu("SIVRI", o, F[i], f"{yer}: one-frame spike ({abs(a):.3g})", ("sivri", c.data_path, c.array_index, F[i]))); i += 2; continue
            i += 1
        # 3) isinlanma: bir karede normalin cok ustunde yer degistirme (kesme olabilir: yalniz bildirilir)
        if "location" in c.data_path:
            d = [abs(v[i + 1] - v[i]) for i in range(len(v) - 1)]; m = medyan([x for x in d if x > 1e-6]); siv = {b.kare for b in B if b.tur == "SIVRI"}
            for i, x in enumerate(d):
                yan = max(d[i - 1] if i else 0, d[i + 1] if i + 1 < len(d) else 0)   # hizli ama surekli hareket isinlanma degildir
                if x > max(.25, 15 * m) and x > 3 * yan and not any(b.tur == "ISINLANMA" and b.kare == F[i + 1] for b in B) and F[i + 1] not in siv and F[i] not in siv: B.append(Bulgu("ISINLANMA", o, F[i + 1], f"{yer}: moves {x:.2f} m in one frame (fix unless intended)"))
        # 4) mekanik hareket: seyrek anahtarlar + dogrusal gecis
        ar = [b.co.x - a.co.x for a, b in zip(kp, kp[1:])]
        if min(ar) >= 4 and all(k.interpolation == 'LINEAR' for k in kp) and max(k.co.y for k in kp) - min(k.co.y for k in kp) > et and not c.modifiers:
            eg = [(b.co.y - a.co.y) / (b.co.x - a.co.x) for a, b in zip(kp, kp[1:])]
            if max(eg) - min(eg) > 1e-4: B.append(Bulgu("ROBOT", o, int(kp[0].co.x), f"{yer}: linear interpolation, robotic motion", ("yumusat", c.data_path, c.array_index)))
    # 5) dorduz (quaternion) isaret donmesi
    gr = {}
    for c in E:
        if "rotation_quaternion" in c.data_path: gr.setdefault(c.data_path, {})[c.array_index] = c
    for yol, g in gr.items():
        if len(g) < 4: continue
        K = sorted({k.co.x for k in g[0].keyframe_points}); q = [[g[i].evaluate(f) for i in range(4)] for f in K]
        for j in range(1, len(K)):
            if sum(a * b for a, b in zip(q[j - 1], q[j])) < 0: B.append(Bulgu("TAKLA", o, int(K[j]), f"{okunur(yol)[:-11]} rotation takes the long way round", ("dorduz", yol))); break
    return B

def titreme_tara(o, f0, f1):
    """Sik anahtarli (mocap / elle) hareketlerde surekli titresim."""
    B = []
    for c in egriler(o):
        kp = c.keyframe_points
        if len(kp) < 16 or c.mute or not c.data_path.startswith(("location", "rotation", "pose.bones", "delta_")): continue
        x = np.array([k.co.x for k in kp]); y = np.array([k.co.y for k in kp])
        if np.median(np.diff(x)) > 1.5 or ("euler" in c.data_path and abs(np.diff(y)).max() > 5): continue   # once takla duzelsin
        r = y[2:-2] - (y[:-4] - 4 * y[1:-3] - 4 * y[3:-1] + y[4:]) / -6; e = esik(c.data_path) * .1; n = 14   # 4 nokta tahmini: duzgun hareketi tam gecer, titreme kalir
        if len(r) < n: continue
        isr = ((r[1:] * r[:-1] < 0) & (np.minimum(abs(r[1:]), abs(r[:-1])) > .5 * e)).astype(float); say = np.convolve(isr, np.ones(n - 1), 'valid'); gu = np.median(np.lib.stride_tricks.sliding_window_view(abs(r), n), 1); k = np.nonzero((say >= 10) & (gu > e))[0]
        if len(k): i = k[gu[k].argmax()]; B.append(Bulgu("TITREME", o, int(x[k[0] + 2]), f"{okunur(c.data_path, c.array_index)}: jitters (amplitude {gu[i]:.3g})", ("titreme", c.data_path, c.array_index, float(x[k[0]]), float(x[min(k[-1] + n + 3, len(x) - 1)]))))
    return B

def veri_tara(s, f0, f1):
    """Isik, kamera merceği, malzeme, sekil anahtari: ani parlama / yanip sonme; bozuk surucu."""
    B = []; L = []
    for o in s.objects:
        L.append((o, o))
        if o.data and hasattr(o.data, "animation_data"): L.append((o, o.data))
        if o.type == 'MESH' and o.data.shape_keys: L.append((o, o.data.shape_keys))
        if o.type == 'LIGHT' and o.data.node_tree: L.append((o, o.data.node_tree))
        for m in o.material_slots:
            if m.material and m.material.node_tree: L.append((o, m.material.node_tree))
    if s.world and s.world.node_tree: L.append((None, s.world.node_tree))
    gor = set()
    for o, k in L:
        if k in gor or not k.animation_data: continue
        gor.add(k)
        for dr in k.animation_data.drivers:
            if not dr.driver.is_valid or not dr.is_valid: B.append(Bulgu("BAG", o, s.frame_current, f"broken driver: {dr.data_path}"))
        for c in egriler(k):
            if c.data_path in {"hide_render", "hide_viewport"}:
                v = [c.evaluate(f) > .5 for f in range(f0, f1 + 1)]; g = [i for i in range(1, len(v)) if v[i] != v[i - 1]]
                for a, b in zip(g, g[1:]):
                    if b - a <= 3: B.append(Bulgu("YANIP", o, f0 + a, f"flickers for {b - a} frame(s) ({c.data_path})")); break
                continue
            if k is o or c.mute or len(c.keyframe_points) < 2: continue
            v = np.array([c.evaluate(f) for f in range(f0, f1 + 1)]); d = np.diff(v)
            if len(d) < 4 or np.ptp(v) < 1e-6: continue
            for i in range(1, len(d)):
                if d[i - 1] * d[i] < 0 and min(abs(d[i - 1]), abs(d[i])) > max(.25 * np.ptp(v), .15 * abs(v).max()) and abs(v[i + 1] - v[i - 1]) < .5 * abs(d[i]):
                    B.append(Bulgu("YANIP", o, f0 + i, f"{k.name} {c.data_path[-40:]}: one-frame flash")); break
    return B

def bul_egri(o, yol, ix): return next((c for c in egriler(o) if c.data_path == yol and c.array_index == ix), None)

def egri_onar(o, i):
    yedekle(o)
    if i[0] == "takla":
        c = bul_egri(o, i[1], i[2]); on = None
        for k in c.keyframe_points:
            y = k.co.y
            if on is not None:
                n = round((y - on) / (2 * math.pi)); d = -n * 2 * math.pi
                if n: k.co.y += d; k.handle_left.y += d; k.handle_right.y += d
            on = k.co.y
        c.update()
    elif i[0] == "sivri":
        c = bul_egri(o, i[1], i[2]); f = i[3]; y = (c.evaluate(f - 1) + c.evaluate(f + 1)) / 2
        for k in c.keyframe_points:
            if round(k.co.x) == f: d = y - k.co.y; k.co.y = y; k.handle_left.y += d; k.handle_right.y += d
        c.update()
    elif i[0] == "titreme":
        c = bul_egri(o, i[1], i[2]); kp = c.keyframe_points; x = np.array([k.co.x for k in kp]); y = np.array([k.co.y for k in kp]); yy = np.pad(y, 9, mode='reflect', reflect_type='odd'); e = esik(c.data_path) * .1
        for sg in (1., 1.5, 2.4, 3.6):   # kemige gore: isi goren EN HAFIF yumusatma
            w = np.exp(-(np.arange(-9, 10) / sg) ** 2); z = np.convolve(yy, w / w.sum(), 'valid'); r = abs(z[2:-2] - (z[:-4] - 4 * z[1:-3] - 4 * z[3:-1] + z[4:]) / -6)
            if np.median(r) < .25 * e: break
        fk = 5 * np.median(abs(z - y)) + 1e-9; z = y + np.clip(z - y, -fk, fk); m = np.clip(np.minimum(x - i[3] + 4, i[4] + 4 - x) / 4, 0, 1)
        for k, a, b in zip(kp, y, y + (z - y) * m): k.co.y = b; k.handle_left.y += b - a; k.handle_right.y += b - a
        c.update()
    elif i[0] == "yumusat":
        c = bul_egri(o, i[1], i[2])
        for k in c.keyframe_points: k.interpolation = 'BEZIER'; k.handle_left_type = k.handle_right_type = 'AUTO_CLAMPED'
        c.update()
    elif i[0] == "dorduz":
        g = {c.array_index: c for c in egriler(o) if c.data_path == i[1]}; K = sorted({k.co.x for k in g[0].keyframe_points}); on = None
        for f in K:
            q = [g[j].evaluate(f) for j in range(4)]
            ters = on is not None and sum(a * b for a, b in zip(on, q)) < 0
            on = [-a for a in q] if ters else q
            if ters:
                for j in range(4):
                    for k in g[j].keyframe_points:
                        if k.co.x == f: k.co.y *= -1; k.handle_left.y *= -1; k.handle_right.y *= -1
        for c in g.values(): c.update()


# ---------------------------------------------------------------- ayak kaymasi
def ayaklar(o, desen):
    L = [b for b in o.pose.bones if re.search(desen, b.name, re.I) and b.parent and b.parent.parent and b.bone.use_deform]
    return [b for b in L if not any(p in L for p in b.parent_recursive)]

def ayak_olc(s, o, ad, f0, f1):
    """Her karede ayak ucu ve bilek: dunya konumu."""
    R = {a: [] for a in ad}
    for f in range(f0, f1 + 1):
        s.frame_set(f)
        for a in ad: b = o.pose.bones[a]; R[a].append((o.matrix_world @ b.tail, o.matrix_world @ b.head))
    return R

def basislar(iz, tol):
    """Yere yakin VE yavas araliklar -> [(ilk,son)] (indis). Hizli gecen alcak ayak basis sayilmaz."""
    z = [p[0].z for p in iz]; dip = sorted(z)[max(0, len(z) // 20)]; n = len(iz)
    h = [(iz[min(i + 1, n - 1)][0] - iz[max(i - 1, 0)][0]).to_2d().length for i in range(n)]; hiz = sorted(h)[int(.95 * (n - 1))]
    y = [z[i] < dip + tol and h[i] < max(.35 * hiz, .15 * tol) for i in range(n)]; A = []; i = 0
    while i < len(y):
        if y[i]:
            j = i
            while j + 1 < len(y) and y[j + 1]: j += 1
            p = max(1, round((j - i) * .1)); p = min(p, max(0, (j - i - 3) // 2))   # inis ve kalkis anlari basis sayilmaz
            if j - i >= 3: A.append((i + p, j - p))
            i = j + 1
        else: i += 1
    return A

def kaydir(iz, v, fps): return [(a + Vector((v[0], v[1], 0)) * (i / fps), b + Vector((v[0], v[1], 0)) * (i / fps)) for i, (a, b) in enumerate(iz)]

def yerinde_hiz(R, boy, fps):
    """Butun ayaklar yerdeyken ayni hizla geriye kayiyorsa karakter yerinde yuruyordur: gereken ilerleme hizi."""
    H = []
    for iz in R.values():
        z = np.array([p[0].z for p in iz]); q = np.array([p[0][:2] for p in iz]); dip = np.percentile(z, 5); k = (z[1:] < dip + .012 * boy) & (z[:-1] < dip + .012 * boy); h = np.diff(q, axis=0)[k] * fps
        if len(h) < 4: return None, 0
        H.append(np.median(h, 0))
    if len(H) < 2: return None, 0
    v = np.mean(H, 0); u = float(np.linalg.norm(v))
    if u < .08 * boy or max(np.linalg.norm(h - v) for h in H) > .35 * u: return None, 0
    for _ in range(4):   # inis ve kalkis kareleri hizi dusuk gosterir: yalniz gercek basislarla incelt
        H = [np.array(iz[b][0][:2]) - np.array(iz[a][0][:2]) for iz in R.values() for a, b in basislar(kaydir(iz, -v, fps), .012 * boy)]; S = [(b - a) / fps for iz in R.values() for a, b in basislar(kaydir(iz, -v, fps), .012 * boy)]
        if not H: return None, 0
        v = np.sum(H, 0) / sum(S)
    u = float(np.linalg.norm(v)); q = [h / t for h, t in zip(H, S) if t > .1]; return (tuple(-v), u) if u > .12 * boy and (not q or max(np.linalg.norm(h - v) for h in q) < .25 * u) else (None, 0)

def ayak_tara(s, o, f0, f1, desen, tol_kay):
    L = ayaklar(o, desen); B = []
    if not L: return B
    boy = max((o.matrix_world.to_scale().z * o.dimensions.z), .05); R = ayak_olc(s, o, [b.name for b in L], f0, f1); fps = s.render.fps / s.render.fps_base; v, u = yerinde_hiz(R, boy, fps)
    if v: R = {n: kaydir(iz, v, fps) for n, iz in R.items()}; B.append(Bulgu("YERINDE", o, f0, f"walks in place; must move {u:.2f} m per second to stop the feet sliding", ("yerinde", float(v[0]), float(v[1]))))
    for ad, iz in R.items():
        en = 0; kare = f0; top = 0
        for a, b in basislar(iz, .012 * boy):
            ort = (a + b) // 2; k = max(((iz[i][0] - iz[ort][0]).to_2d().length, i) for i in range(a, b + 1)); top += 1
            if k[0] > en: en, kare = k[0], f0 + k[1]
        if not top: B.append(Bulgu("AYAK?", o, f0, f"{ad}: no ground contact found (the character may be walking in place)"))
        if top and en > tol_kay: B.append(Bulgu("AYAK", o, kare, f"{ad}: slides {en * 100:.1f} cm while planted ({top} steps)", None if v else ("ayak", ad)))
    return B

def ayak_onar(s, o, ad, f0, f1, dz=()):
    """Basista ayagi sabitleyen, elle geri alinabilir IK: hedef bosluk (empty) + kisit."""
    boy = max((o.matrix_world.to_scale().z * o.dimensions.z), .05); b = o.pose.bones[ad]; bal = b.parent; N = f1 - f0 + 1
    iz = ayak_olc(s, o, [ad], f0, f1)[ad]; BA = basislar(iz, .012 * boy); yk = lambda a, c: next((z for x, y, z in dz if x <= (a + c) // 2 <= y), 0); kay = [Vector() for _ in range(N)]; ag = [0.] * N
    for a, c in BA:
        m = iz[(a + c) // 2][0]
        for i in range(a, c + 1): kay[i] = Vector((m.x - iz[i][0].x, m.y - iz[i][0].y, yk(a, c))); ag[i] = 1
    def yay(kay):
        K = [v.copy() for v in kay]; T = [i for i in range(N) if ag[i]]
        for i in range(N):
            if ag[i] or not T: continue
            l = max((t for t in T if t < i), default=None); r = min((t for t in T if t > i), default=None)
            if l is None: K[i] = kay[r] * max(0, 1 - (r - i) / 8)
            elif r is None: K[i] = kay[l] * max(0, 1 - (i - l) / 8)
            else: u = (i - l) / (r - l); u = u * u * (3 - 2 * u); K[i] = kay[l].lerp(kay[r], u)
        return K
    e = bpy.data.objects.new(f"{ONEK}{o.name}_{ad}", None); e.empty_display_size = .05 * boy; s.collection.objects.link(e)
    hedef = [iz[i][1].copy() for i in range(N)]; K = yay(kay); hedef = [h + k for h, k in zip(hedef, K)]
    def yaz():
        for i in range(N): e.location = hedef[i]; e.keyframe_insert("location", frame=f0 + i)
    yaz(); kst = bal.constraints.new('IK'); kst.name = ONEK + "AYAK"; kst.target = e; kst.chain_count = 2; kst.use_tail = True
    for _ in range(3):   # bilegin donusu ucu biraz oynatir: olcup duzelt
        iz2 = ayak_olc(s, o, [ad], f0, f1)[ad]; d = [Vector() for _ in range(N)]
        for a, c in BA:
            m = iz[(a + c) // 2][0]
            for i in range(a, c + 1): d[i] = Vector((m.x - iz2[i][0].x, m.y - iz2[i][0].y, iz[i][0].z + yk(a, c) - iz2[i][0].z))
        if max(v.length for v in d) < .0005: break
        hedef = [h + v for h, v in zip(hedef, yay(d))]; yaz()


# ---------------------------------------------------------------- yere girme / havada kalma / ic ice gecme
def dunya_ag(o, dg):
    e = o.evaluated_get(dg); m = e.to_mesh(); V = ag_nokta(m, e.matrix_world); F = [p.vertices[:] for p in m.polygons]; e.to_mesh_clear(); return V.tolist(), F

def ag_nokta(m, M=None):
    a = np.empty(len(m.vertices) * 3, 'f4'); m.vertices.foreach_get('co', a); a = a.reshape(-1, 3).astype('f8')
    return a if M is None else a @ np.array(M)[:3, :3].T + np.array(M)[:3, 3]

def en_alt(o, dg):
    e = o.evaluated_get(dg); m = e.to_mesh(); z = float(ag_nokta(m, e.matrix_world)[:, 2].min()) if len(m.vertices) else 1e9; e.to_mesh_clear(); return z

def zemin_tara(s, o, z, f0, f1, adim):
    M = o.modifiers and [m for m in o.modifiers if m.type == 'ARMATURE'] or egriler(o)
    if not M: return []
    en = 0; kare = f0; W = []
    for f in range(f0, f1 + 1, adim):
        s.frame_set(f); a = z - en_alt(o, bpy.context.evaluated_depsgraph_get()); W.append(a)
        if a > en: en, kare = a, f
    B = [Bulgu("ZEMIN", o, kare, f"sinks {en * 100:.1f} cm into the ground", ("zemin", z))] if en > .005 and min(W) < .5 else []
    if o.find_armature() and len(W) > 4 and .015 < -max(W) < .5: B.append(Bulgu("HAVADA", o, f0 + adim * int(np.argmax(W)), f"never touches the ground, closest {-max(W) * 100:.1f} cm above", ("havada", -max(W))))
    return B

def delta_hazir(o):
    tas = o.find_armature() or o; tas = tas if not tas.parent else o
    if "ad_delta" not in tas: tas["ad_delta"] = tas.delta_location.z
    return tas

def zemin_onar(s, o, z, f0, f1):
    tas = delta_hazir(o); D = []
    for f in range(f0, f1 + 1): s.frame_set(f); D.append(max(0, z - en_alt(o, bpy.context.evaluated_depsgraph_get())))
    N = len(D); G = [max(D[max(0, i - 20):i + 21]) for i in range(N)]; G = [sum(G[max(0, i - 10):i + 11]) / len(G[max(0, i - 10):i + 11]) for i in range(N)]; ilk = tas.delta_location.z
    for i in range(N): tas.delta_location.z = ilk + max(G[i], D[i]); tas.keyframe_insert("delta_location", index=2, frame=f0 + i)

def carpis_tara(s, L, f0, f1, adim, enk=200000):
    """Secili nesneler arasinda ucgen duzeyinde kesisme (yalniz bildirir)."""
    B = {}
    for f in range(f0, f1 + 1, adim):
        s.frame_set(f); dg = bpy.context.evaluated_depsgraph_get(); T = []
        for o in L:
            if len(o.data.polygons) > enk: continue
            V, F = dunya_ag(o, dg)
            if F: T.append((o, BVHTree.FromPolygons(V, F)))
        for i in range(len(T)):
            for j in range(i + 1, len(T)):
                n = len(T[i][1].overlap(T[j][1]))
                if n: k = (T[i][0].name, T[j][0].name); B.setdefault(k, [f, f, 0, T[i][0]]); B[k][1] = f; B[k][2] = max(B[k][2], n)
    return [Bulgu("CARPIS", v[3], v[0], f"'{k[1]}' overlaps: frames {v[0]}-{v[1]}, up to {v[2]} faces") for k, v in B.items()]


# ---------------------------------------------------------------- dosya / baglanti
def bag_tara(s):
    B = []
    for i in bpy.data.images:
        if i.source == 'FILE' and i.filepath and not i.packed_file and not os.path.exists(bpy.path.abspath(i.filepath, library=i.library)): B.append(Bulgu("DOSYA", None, s.frame_current, f"texture not found: {i.name}"))
    for o in s.objects:
        for m in o.modifiers:
            bos = (m.type in {'ARMATURE', 'SHRINKWRAP', 'CURVE', 'LATTICE'} and not (m.object if hasattr(m, 'object') else m.target)) or (m.type == 'NODES' and not m.node_group) or (m.type == 'BOOLEAN' and m.operand_type == 'OBJECT' and not m.object)
            if bos: B.append(Bulgu("BAG", o, s.frame_current, f"modifier '{m.name}' has no target"))
        for sahip in [o] + (list(o.pose.bones) if o.type == 'ARMATURE' else []):
            for c in sahip.constraints:
                if hasattr(c, "target") and not c.target and c.type != 'ARMATURE': B.append(Bulgu("BAG", o, s.frame_current, f"{sahip.name}: constraint '{c.name}' has no target"))
        if any(abs(v) < 1e-7 for v in o.scale) and not any(c.data_path == "scale" for c in egriler(o)): B.append(Bulgu("BAG", o, s.frame_current, "scale is zero, invisible"))
    return B


# ---------------------------------------------------------------- deri yirtilmasi / esneme
def adalar(m):
    """Her kose icin bagli parca numarasi."""
    n = len(m.vertices); e = np.empty(len(m.edges) * 2, 'i4'); m.edges.foreach_get('vertices', e); e = e.reshape(-1, 2); l = np.arange(n)
    while len(e):
        k = np.minimum(l[e[:, 0]], l[e[:, 1]]); y = l.copy(); np.minimum.at(y, l[e[:, 0]], k); np.minimum.at(y, l[e[:, 1]], k); y = y[y]
        if (y == l).all(): break
        l = y
    return l, e

def deri_ciftleri(o, enk=60000):
    """Dinlenmede bitisik ama birbirine bagli olmayan nokta ciftleri + kenarlar."""
    m = o.data; V = ag_nokta(m); boy = float(np.linalg.norm(np.ptp(V, 0))); l, e = adalar(m); C = np.empty((0, 2), int)
    if len(np.unique(l)) > 1:
        kd = KDTree(len(V))
        for i, v in enumerate(V): kd.insert(v, i)
        kd.balance(); ad = max(1, len(V) // enk); C = np.array([(i, j) for i in range(0, len(V), ad) for _, j, u in kd.find_range(V[i], .006 * boy) if l[i] != l[j]] or np.empty((0, 2)), int).reshape(-1, 2)
    return V, boy, C, e

def deri_olc(s, o, F, H=None):
    V, boy, C, e = H or deri_ciftleri(o); d0 = np.linalg.norm(V[C[:, 0]] - V[C[:, 1]], axis=1); e0 = np.linalg.norm(V[e[:, 0]] - V[e[:, 1]], axis=1); en = [0, F[0], np.array([], int)]; es = [0, F[0], np.array([], int)]
    for f in F:
        s.frame_set(f); ev = o.evaluated_get(bpy.context.evaluated_depsgraph_get()); m = ev.to_mesh(); q = ag_nokta(m) if len(m.vertices) == len(V) else None; ev.to_mesh_clear()
        if q is None: return None
        if len(C):
            a = np.linalg.norm(q[C[:, 0]] - q[C[:, 1]], axis=1) - d0; k = a > .008 * boy
            if k.sum() >= 4 and a.max() > en[0]: en = [float(a.max()), f, np.unique(C[k])]
        a = np.linalg.norm(q[e[:, 0]] - q[e[:, 1]], axis=1); k = (a > 3 * e0) & (a - e0 > .02 * boy)
        if k.sum() >= 6 and a[k].max() > es[0]: es = [float((a - e0)[k].max()), f, np.unique(e[k])]
    return en, es

def deri_tara(s, o, f0, f1, adim):
    if len(o.data.vertices) > 400000 or not o.vertex_groups: return []
    r = deri_olc(s, o, range(f0, f1 + 1, max(adim, (f1 - f0) // 60)))
    if not r: return []
    k = max(o.matrix_world.to_scale()) * 100; B = []
    if len(r[0][2]): B.append(Bulgu("YIRTIK", o, r[0][1], f"skin parts separate by {r[0][0] * k:.1f} cm ({len(r[0][2])} points)", ("deri",)))
    if len(r[1][2]): B.append(Bulgu("ESNEME", o, r[1][1], f"skin overstretches, up to {r[1][0] * k:.1f} cm ({len(r[1][2])} points)", ("deri",)))
    return B

def agirlik_oku(o, m=None):
    m = m or o.data; W = np.zeros((len(m.vertices), len(o.vertex_groups)), 'f4')
    for v in m.vertices:
        for g in v.groups:
            if g.group < W.shape[1]: W[v.index, g.group] = g.weight
    return W, range(len(W))

def agirlik_yaz(o, W, I):
    I = [int(i) for i in I]
    for g in o.vertex_groups:
        if not g.lock_weight: g.remove(I)
    for i in I:
        for j in np.nonzero(W[i] > .002)[0]: o.vertex_groups[int(j)].add([i], float(W[i, j]), 'REPLACE')

def deri_onar(s, o, f0, f1, adim):
    """Ayrilan yerde kemik agirliklarini komsulara yayar; olcum iyilesmezse geri alir."""
    ark = o.find_armature()
    if not ark: return False
    F = range(f0, f1 + 1, max(adim, (f1 - f0) // 60)); H = deri_ciftleri(o); V, boy = H[0], H[1]; ilk = deri_olc(s, o, F, H)
    if not ilk: return False
    puan = lambda r: r[0][0] * len(r[0][2]) + r[1][0] * len(r[1][2]); W0, _ = agirlik_oku(o); kd = KDTree(len(V)); kem = np.array([g.name in ark.data.bones and ark.data.bones[g.name].use_deform for g in o.vertex_groups])
    if "ad_ag" not in o: y = o.data.copy(); y.name = o.data.name + "_BACKUP"; y.use_fake_user = True; o["ad_ag"] = y.name
    for i, v in enumerate(V): kd.insert(v, i)
    kd.balance(); en, W = puan(ilk), W0; r = ilk
    for tur in range(4):
        kt = np.unique(np.concatenate([r[0][2], r[1][2]])).astype(int)
        if not len(kt): break
        R = (.03 + .02 * tur) * boy; ag = np.zeros(len(V))
        for i in kt[:3000]:
            for _, j, u in kd.find_range(V[i], 2 * R): ag[j] = max(ag[j], 1 - u / (2 * R))
        ag = np.minimum(1, ag * 1.6); sec = np.nonzero(ag > .01)[0]; ii, jj = [], []
        for i in sec: n = [j for _, j, _ in kd.find_n(V[i], 24)] + [j for _, j, _ in kd.find_range(V[i], .006 * boy)][:40]; ii += [i] * len(n); jj += n
        ii, jj = np.array(ii), np.array(jj); Y = W.copy()
        for _ in range(12):
            T = np.zeros_like(Y); k = np.bincount(ii, minlength=len(V)); np.add.at(T, ii, Y[jj]); T = T / np.maximum(k, 1)[:, None]; m = (ag * (k > 0))[:, None]; Z = Y * (1 - m) + T * m; Y = np.where(kem, Z, Y)
        t = Y[:, kem].sum(1, keepdims=True); Y[:, kem] /= np.maximum(t, 1e-6); agirlik_yaz(o, Y, sec); y = deri_olc(s, o, F, H); p = puan(y)
        if p < en * .97: en, W, r = p, Y, y
        else: agirlik_yaz(o, W, sec); break
        if p == 0: break
    return en < puan(ilk)


# ---------------------------------------------------------------- kurk / sac deriden kopuyor mu
def kil_oku(c):
    P = np.empty(len(c.points) * 3, 'f4'); c.attributes['position'].data.foreach_get('vector', P); u = np.empty(len(c.curves), 'i4'); c.curves.foreach_get('first_point_index', u); return P.reshape(-1, 3).astype('f8'), u

def kil_yuzey(o): return o.data.surface if o.data.surface and o.data.surface.type == 'MESH' else (o.parent if o.parent and o.parent.type == 'MESH' else None)

def kil_tara(s, o, f0, f1, adim, orn=2500):
    y = kil_yuzey(o)
    if not y or not len(o.data.curves): return []
    P, u = kil_oku(o.data); sec = np.linspace(0, len(u) - 1, min(orn, len(u))).astype(int); K = np.array(o.matrix_world); D = np.array(y.matrix_world); don = lambda q, M: q @ M[:3, :3].T + M[:3, 3]
    m = y.data; V = don(ag_nokta(m), D); boy = float(np.linalg.norm(np.ptp(V, 0))); b = BVHTree.FromPolygons(V.tolist(), [p.vertices[:] for p in m.polygons]); d0 = np.array([b.find_nearest(v)[3] or 0 for v in don(P[u[sec]], K)]); en = [0, f0, 0]
    for f in range(f0, f1 + 1, max(adim, (f1 - f0) // 24)):
        s.frame_set(f); dg = bpy.context.evaluated_depsgraph_get(); e = o.evaluated_get(dg)
        if len(e.data.curves) != len(u): return []
        q, _ = kil_oku(e.data); q = don(q[u[sec]], np.array(e.matrix_world)); W, F = dunya_ag(y, dg); b = BVHTree.FromPolygons(W, F); a = np.array([b.find_nearest(v)[3] or 0 for v in q]) - d0; k = a > .003 * boy
        if k.sum() > max(2, .001 * len(sec)) and a.max() > en[0]: en = [float(a.max()), f, k.mean()]
    return [Bulgu("KURK", o, en[1], f"{en[2] * 100:.1f}% of hairs leave the skin, up to {en[0] * 100:.1f} cm", ("kil",))] if en[0] else []

def kil_onar(s, o):
    """Her kili kendi ucgenine baglar (hazir dugum UV dikislerinde yanlis yere tutturabiliyor)."""
    y = kil_yuzey(o); m = y.data; m.calc_loop_triangles(); M = np.array(o.matrix_world.inverted() @ y.matrix_world); V = ag_nokta(m) @ M[:3, :3].T + M[:3, 3]; tv = np.empty(len(m.loop_triangles) * 3, 'i4'); m.loop_triangles.foreach_get('vertices', tv); tv = tv.reshape(-1, 3)
    P, u = kil_oku(o.data); b = BVHTree.FromPolygons(V.tolist(), tv.tolist()); n = len(u); T = np.zeros(n, int); R = np.zeros((n, 3))
    for i in range(n): h = b.find_nearest(P[u[i]]); T[i] = h[2]; R[i] = h[0]
    A, B, C = V[tv[T, 0]], V[tv[T, 1]], V[tv[T, 2]]; a, c, r = B - A, C - A, R - A; ic = lambda p, q: (p * q).sum(1); aa, ac, cc, ra, rc = ic(a, a), ic(a, c), ic(c, c), ic(r, a), ic(r, c); dt = aa * cc - ac * ac; dt[abs(dt) < 1e-30] = 1e-30
    w1 = (cc * ra - ac * rc) / dt; w2 = (aa * rc - ac * ra) / dt; w = np.clip(np.stack([1 - w1 - w2, w1, w2], 1), 0, 1); w /= w.sum(1, keepdims=True); G = A * w[:, :1] + B * w[:, 1:2] + C * w[:, 2:]
    bir = lambda q: q / np.maximum(np.linalg.norm(q, axis=1, keepdims=True), 1e-15); e1 = bir(a); n1 = bir(np.cross(a, c)); b1 = np.cross(n1, e1); say = np.diff(np.append(u, len(P))); ki = np.repeat(np.arange(n), say); of = P - G[ki]; ye = np.stack([(of * q[ki]).sum(1) for q in (e1, b1, n1)], 1)
    def yaz(ad, tur, alan, v):
        q = o.data.attributes.get(ad)
        if q: o.data.attributes.remove(q)
        o.data.attributes.new(ad, tur, alan).data.foreach_set('vector' if tur == 'FLOAT_VECTOR' else 'value', np.asarray(v, 'i4' if tur == 'INT' else 'f4').ravel())
    yaz('ad_yerel', 'FLOAT_VECTOR', 'POINT', ye)
    for i in range(3): yaz(f'ad_v{i}', 'INT', 'CURVE', tv[T, i]); yaz(f'ad_b{i}', 'FLOAT', 'CURVE', w[:, i])
    g = bpy.data.node_groups.new(ONEK + 'KIL', 'GeometryNodeTree')
    for io in ('INPUT', 'OUTPUT'): g.interface.new_socket('Geometry', in_out=io, socket_type='NodeSocketGeometry')
    L = g.links.new; acik = lambda S, ad=None: next(q for q in S if q.enabled and (ad is None or q.name == ad))
    def dg(tp, **k):
        q = g.nodes.new(tp)
        for i, v in k.items(): setattr(q, i, v)
        return q
    def oz(ad, tp): q = dg('GeometryNodeInputNamedAttribute', data_type=tp); q.inputs[0].default_value = ad; return acik(q.outputs, 'Attribute')
    def vm(op, p, q=None, sc=None):
        z = dg('ShaderNodeVectorMath', operation=op); L(p, z.inputs[0])
        if q is not None: L(q, z.inputs[1])
        if sc is not None: L(sc, z.inputs['Scale'])
        return z.outputs[0]
    gi, go, oi, po = dg('NodeGroupInput'), dg('NodeGroupOutput'), dg('GeometryNodeObjectInfo', transform_space='RELATIVE'), dg('GeometryNodeInputPosition'); oi.inputs['Object'].default_value = y; pt = []
    for i in range(3):
        q = dg('GeometryNodeSampleIndex', data_type='FLOAT_VECTOR', domain='POINT'); L(oi.outputs['Geometry'], q.inputs['Geometry']); L(po.outputs[0], acik(q.inputs, 'Value')); L(oz(f'ad_v{i}', 'INT'), q.inputs['Index']); pt.append(acik(q.outputs))
    s1 = vm('SUBTRACT', pt[1], pt[0]); E1 = vm('NORMALIZE', s1); N1 = vm('NORMALIZE', vm('CROSS_PRODUCT', s1, vm('SUBTRACT', pt[2], pt[0]))); B1 = vm('CROSS_PRODUCT', N1, E1); sx = dg('ShaderNodeSeparateXYZ'); L(oz('ad_yerel', 'FLOAT_VECTOR'), sx.inputs[0]); top = None
    for v, sc in [(pt[i], oz(f'ad_b{i}', 'FLOAT')) for i in range(3)] + [(E1, sx.outputs[0]), (B1, sx.outputs[1]), (N1, sx.outputs[2])]: z = vm('SCALE', v, sc=sc); top = z if top is None else vm('ADD', top, z)
    sp = dg('GeometryNodeSetPosition'); L(gi.outputs[0], sp.inputs['Geometry']); L(top, sp.inputs['Position']); L(sp.outputs[0], go.inputs[0]); kap = []
    for q in o.modifiers:
        if q.type == 'NODES' and q.node_group and any(k.bl_idname == 'GeometryNodeDeformCurvesOnSurface' for k in q.node_group.nodes): q.show_viewport = q.show_render = False; kap.append(q.name)
    o["ad_kapali"] = "|".join(kap); q = o.modifiers.new(ONEK + 'KIL', 'NODES'); q.node_group = g; o.modifiers.move(len(o.modifiers) - 1, 0)


# ---------------------------------------------------------------- eklem, donukluk, kamera, kadraj
def eklem_tara(s, o, f0, f1, desen):
    N = [b.name for b in o.pose.bones if b.bone.use_deform]
    if not N or f1 - f0 < 6: return []
    Q = {n: [] for n in N}; K = []; B = []; AY = ayaklar(o, desen); AC = {b.name: [] for b in AY}
    for f in range(f0, f1 + 1):
        s.frame_set(f); K.append(np.array(o.matrix_world))
        for n in N: b = o.pose.bones[n]; Q[n].append(((b.parent.matrix.inverted() @ b.matrix) if b.parent else b.matrix).to_quaternion())
        for b in AY: k = b.parent; u = k.parent; AC[b.name].append((k.tail - k.head).angle(u.tail - u.head, 0))
    top = np.zeros(f1 - f0)
    for n in N:
        a = np.array([min(q, 2 * math.pi - q) for q in (p.rotation_difference(r).angle for p, r in zip(Q[n], Q[n][1:]))]); top += a; i = int(a.argmax()); m = float(np.median(a)); yan = max(a[i - 1] if i else 0, a[i + 1] if i + 1 < len(a) else 0)
        if a[i] > math.radians(40) and a[i] > 6 * max(m, .01) and a[i] > 2.5 * yan: B.append(Bulgu("EKLEM", o, f0 + i + 1, f"{n}: joint turns {math.degrees(a[i]):.0f} degrees in one frame (knee/elbow may flip)"))
    top += np.array([abs(b - a).sum() for a, b in zip(K, K[1:])]); d = top < 1e-5; fps = s.render.fps / s.render.fps_base; i = 0
    if not d.all():
        while i < len(d):
            j = i
            while j < len(d) and d[j]: j += 1
            if j - i > .7 * fps: B.append(Bulgu("DONUK", o, f0 + i, f"{(j - i) / fps:.1f} s completely frozen (not even breathing)"))
            i = j + 1
    for n in N:   # uzvun kendi ekseninde havlu gibi burulmasi
        b = o.pose.bones[n]
        if not b.parent: continue
        r0 = (b.parent.bone.matrix_local.inverted() @ b.bone.matrix_local).to_quaternion().inverted(); a = []
        for q in Q[n]: q = r0 @ q; q = -q if q.w < 0 else q; a.append(abs(2 * math.atan2(q.y, q.w)) if q.w * q.w + q.y * q.y > .25 else 0)
        a = np.degrees(a); i = int(a.argmax())
        if (a > 110).sum() > 1: B.append(Bulgu("BURULMA", o, f0 + i, f"{n}: twisted {a[i]:.0f} degrees around its own axis, skin wrings like a towel", ("burul", n), n))
    for b in AY:   # bacak tam acilip kilitleniyor
        k = b.parent; u = k.parent; an = np.array(AC[b.name]); q = abs(an[2:] - 2 * an[1:-1] + an[:-2]); i = int(q.argmax())
        if q[i] > math.radians(9) and q[i] > 8 * max(float(np.median(q)), .002) and an[max(0, i - 1):i + 4].min() < math.radians(3): B.append(Bulgu("DIZ", o, f0 + i + 1, f"{u.name}/{k.name}: leg straightens and locks, the knee pops"))
    return B

def kamera_tara(s, f0, f1, konu, adim):
    from bpy_extras.object_utils import world_to_camera_view as gor
    if not s.camera: return [Bulgu("KAMERA", None, f0, "the scene has no active camera")]
    fps = s.render.fps / s.render.fps_base; B = []; iz = []; dis = {o: [] for o in konu}; kap = {o: [] for o in konu}; ic = []
    for f in range(f0, f1 + 1):
        s.frame_set(f); c = s.camera; M = c.matrix_world; p = M.translation; iz.append((c, M.to_quaternion(), p.copy()))
        if (f - f0) % max(adim, 2): continue
        dg = bpy.context.evaluated_depsgraph_get(); H = []
        for v in ((1, 0, 0), (-1, 0, 0), (0, 1, 0), (0, -1, 0), (0, 0, 1), (0, 0, -1)): h = s.ray_cast(dg, p, Vector(v), distance=3); H.append((h[4], h[1] and True, h[2].dot(Vector(v)) > 0) if h[0] else None)
        if all(H) and all(h[2] for h in H) and len({h[0] for h in H}) == 1: ic.append((f, H[0][0]))
        for o in konu:
            e = o.evaluated_get(dg); K = [e.matrix_world @ Vector(v) for v in e.bound_box]; m = sum(K, Vector()) / 8; q = gor(s, c, m); Q = [gor(s, c, v) for v in K]
            if not (0 < q.x < 1 and 0 < q.y < 1 and q.z > 0) and not any(0 < w.x < 1 and 0 < w.y < 1 and w.z > 0 for w in Q): dis[o].append(f); continue
            say = 0; hed = [m] + [m.lerp(v, .45) for v in K]
            for h_ in hed:
                y = h_ - p; h = s.ray_cast(dg, p + y.normalized() * c.data.clip_start, y.normalized(), distance=y.length)
                if h[0] and h[4].name != o.name and h[4].name not in {k.name for k in o.children_recursive} and h[4].name not in {k.name for k in konu}: say += 1
            if say == len(hed): kap[o].append(f)
    if ic: B.append(Bulgu("KAMERA", ic[0][1], ic[0][0], f"camera is inside this object ({len(ic)} samples)"))
    for o in konu:
        if dis[o]: B.append(Bulgu("KADRAJ", o, dis[o][0], f"leaves the frame: frames {dis[o][0]}-{dis[o][-1]}"))
        if len(kap[o]) > 1: B.append(Bulgu("KADRAJ", o, kap[o][0], f"fully hidden by something: frames {kap[o][0]}-{kap[o][-1]}"))
    a = np.array([0 if x[0] != y[0] else (lambda q: min(q, 2 * math.pi - q))(x[1].rotation_difference(y[1]).angle) for x, y in zip(iz, iz[1:])])
    if len(a) > 8:
        h = np.convolve(a, np.ones(6) / 6, 'valid') * fps; i = int(h.argmax())
        if h[i] > math.radians(100): B.append(Bulgu("KAMERA", s.camera, f0 + i, f"turns too fast ({math.degrees(h[i]):.0f} deg/s), viewers cannot follow"))
        k = np.array([0 if x[0] != y[0] else (y[2] - x[2]).length for x, y in zip(iz, iz[1:])])
        for v, ad, en in ((a, "rotation", .02), (k, "position", .02)):
            m = float(np.median(v)); i = int(v.argmax()); yan = max(v[i - 1] if i else 0, v[i + 1] if i + 1 < len(v) else 0)
            if v[i] > max(en, 6 * m) and v[i] > 3 * yan: B.append(Bulgu("KAMERA", s.camera, f0 + i + 1, f"camera {ad} jumps on one frame (fix unless it is a cut)"))
    return B

# ---------------------------------------------------------------- govde: uzuv girmesi, burulma, gercek zemin, denge, ucus
def parcalar(o, ark, enaz=30):
    """Her kose hangi kemige ait (en agir). Kucuk parcalar (parmak vb.) ust kemige katilir."""
    W, _ = agirlik_oku(o); ad = [g.name for g in o.vertex_groups]; kem = [n in ark.data.bones and ark.data.bones[n].use_deform for n in ad]
    if not any(kem): return {}
    W = np.where(np.array(kem), W, 0); k = W.argmax(1); bos = W.max(1) <= 0; P = {}
    for j in np.unique(k[~bos]): P[ad[j]] = np.nonzero((k == j) & ~bos)[0]
    for n in sorted(P, key=lambda n: -len(ark.data.bones[n].parent_recursive)):
        u = ark.data.bones[n].parent
        while u and u.name not in P: u = u.parent
        if len(P[n]) < enaz and u: P[u.name] = np.concatenate([P[u.name], P.pop(n)])
    return P

def ucgen(m): m.calc_loop_triangles(); t = np.empty(len(m.loop_triangles) * 3, 'i4'); m.loop_triangles.foreach_get('vertices', t); return t.reshape(-1, 3)

def govde_hazir(o, ark):
    P = parcalar(o, ark); T = ucgen(o.data); V = ag_nokta(o.data); boy = float(np.ptp(V, 0).max()); sah = np.full(len(V), -1); L = list(P); G = {}
    for i, n in enumerate(L): sah[P[n]] = i
    for i, n in enumerate(L):
        t = T[(sah[T] == i).all(1)]
        if len(t) < 12: continue
        u, y = np.unique(t, return_inverse=True); G[n] = (u, y.reshape(-1, 3).tolist(), u[np.linspace(0, len(u) - 1, min(500, len(u))).astype(int)])
    agac = {n: BVHTree.FromPolygons(V[u].tolist(), y) for n, (u, y, _) in G.items()}; C = []; K = list(G)
    for i, a in enumerate(K):
        for b in K[i + 1:]:   # dinlenmede degen parcalar (komsular) atlanir
            if min((agac[b].find_nearest(v)[3] or 9e9) for v in V[G[a][2]].tolist()) > .012 * boy and not agac[a].overlap(agac[b]): C.append((a, b))
    return G, C, boy

def girme(q, G, a, b, A):
    """a ile b ne kadar ic ice: (derinlik, disari yon, nokta) ; yon a'yi b'den cikarir."""
    for n in (a, b):
        if n not in A: A[n] = BVHTree.FromPolygons(q[G[n][0]].tolist(), G[n][1])
    if not A[a].overlap(A[b]): return 0, None, None
    en = (0, None, None)
    for x, y, i in ((a, b, 1), (b, a, -1)):
        for v in q[G[x][2]].tolist():
            v = Vector(v); h = A[y].find_nearest(v)
            if h[0] is None: continue
            d = v - h[0]; u = d.length
            if u > en[0] and d.dot(h[1]) < -.8 * u: en = (u, h[1] * i, v)
    return en

def sabit_zemin(s, haric, boy):
    """Sahnedeki duran gercek yuzeyler (zemin, basamak, kaya): (agac, ad) listesi."""
    L = []; dg = bpy.context.evaluated_depsgraph_get()
    for o in s.objects:
        if o.type != 'MESH' or o in haric or o.hide_render or o.hide_viewport or len(o.data.polygons) > 400000 or o.name.startswith(ONEK): continue
        if any(egriler(k) for k in [o] + ([o.parent] if o.parent else [])) or any(m.type in {'ARMATURE', 'CLOTH', 'OCEAN', 'SOFT_BODY'} for m in o.modifiers) or o.rigid_body and o.rigid_body.type == 'ACTIVE': continue
        if min(o.dimensions.x, o.dimensions.y) < .3 * boy: continue
        V, F = dunya_ag(o, dg)
        if F: L.append((BVHTree.FromPolygons(V, F), o.name))
    return L

def yer_olc(Z, v, uz):
    """(gomulme, bosluk, zemin adi) : tek nokta icin."""
    v = Vector(v); g = (0, None); b = (9e9, None)
    for t, ad in Z:
        h = t.ray_cast(v, Vector((0, 0, 1)), uz)
        if h[0] is not None and h[1].z > .2 and h[3] > g[0]: g = (h[3], ad)
        h = t.ray_cast(v + Vector((0, 0, 1e-4)), Vector((0, 0, -1)), 50)
        if h[0] is not None and h[3] < b[0]: b = (h[3], ad)
    return g[0], (0 if g[0] else b[0]), g[1] or b[1]

def disarida(p, N):
    """p noktasi N noktalarinin sardigi alanin ne kadar disinda (yatay)."""
    from mathutils.geometry import convex_hull_2d, intersect_point_line, intersect_point_tri_2d
    N = [Vector(n[:2]) for n in N]; p = Vector(p[:2]); H = [N[i] for i in convex_hull_2d(N)]
    if len(H) > 2 and any(intersect_point_tri_2d(p, H[0], a, b) for a, b in zip(H[1:], H[2:])): return 0.
    en = 9e9
    for a, b in zip(H, H[1:] + H[:1]):
        if (b - a).length < 1e-9: en = min(en, (p - a).length); continue
        c, t = intersect_point_line(p, a, b); c = a if t < 0 else b if t > 1 else c; en = min(en, (p - Vector(c[:2])).length)
    return en

def govde_tara(s, o, f0, f1, adim, desen):
    """Tek geciste: uzuv girmesi, ayagin gercek zemine girmesi/havada kalmasi, denge, ziplama fizigi."""
    ark = o.find_armature()
    if not ark or len(o.data.vertices) > 400000: return []
    G, C, boy = govde_hazir(o, ark); olc = max(o.matrix_world.to_scale()); boy *= olc; ad_ = max(1, adim, (f1 - f0) // 90); AY = ayaklar(ark, desen); s.frame_set(f0); Z = sabit_zemin(s, {o}, boy) if AY else []; B = []
    P = parcalar(o, ark, 1) if AY else {}; T = {}
    for b in AY:
        k = [P[n] for n in [b.name] + [c.name for c in b.children_recursive] if n in P]
        if k: T[b.name] = np.concatenate(k)
    F = list(range(f0, f1 + 1, ad_)); D = {c: [] for c in C}; M = []; Y = {n: [] for n in T}
    for f in F:
        s.frame_set(f); e = o.evaluated_get(bpy.context.evaluated_depsgraph_get()); m = e.to_mesh(); q = ag_nokta(m, e.matrix_world) if len(m.vertices) == len(o.data.vertices) else None; e.to_mesh_clear()
        if q is None: return [Bulgu("HATA", o, f, "modifiers change the vertex count, body check could not run")]
        A = {}; M.append(q.mean(0)); kut = {n: (q[g[0]].min(0), q[g[0]].max(0)) for n, g in G.items()}
        for a, b in C: D[a, b].append(girme(q, G, a, b, A)[0] if (kut[a][0] < kut[b][1]).all() and (kut[b][0] < kut[a][1]).all() else 0)
        for n, i in T.items(): v = q[i]; v = v[np.argsort(v[:, 2])[:12]]; r = [yer_olc(Z, x, .25 * boy) for x in v] if Z else []; Y[n].append((max(r, key=lambda x: x[0]) if r else (0, 0, None), min(x[1] for x in r) if r else 0, v[0]))
    es = .02 * boy; M = np.array(M); fps = s.render.fps / s.render.fps_base; br = s.unit_settings.scale_length or 1
    for (a, b), d in D.items():
        d = np.array(d); k = d > es
        if k.sum() < 2 and not (len(d) < 3 and k.any()): continue
        i = int(d.argmax()); L = [x for x in np.nonzero(k)[0]]; u, w = (a, b) if len(ark.data.bones[a].parent_recursive) >= len(ark.data.bones[b].parent_recursive) else (b, a)
        B.append(Bulgu("UZUV", o, F[i], f"{u}: goes {d[i] * 100:.1f} cm into {w} (frames {F[L[0]]}-{F[L[-1]]})", ("uzuv", u, w), u))
    if AY:
        R = ayak_olc(s, ark, [b.name for b in AY], f0, f1)
        for n, y in Y.items():
            g = [x[0][0] for x in y]; dz = []
            if sum(x > .012 * boy for x in g) > 1: i = int(np.argmax(g)); B.append(Bulgu("GOMUK", o, F[i], f"{n}: sinks {g[i] * 100:.1f} cm into '{y[i][0][2]}'", ("ayakz", n), n))
            bos = []
            for a, c in basislar(R[n], .012 * boy):
                j = [i for i, f in enumerate(F) if a <= f - f0 <= c]
                if not j: continue
                bl = min(y[i][1] for i in j); ba = max(g[i] for i in j); dz.append((a, c, ba if ba > .004 * boy else -bl if .004 * boy < bl < .25 * boy else 0))
                if .015 * boy < bl < .25 * boy: bos.append((bl, F[j[0]]))
            if bos: x = max(bos); B.append(Bulgu("BASMIYOR", o, x[1], f"{n}: stays {x[0] * 100:.1f} cm above the ground while stepping", ("ayakz", n), n))
            YUK[ark.name, n] = dz
        z = {n: np.array([min(p[0].z, p[1].z) for p in r]) for n, r in R.items()}; hava = np.all([v > np.percentile(v, 5) + .05 * boy for v in z.values()], 0); i = 0; cz = np.interp(range(f0, f1 + 1), F, M[:, 2])
        while i < len(hava):
            j = i
            while hava[i] and j + 1 < len(hava) and hava[j + 1]: j += 1
            if hava[i] and j - i >= max(6, 3 * ad_) and i > 0 and j < len(hava) - 1:
                t = np.arange(j - i + 1) / fps; g = -2 * np.polyfit(t, cz[i:j + 1], 2)[0] * br
                if not .6 * 9.81 < g < 1.6 * 9.81: B.append(Bulgu("UCUS", o, f0 + (i + j) // 2, f"jump is not realistic: gravity looks like {g:.1f} m/s² (should be 9.8), frames {f0 + i}-{f0 + j}", ("ucus", i, j)))
            i = j + 1
        h = np.linalg.norm(np.gradient(M[:, :2], axis=0), axis=1) * fps / ad_ if len(M) > 2 else np.ones(len(M)); en = [0, 0, 0]
        for i, f in enumerate(F):
            if h[i] > .04 * boy or any(z[n][f - f0] > np.percentile(z[n], 5) + .02 * boy for n in z): continue
            N = [p for r in R.values() for p in r[f - f0]]; x = disarida(M[i], N) if len(N) > 2 else 0
            if x > .05 * boy: en[2] += 1; en[:2] = max((x, f), tuple(en[:2]))
        if en[2] * ad_ > .3 * fps: B.append(Bulgu("DENGE", o, en[1], f"centre of mass is {en[0] * 100:.0f} cm outside the feet, would fall over", ("denge", desen)))
    return B
YUK = {}

def egri_sakla(o, on): return {(c.data_path, c.array_index): [(k.co[:], k.handle_left[:], k.handle_right[:], k.interpolation, k.handle_left_type, k.handle_right_type) for k in c.keyframe_points] for c in egriler(o) if c.data_path.startswith(on)}

def egri_koy(o, on, D):
    cb = anim_utils.action_get_channelbag_for_slot(o.animation_data.action, o.animation_data.action_slot)
    for c in [c for c in cb.fcurves if c.data_path.startswith(on)]:
        K = D.get((c.data_path, c.array_index))
        if K is None: cb.fcurves.remove(c); continue
        c.keyframe_points.clear(); c.keyframe_points.add(len(K))
        for k, v in zip(c.keyframe_points, K): k.co = v[0]; k.interpolation = v[3]; k.handle_left_type, k.handle_right_type = 'FREE', 'FREE'; k.handle_left, k.handle_right = v[1], v[2]; k.handle_left_type, k.handle_right_type = v[4], v[5]
        c.update()

def uzuv_onar(s, o, a, b, f0, f1):
    """Govdeye giren uzvu, en az aci ile ve yumusak giris cikisla disari dondurur; iyilesmezse geri alir."""
    ark = o.find_armature(); k = ark.pose.bones[a]; u = k.parent
    if u and u.name != b and u not in ark.pose.bones[b].parent_recursive: k = u
    if not ark.animation_data or not ark.animation_data.action or any(not c.mute for c in k.constraints) or any(c.type == 'IK' and not c.mute for z in [k] + list(k.children_recursive) for c in z.constraints): return False
    yedekle(ark); G, _, boy = govde_hazir(o, ark); boy *= max(o.matrix_world.to_scale()); on = f'pose.bones["{k.name}"].rotation'; ilk = egri_sakla(ark, on); N = f1 - f0 + 1; yol = {'QUATERNION': 'rotation_quaternion', 'AXIS_ANGLE': None}.get(k.rotation_mode, 'rotation_euler')
    if not yol: return False
    def olc():
        D = np.zeros(N); R = np.zeros((N, 3))
        for i in range(N):
            s.frame_set(f0 + i); e = o.evaluated_get(bpy.context.evaluated_depsgraph_get()); m = e.to_mesh(); q = ag_nokta(m, e.matrix_world); e.to_mesh_clear(); d, y, p = girme(q, G, a, b, {}); D[i] = d
            if d > .002 * boy: r = p - ark.matrix_world @ k.head; x = r.cross(y); R[i] = np.array(x.normalized()) * min(.35, 1.15 * d / max(x.length, .05 * boy)) if x.length > 1e-9 else 0
        return D, R
    D0, R = olc(); D = D0; w = np.exp(-(np.arange(-12, 13) / 4.) ** 2 / 2)
    for _ in range(7):
        if D.max() < .004 * boy: break
        S = np.stack([np.convolve(R[:, j], w, 'same') for j in range(3)], 1); t = np.linalg.norm(S, axis=1).max(); S *= np.linalg.norm(R, axis=1).max() / max(t, 1e-9); on_ = k.rotation_quaternion if yol == 'rotation_quaternion' else k.rotation_euler; Y = []
        for i in range(N):   # once hepsini hesapla, sonra yaz: anahtar eklemek komsu kareleri degistirmesin
            s.frame_set(f0 + i); q0 = k.matrix_basis.to_quaternion(); A = (ark.matrix_world @ k.matrix).to_quaternion() @ q0.inverted(); v = Vector(S[i]); Y.append((A.inverted() @ Quaternion(v.normalized() if v.length else (0, 0, 1), v.length) @ A @ q0) if v.length > 1e-5 else None)
        son = None
        for i in range(N):
            if Y[i] is None and not (i and Y[i - 1] is not None or i < N - 1 and Y[i + 1] is not None): continue
            s.frame_set(f0 + i); q = Y[i] or k.matrix_basis.to_quaternion()
            if yol == 'rotation_quaternion':
                if son and q.dot(son) < 0: q = -q
                k.rotation_quaternion = q; son = q
            else: son = q.to_euler(k.rotation_mode, son or k.rotation_euler); k.rotation_euler = son
            k.keyframe_insert(yol, frame=f0 + i)
        D, R = olc()
    if D.sum() < .6 * D0.sum(): return True
    egri_koy(ark, on, ilk); return False

def ucus_onar(s, o, i, j):
    """Ziplamayi gercek yer cekimi egrisine oturtur (kalkis ve inis yeri ayni kalir)."""
    t_ = delta_hazir(o); fps = s.render.fps / s.render.fps_base; g = 9.81 / (s.unit_settings.scale_length or 1); f0 = s.frame_start; Z = []
    for f in range(f0 + i, f0 + j + 1): s.frame_set(f); e = o.evaluated_get(bpy.context.evaluated_depsgraph_get()); m = e.to_mesh(); Z.append((ag_nokta(m, e.matrix_world)[:, 2].mean(), t_.delta_location.z)); e.to_mesh_clear()
    n = j - i; t_.delta_location.z = Z[0][1]
    for f, (z, d) in enumerate(Z): t_.delta_location.z = d + Z[0][0] + (Z[-1][0] - Z[0][0]) * f / n + .5 * g * (f / fps) * ((n - f) / fps) - z; t_.keyframe_insert("delta_location", index=2, frame=f0 + i + f)

def ilerlet(s, o, vx, vy):
    """Yerinde yuruyusu gercekten yurutur; iskelete bagli olmayan IK hedefleri de birlikte gider."""
    for h in {c.target for b in (o.pose.bones if o.type == 'ARMATURE' else []) for c in b.constraints if getattr(c, "target", None)}:
        u = h
        while u and u != o: u = u.parent
        if not u and not h.parent: ilerlet(s, h, vx, vy)
    if "ad_delta2" not in o: o["ad_delta2"] = list(o.delta_location)
    fps = s.render.fps / s.render.fps_base; x, y = o.delta_location[:2]
    for f in (s.frame_start, s.frame_end):
        o.delta_location.x, o.delta_location.y = x + vx * (f - s.frame_start) / fps, y + vy * (f - s.frame_start) / fps
        for i in (0, 1): o.keyframe_insert("delta_location", index=i, frame=f)
    for c in egriler(o):
        if c.data_path == "delta_location" and c.array_index < 2:
            for k in c.keyframe_points: k.interpolation = 'LINEAR'


# ---------------------------------------------------------------- anahtar azaltma, kemik sabitleme
def poz_iz(s, o, f0, f1):
    R = []
    for f in range(f0, f1 + 1): s.frame_set(f); W = np.array(o.matrix_world); R.append([(W @ np.array(b.matrix))[:3] @ np.array([[0, 0, 0, 1], [0, b.length, 0, 1]]).T for b in o.pose.bones] if o.type == 'ARMATURE' else [W[:3]])
    return np.array(R)

def azalt(s, o, hata=.002):
    """Anahtarlari azaltir; hicbir kemik 'hata' metreden fazla oynamaz. (once, sonra, en buyuk hata)"""
    L = [c for c in egriler(o) if len(c.keyframe_points) > 3 and not c.modifiers and all(k.interpolation == 'BEZIER' or k.interpolation == 'LINEAR' for k in c.keyframe_points)]
    if not L: return 0, 0, 0.
    yedekle(o); f0, f1 = int(min(c.keyframe_points[0].co.x for c in L)), int(math.ceil(max(c.keyframe_points[-1].co.x for c in L))); once = sum(len(c.keyframe_points) for c in egriler(o)); ref = poz_iz(s, o, f0, f1); G = {}
    for c in L: G.setdefault(c.data_path if "quaternion" in c.data_path else (c.data_path, c.array_index), []).append(c)   # dort sayi ayni karelerde
    ham = {k: (np.arange(int(g[0].keyframe_points[0].co.x), int(g[0].keyframe_points[-1].co.x) + 1), None) for k, g in G.items()}; ham = {k: (x, np.array([[c.evaluate(f) for f in x] for c in G[k]])) for k, (x, _) in ham.items() if len(x) > 3}
    boy = max(o.dimensions) or 1; tol = {k: hata * (.6 if "location" in str(k) else .6 / boy) for k in ham}; yol = lambda k: k if isinstance(k, str) else k[0]
    def herm(x, y, d, K):
        i = np.clip(np.searchsorted(K, np.arange(len(x)), 'right') - 1, 0, len(K) - 2); a, b = np.array(K)[i], np.array(K)[i + 1]; h = b - a; t = (np.arange(len(x)) - a) / h; u = 1 - t
        return y[:, a] * (1 + 2 * t) * u * u + y[:, b] * t * t * (3 - 2 * t) + h * (d[:, a] * t * u * u - d[:, b] * t * t * u)
    def kur(k):
        x, y = ham[k]; d = np.gradient(y, axis=1); K = [0, len(x) - 1]
        while len(K) < len(x):
            r = abs(herm(x, y, d, K) - y).max(0)
            if r.max() < tol[k]: break
            K = sorted(set(K) | {int(r.argmax())})
        if len(K) == 2 and abs(y - y[:, :1]).max() < tol[k] * .1: K = [0]
        for c, yy, dd in zip(G[k], y, d):
            c.keyframe_points.clear(); c.keyframe_points.add(len(K))
            for n, (i, p) in enumerate(zip(K, c.keyframe_points)):
                sol = (K[n] - K[n - 1]) / 3 if n else 1; sag = (K[n + 1] - K[n]) / 3 if n + 1 < len(K) else 1; p.co = x[i], yy[i]; p.interpolation = 'BEZIER'; p.handle_left_type = p.handle_right_type = 'FREE'; p.handle_left = x[i] - sol, yy[i] - dd[i] * sol; p.handle_right = x[i] + sag, yy[i] + dd[i] * sag
            c.update()
    for k in ham: kur(k)
    for _ in range(8):
        e = np.linalg.norm(poz_iz(s, o, f0, f1) - ref, axis=-2).max((0, 2)) if o.type == 'ARMATURE' else np.array([abs(poz_iz(s, o, f0, f1) - ref).max()])
        if e.max() <= hata: break
        kot = {o.pose.bones[i].name for i in np.nonzero(e > hata)[0]} if o.type == 'ARMATURE' else set(); kot |= {p.name for n in kot for p in o.pose.bones[n].parent_recursive}
        for k in ham:
            m = re.match(r'pose\.bones\["(.+?)"\]', yol(k))
            if not m or m[1] in kot: tol[k] *= .45; kur(k)
    if e.max() > hata:   # soz tutulamadiysa eski haline don
        y = bpy.data.actions[o.animation_data.action["ad_yedek"]]
        geri_al_eylem(o); return once, once, 0.
    return once, sum(len(c.keyframe_points) for c in egriler(o)), float(e.max())

def geri_al_eylem(k):
    ad = k.animation_data; y = bpy.data.actions[ad.action["ad_yedek"]]; h = ad.action_slot.handle if ad.action_slot else None; c = y.copy(); c.name = y.name.replace("_BACKUP", ""); ad.action = c
    sl = next((q for q in c.slots if q.handle == h), c.slots[0] if len(c.slots) else None)
    if sl: ad.action_slot = sl

def kilitle(s, o, ad, a, c, gecis=4, donus=True):
    """Bir kemigin ucunu a-c kareleri arasinda oldugu yere sabitler, yumusak girer cikar."""
    b = o.pose.bones[ad]; s.frame_set(a); W = o.matrix_world @ b.matrix; uz = b.parent and b.parent.parent
    if o.animation_data and o.animation_data.action: yedekle(o)
    e = bpy.data.objects.new(f"{ONEK}{o.name}_{ad}_KILIT", None); s.collection.objects.link(e); e.matrix_world = W; e.empty_display_size = .1; L = []
    if uz: k = b.parent.constraints.new('IK'); k.chain_count = 2; k.use_tail = True; k.target = e; L.append(k)
    else: k = b.constraints.new('COPY_LOCATION'); k.target = e; L.append(k)
    if donus: k = b.constraints.new('COPY_ROTATION'); k.target = e; L.append(k)
    for n, k in enumerate(L):
        k.name = f"{ONEK}KILIT_{ad}_{a}_{n}"
        for f, v in ((a - gecis, 0), (a, 1), (c, 1), (c + gecis, 0)): k.influence = v; k.keyframe_insert("influence", frame=f)
    s.frame_set(a); return e


# ---------------------------------------------------------------- burulma, denge, inis agirligi, gecikmeli sallanma
def don_yaz(k, f, q, son):
    """Kemik donusunu kendi kipinde yazar; son: onceki karenin degeri (sicrama olmasin)."""
    if k.rotation_mode == 'QUATERNION':
        if son and q.dot(son) < 0: q = -q
        k.rotation_quaternion = q; k.keyframe_insert("rotation_quaternion", frame=f); return q
    if k.rotation_mode == 'AXIS_ANGLE': a, w = q.to_axis_angle(); k.rotation_axis_angle = (w, *a); k.keyframe_insert("rotation_axis_angle", frame=f); return None
    e = q.to_euler(k.rotation_mode, son) if son else q.to_euler(k.rotation_mode); k.rotation_euler = e; k.keyframe_insert("rotation_euler", frame=f); return e

def bagli(k): return any(not c.mute for c in k.constraints) or any(c.type == 'IK' and not c.mute for z in k.children_recursive for c in z.constraints)

def burulma_onar(s, o, ad, f0, f1, pay=.5):
    """Kemigin kendi eksenindeki donusunun yarisini ust kemige verir; kemigin dunyadaki yeri ve yonu degismez."""
    b = o.pose.bones[ad]; u = b.parent
    if not u or not u.parent or bagli(b) or bagli(u) or (b.bone.head_local - u.bone.tail_local).length > .15 * u.bone.length or not o.animation_data or not o.animation_data.action: return False
    yedekle(o); Y = []; once = 0.
    for f in range(f0, f1 + 1):
        s.frame_set(f); q = b.matrix_basis.to_quaternion(); a = 2 * math.atan2(q.y, q.w)
        while a - once > math.pi: a -= 2 * math.pi
        while a - once < -math.pi: a += 2 * math.pi
        once = a; K = {c.name: c.matrix.copy() for c in u.children}; Y.append((u.matrix_basis.to_quaternion() @ Quaternion((0, 1, 0), a * pay), u.matrix @ Quaternion((0, 1, 0), a * pay).to_matrix().to_4x4(), K))
    su = None; sb = {}
    for i, (q, M, K) in enumerate(Y):
        f = f0 + i; su = don_yaz(u, f, q, su)
        for c in u.children:
            r = (u.bone.matrix_local.inverted() @ c.bone.matrix_local).to_quaternion(); sb[c.name] = don_yaz(c, f, r.inverted() @ M.to_quaternion().inverted() @ K[c.name].to_quaternion(), sb.get(c.name))
    return True

def yumusat(D, sg):
    x = np.arange(-int(4 * sg), int(4 * sg) + 1); w = np.exp(-(x / sg) ** 2 / 2); w /= w.sum(); n = len(x) // 2; E = np.pad(D, ((n, n), (0, 0)), mode='edge'); return np.stack([np.convolve(E[:, j], w, 'valid') for j in range(D.shape[1])], 1)

def kalca_kaydir(s, o, desen, D, f0, f1):
    """Ayaklar yerinde ve ayni yonde kalarak kalcayi D (kare, 3; dunya) kadar kaydirir. Bacak yetmezse kalca biraz coker."""
    AY = ayaklar(o, desen); bal = [b.parent for b in AY]
    if len(AY) < 2: return False
    ata = [k.parent_recursive for k in bal]; h = next((p for p in ata[0] if all(p in a for a in ata)), None)
    if not h or h.bone.use_connect or any(not c.mute for c in h.constraints): return False
    if not o.animation_data or not o.animation_data.action: h.keyframe_insert("location", frame=f0)
    yedekle(o); N = f1 - f0 + 1; D = np.array(D, float); A = {b.name: [] for b in AY}; W = {b.name: [] for b in AY}; dus = np.zeros(N); H = []; T = o.matrix_world.inverted
    for i in range(N):
        s.frame_set(f0 + i); H.append(h.matrix.copy())
        for b, k in zip(AY, bal):
            A[b.name].append(o.matrix_world @ k.tail); W[b.name].append(b.matrix.copy()); r = (o.matrix_world @ k.parent.head) + Vector(D[i]) - A[b.name][-1]; L = .997 * (((o.matrix_world @ k.parent.tail) - (o.matrix_world @ k.parent.head)).length + ((o.matrix_world @ k.tail) - (o.matrix_world @ k.head)).length); y2 = L * L - r.x ** 2 - r.y ** 2
            if r.length > L: dus[i] = max(dus[i], r.z - math.sqrt(max(y2, 0)))
    if dus.max() > 0: w = np.array([dus[max(0, i - 4):i + 5].max() for i in range(N)]); D[:, 2] -= yumusat(w[:, None], 1.5)[:, 0]
    for b, k in zip(AY, bal):
        if any(c.type == 'IK' and not c.mute for c in k.constraints): continue
        e = bpy.data.objects.new(f"{ONEK}{o.name}_{b.name}_YER", None); s.collection.objects.link(e); e.empty_display_size = .05
        for i, v in enumerate(A[b.name]): e.location = v; e.keyframe_insert("location", frame=f0 + i)
        c = k.constraints.new('IK'); c.name = ONEK + "YER"; c.target = e; c.chain_count = 2; c.use_tail = True
    Y = []
    for i in range(N): s.frame_set(f0 + i); m = H[i].copy(); m.translation += o.matrix_world.to_3x3().inverted() @ Vector(D[i]); h.matrix = m; Y.append(h.location.copy())
    for i, v in enumerate(Y): h.location = v; h.keyframe_insert("location", frame=f0 + i)
    for b in AY:
        if any(not c.mute for c in b.constraints): continue
        Q = []
        for i in range(N): s.frame_set(f0 + i); r = (b.parent.bone.matrix_local.inverted() @ b.bone.matrix_local).to_quaternion(); Q.append(r.inverted() @ b.parent.matrix.to_quaternion().inverted() @ W[b.name][i].to_quaternion())
        son = None
        for i, q in enumerate(Q): son = don_yaz(b, f0 + i, q, son)
    return True

def denge_onar(s, o, desen, f0, f1):
    """Agirlik merkezi ayaklarin disina cikan karelerde kalcayi ayaklarin ustune getirir."""
    ark = o.find_armature(); N = f1 - f0 + 1; top = np.zeros((N, 3)); AD = [b.name for b in ayaklar(ark, desen)]; R = ayak_olc(s, ark, AD, f0, f1)
    def olc():
        V = np.zeros((N, 3)); X = np.zeros(N)
        for i in range(N):
            s.frame_set(f0 + i); e = o.evaluated_get(bpy.context.evaluated_depsgraph_get()); m = e.to_mesh(); M = ag_nokta(m, e.matrix_world).mean(0); e.to_mesh_clear(); P = [p for r in R.values() for p in r[i]]; x = disarida(M, P); X[i] = x
            c = np.mean([[p.x, p.y] for p in P], 0) - M[:2]; l = np.linalg.norm(c)
            if x > 0 and l > 1e-6: V[i, :2] = c / l * min(l, 1.25 * x)
        return V, X
    V, X = olc(); ilk = X.max()
    if ilk <= 0: return False
    top = yumusat(V, 3.)
    if not kalca_kaydir(s, ark, desen, top, f0, f1): return False
    for _ in range(3):
        V, X = olc()
        if X.max() < .15 * ilk or not kalca_kaydir(s, ark, desen, yumusat(V, 3.), f0, f1): break
    return True

def inis_ekle(s, o, desen, f0, f1, guc=1.):
    """Her ziplamada kalkistan once comelme, iniste diz kirma ekler (inis hizina gore)."""
    AD = [b.name for b in ayaklar(o, desen)]; fps = s.render.fps / s.render.fps_base; br = s.unit_settings.scale_length or 1
    if len(AD) < 2: return 0
    R = ayak_olc(s, o, AD, f0, f1); boy = max(o.matrix_world.to_scale()) * max(o.dimensions); z = [np.array([min(p[0].z, p[1].z) for p in r]) for r in R.values()]; hv = np.all([v > np.percentile(v, 5) + .03 * boy for v in z], 0); N = len(hv); D = np.zeros((N, 3)); i = n = 0; t = np.arange(N)
    while i < N:
        j = i
        while hv[i] and j + 1 < N and hv[j + 1]: j += 1
        if hv[i] and j - i > 3 and i > 2 and j < N - 3:
            A = guc * min(.13 * boy, .036 * boy * 9.81 * (j - i + 2) / fps / 2); x = np.clip((t - j - 1) / fps / .11, 0, None); D[:, 2] -= A * x * np.exp(1 - x); x = np.clip((i - 1 - t) / fps / .13, 0, None); D[:, 2] -= .8 * A * x * np.exp(1 - x); n += 1
        i = j + 1
    D[hv] = 0; D = yumusat(D, max(1., .05 * fps))   # diz, degmeden hemen once bukulmeye baslar
    return n if n and kalca_kaydir(s, o, desen, D, f0, f1) else 0

def salla(s, o, ad, f0, f1, sert=.5, sonum=.35):
    """Kuyruk, kulak, sac, kemer: etkin kemikten uca kadar her kemik govdeyi gecikerek izler (yay + sonum)."""
    zin = [o.pose.bones[ad]] + list(o.pose.bones[ad].children_recursive); N = f1 - f0 + 1; fps = s.render.fps / s.render.fps_base; g = 9.81 / (s.unit_settings.scale_length or 1)
    if any(bagli(b) for b in zin): return 0
    if o.animation_data and o.animation_data.action: yedekle(o)
    M = {b.name: [] for b in zin + ([zin[0].parent] if zin[0].parent else [])}; Q = {b.name: [] for b in zin}; W = []
    for f in range(f0, f1 + 1):
        s.frame_set(f); W.append(o.matrix_world.copy())
        for n in M: M[n].append(o.matrix_world @ o.pose.bones[n].matrix)
        for b in zin: Q[b.name].append(b.matrix_basis.to_quaternion())
    Y = {}
    for b in zin:
        u = b.parent; X = [(Y[u.name][i] @ M[u.name][i].inverted() @ M[b.name][i]) if u and u.name in Y else M[b.name][i].copy() for i in range(N)]; ln = b.length * max(o.matrix_world.to_scale()); hf = [np.array((m @ Vector((0, b.length, 0)))[:]) for m in X]; w = (1.2 + 3.6 * sert) * math.sqrt(g / max(ln, .02)); x = hf[0].copy(); v = np.zeros(3); alt = max(4, int(w / fps * 6)); dt = 1 / fps / alt; Y[b.name] = []; son = None
        for i in range(N):
            if i:
                hv = (hf[i] - hf[i - 1]) * fps
                for k in range(alt): p = hf[i - 1] + (hf[i] - hf[i - 1]) * ((k + 1) / alt); v += dt * (w * w * (p - x) - 2 * sonum * w * v + 2 * sonum * w * hv * .6); x = x + dt * v
            h = X[i].translation; a = Vector(hf[i]) - h; c = Vector(x) - h; r = a.rotation_difference(c)
            if r.angle > 1.2: r = Quaternion(r.axis, 1.2); c = r @ a
            c = c.normalized() * a.length; x = np.array((h + c)[:]); q = X[i].to_quaternion(); don_ = q.inverted() @ r @ q; m = X[i].copy(); m.translation = (0, 0, 0); m = r.to_matrix().to_4x4() @ m; m.translation = h; Y[b.name].append(m); Q[b.name][i] = Q[b.name][i] @ don_
        for i in range(N): son = don_yaz(b, f0 + i, Q[b.name][i], son)
    return len(zin)


# ---------------------------------------------------------------- yoksay, onceki surumle karsilastirma, resimli rapor
def imza(b): return f"{b.tur}|{b.nesne.name if b.nesne else ''}|{b.kemik or ''}|{'' if b.kemik else re.sub('[0-9.,]+', '#', b.mesaj)[:60]}"

def sayi(b): m = re.search(r'(\d+(?:\.\d+)?)', b.mesaj); return float(m[1]) if m else 0

def karsilastir(B, E, pay=6):
    """E: onceki bulgular. b.durum = yeni / ayni / kotulesti ; donen: giderilenler."""
    ayni = lambda b, e: e["imza"] == imza(b) and abs(e["kare"] - b.kare) <= max(pay, 0 if not b.kemik else 1e9)
    for b in B: k = [e for e in E if ayni(b, e)]; b.durum = "new" if not k else "worse" if sayi(b) > 1.25 * max(e["sayi"] for e in k) else "same"
    return [e for e in E if not any(ayni(b, e) for b in B)]

def kayma_cizelgesi(s, desen):
    """Her ayak icin kare kare yatay kayma (mm); yerde degilken bos."""
    R = {}
    for o in [o for o in s.objects if o.type == 'ARMATURE']:
        L = ayaklar(o, desen)
        if not L: continue
        boy = max(o.matrix_world.to_scale().z * o.dimensions.z, .05); iz = ile(s, lambda: ayak_olc(s, o, [b.name for b in L], s.frame_start, s.frame_end), kemik=True); v, _ = yerinde_hiz(iz, boy, s.render.fps / s.render.fps_base)
        for n, p in iz.items():
            q = kaydir(p, v, s.render.fps / s.render.fps_base) if v else p; y = [None] * len(q)
            for a, c in basislar(q, .012 * boy):
                for i in range(a + 1, c + 1): y[i] = (q[i][0] - q[i - 1][0]).to_2d().length * 1000 * (s.unit_settings.scale_length or 1)
            R[f"{o.name}/{n}"] = y
    return R

def resimli_rapor(s, B, klasor, desen=AYAK, ref=None, ref_kay=0, enk=24, yan=3, onceki=None):
    """HTML: her kusurun agir cekim kareleri, istege bagli referans video, ayak kayma cizgesi, onceki surumle fark."""
    import json, html, shutil, subprocess, base64
    klasor = os.path.abspath(klasor); os.makedirs(klasor, exist_ok=True); K0 = s.frame_current; r = s.render; eski = (r.engine, r.filepath, r.resolution_x, r.resolution_y, r.resolution_percentage, r.image_settings.file_format, s.camera, r.use_compositing, r.use_sequencer, r.film_transparent); json_ = os.path.join(klasor, "findings.json")
    if onceki is None and os.path.exists(json_): onceki = json.load(open(json_, encoding="utf8"))["bulgular"]
    gid = karsilastir(B, onceki) if onceki is not None else []; L = sorted(B, key=lambda b: (b.tur not in AGIR, -(b.durum in ("new", "worse")), b.kare)); fps = r.fps / r.fps_base; R = {}
    kd = bpy.data.cameras.new(ONEK + "RAPOR"); ko = bpy.data.objects.new(ONEK + "RAPOR", kd); s.collection.objects.link(ko); ff = shutil.which("ffmpeg") if ref else None; say = 0; hata = None
    try:
        r.engine = 'BLENDER_WORKBENCH'; r.resolution_x, r.resolution_y, r.resolution_percentage = 300, 300, 100; r.image_settings.file_format = 'JPEG'; r.use_compositing = r.use_sequencer = r.film_transparent = False; ana = s.camera
        for n, b in enumerate(L):
            if say >= enk or not b.nesne or b.nesne.type not in {'MESH', 'ARMATURE', 'CURVES'}: continue
            say += 1; o = b.nesne; ark = o if o.type == 'ARMATURE' else o.find_armature() if o.type == 'MESH' else None; R[n] = []; s.frame_set(b.kare); boy = max(max((ark or o).dimensions), .05) if not ark else max([max(c.dimensions) for c in s.objects if c.type == 'MESH' and c.find_armature() == ark] or [max(ark.dimensions)])
            bak = (Vector((0, -1, .25)) if not ana else ana.matrix_world.translation - o.matrix_world.translation).normalized()
            for f in range(max(s.frame_start, b.kare - yan), min(s.frame_end, b.kare + yan) + 1):
                s.frame_set(f)
                if f == max(s.frame_start, b.kare - yan): hd = (ark.matrix_world @ ark.pose.bones[b.kemik].center) if ark and b.kemik and b.kemik in ark.pose.bones else sum((o.evaluated_get(bpy.context.evaluated_depsgraph_get()).matrix_world @ Vector(v) for v in o.bound_box), Vector()) / 8
                uz = (.75 if ark and b.kemik else 1.7) * boy; kd.lens = 50; kd.clip_start = .01 * boy; kd.clip_end = 100 * boy; ko.location = hd + bak * uz * 1.45; ko.rotation_euler = (-bak).to_track_quat('-Z', 'Y').to_euler(); s.camera = ko; ad = f"k{n:02d}_{f:05d}.jpg"; r.filepath = os.path.join(klasor, ad); bpy.ops.render.render(write_still=True); y = None
                if ff:
                    y = f"r{n:02d}_{f:05d}.jpg"; subprocess.run([ff, "-v", "error", "-y", "-ss", f"{max(0, (f - s.frame_start + ref_kay) / fps):.4f}", "-i", ref, "-frames:v", "1", "-vf", "scale=300:-2", os.path.join(klasor, y)], capture_output=True)
                    if not os.path.exists(os.path.join(klasor, y)): y = None
                R[n].append((f, ad, y))
    except Exception as h: hata = f"{type(h).__name__}: {h}"
    finally:
        r.engine, r.filepath, r.resolution_x, r.resolution_y, r.resolution_percentage, r.image_settings.file_format, s.camera, r.use_compositing, r.use_sequencer, r.film_transparent = eski; bpy.data.objects.remove(ko); bpy.data.cameras.remove(kd); s.frame_set(K0)
    Y = kayma_cizelgesi(s, desen) if desen else {}; E = html.escape
    if Y:
        with open(os.path.join(klasor, "foot_sliding_mm.csv"), "w", encoding="utf8") as d:
            d.write("kare;" + ";".join(Y) + "\n"); [d.write(f"{s.frame_start + i};" + ";".join("" if y[i] is None else f"{y[i]:.2f}".replace(".", ",") for y in Y.values()) + "\n") for i in range(s.frame_end - s.frame_start + 1)]
    H = ["<!doctype html><meta charset=utf-8><meta name=viewport content='width=device-width'><title>Animation report</title><style>:root{color-scheme:light dark}body{font:16px/1.45 system-ui;max-width:900px;margin:auto;padding:16px}.k{border:1px solid #8885;border-radius:8px;padding:12px;margin:12px 0}.k.gizli{opacity:.4}.k h2{font-size:17px;margin:0 0 4px}.r{display:flex;gap:6px;flex-wrap:wrap}.r img{width:300px;max-width:48%}input[type=range]{width:300px;max-width:100%}button{font:inherit;margin:4px 4px 0 0;min-height:36px}button.s{outline:2px solid #38f}svg{width:100%;height:auto}small{opacity:.75}</style>",
         f"<h1>Animation report</h1><p><b>{puan(B)}/100</b>, {len(B)} issues. {E(s.name)}, frames {s.frame_start}-{s.frame_end}</p>"]
    if hata: H.append(f"<p>Some pictures could not be made: {E(hata)}</p>")
    if gid: H.append("<h2>Fixed since the last report</h2><ul>" + "".join(f"<li>frame {e['kare']}, {E(TUR_AD.get(e['tur'], e['tur']))}: {E(e['mesaj'])}" for e in gid) + "</ul>")
    for n, b in enumerate(L):
        g = R.get(n, []); H.append(f"<div class=k data-i=\"{E(imza(b) + '|' + str(b.kare), True)}\"><h2>Frame {b.kare}: {E(TUR_AD.get(b.tur, b.tur))}{' (' + b.durum + ')' if b.durum else ''}</h2><div>{E(b.nesne.name if b.nesne else 'scene')}: {E(b.mesaj)}</div><small>{E(TAVSIYE.get(b.tur, ''))}</small>")
        if g: v = E(json.dumps([[f, a, y] for f, a, y in g]), True); o = min(len(g) - 1, max(0, b.kare - g[0][0])); H.append(f"<div class=r data-k=\"{v}\"><img src='{g[o][1]}' alt='faulty frame'>{f'<img class=y src={chr(39)}{g[o][2]}{chr(39)} alt=reference>' if g[o][2] else ''}</div><input type=range min=0 max={len(g) - 1} value={o} aria-label=Frame><button class=o>Play</button> <small class=n>frame {g[o][0]}</small>")
        H.append("<div><button class=h data-v=fix>To fix</button><button class=h data-v=keep>Keep</button><button class=h data-v=false>False alarm</button></div></div>")
    if Y:
        tp = max([x for y in Y.values() for x in y if x is not None] or [1]) or 1; N = s.frame_end - s.frame_start; H.append("<h2>Foot sliding (mm / frame)</h2><small>In the gaps the foot is in the air. Numbers: foot_sliding_mm.csv</small>")
        for n, y in Y.items():
            p = "".join(f"<circle cx='{30 + 760 * i / max(N, 1):.1f}' cy='{70 - 60 * x / tp:.1f}' r=2.2 fill=currentColor><title>frame {s.frame_start + i}: {x:.2f} mm</title></circle>" for i, x in enumerate(y) if x is not None); H.append(f"<div>{E(n)} <small>max {max([x for x in y if x is not None] or [0]):.1f} mm</small></div><svg viewBox='0 0 800 80'><path d='M30 10V70H790' fill=none stroke=currentColor opacity=.4 /><text x=0 y=14 font-size=10 fill=currentColor>{tp:.1f}</text>{p}</svg>")
    H.append("<button id=kopya>Copy decisions</button><script>const A='ad:'+location.pathname;let S={};try{S=JSON.parse(localStorage[A]||'{}')}catch(e){}document.querySelectorAll('.k').forEach(k=>{const i=k.dataset.i,g=()=>{k.classList.toggle('gizli',S[i]=='keep'||S[i]=='false');k.querySelectorAll('.h').forEach(b=>b.classList.toggle('s',b.dataset.v==S[i]))};k.querySelectorAll('.h').forEach(b=>b.onclick=()=>{S[i]=S[i]==b.dataset.v?'':b.dataset.v;try{localStorage[A]=JSON.stringify(S)}catch(e){}g()});g();const r=k.querySelector('.r');if(!r)return;const L=JSON.parse(r.dataset.k),q=k.querySelector('input'),c=()=>{const x=L[q.value];r.children[0].src=x[1];if(r.children[1]&&x[2])r.children[1].src=x[2];k.querySelector('.n').textContent='frame '+x[0]};q.oninput=c;let t;k.querySelector('.o').onclick=e=>{if(t){clearInterval(t);t=0;e.target.textContent='Play';return}e.target.textContent='Stop';t=setInterval(()=>{q.value=(+q.value+1)%L.length;c()},250)}});document.getElementById('kopya').onclick=()=>navigator.clipboard.writeText(Object.entries(S).filter(x=>x[1]).map(x=>x[1]+': '+x[0]).join('\\n'))</script>")
    yol = os.path.join(klasor, "rapor.html"); open(yol, "w", encoding="utf8").write("\n".join(H)); json.dump({"puan": puan(B), "bulgular": [{"imza": imza(b), "tur": b.tur, "kare": b.kare, "mesaj": b.mesaj, "sayi": sayi(b)} for b in B]}, open(json_, "w", encoding="utf8"), ensure_ascii=False, indent=1); return yol, len(gid), hata


# ---------------------------------------------------------------- bicim degistiren nesneler (benzetim, sekil anahtari)
def hizala(Y):
    """Her kareyi ilk kareye rijit oturtur: geriye yalniz bicim degisikligi kalir. Y: kare x nokta x 3"""
    A = Y[0] - Y[0].mean(0); q = Y - Y.mean(1, keepdims=True); U, _, V = np.linalg.svd(np.einsum('fni,nj->fij', q, A)); D = np.ones((len(Y), 3)); D[:, 2] = np.sign(np.linalg.det(U @ V)); return np.einsum('fni,fij->fnj', q, (U * D[:, None]) @ V)

def donenler(Y, L):
    """Govdeye gore 60 dereceden cok donen parcalarin (teker, pervane) noktalari"""
    Q = hizala(Y); d = np.zeros(len(L), bool)
    for l in np.unique(L):
        w = np.nonzero(L == l)[0]
        if len(w) < 4: continue
        w = w[::max(1, len(w) // 60)]; q = Q[:, w] - Q[:, w].mean(1, keepdims=True); U, _, V = np.linalg.svd(np.einsum('fni,nj->fij', q, q[0])); D = np.ones((len(q), 3)); D[:, 2] = np.sign(np.linalg.det(U @ V)); R = (U * D[:, None]) @ V
        d[L == l] = (np.degrees(np.arccos(np.clip((np.trace(R, axis1=1, axis2=2) - 1) / 2, -1, 1))).max() > 60)
    return d

def yarik_olc(Y, enk=700):
    """Basta komsu olan noktalar acilip sonra geri kapaniyor mu. -> (acilma, kalan oran, acildigi kare, kapandigi kare, cift sayisi) ya da None"""
    n = Y.shape[1]; k = np.linspace(0, n - 1, min(n, enk)).astype(int); P = Y[0][k]; boy = float(np.linalg.norm(np.ptp(P, 0)))
    if len(k) < 20 or boy <= 0: return None
    kd = KDTree(len(P)); [kd.insert(v, i) for i, v in enumerate(P)]; kd.balance(); C = np.array(sorted({(min(i, j), max(i, j)) for i, v in enumerate(P) for _, j, u in kd.find_n(v, 7) if i != j and u < .2 * boy}), int).reshape(-1, 2)
    if len(C) < 10: return None
    Q = Y[:, k]; a = np.linalg.norm(Q[:, C[:, 0]] - Q[:, C[:, 1]], axis=2) - np.linalg.norm(P[C[:, 0]] - P[C[:, 1]], axis=1); w = a.max(0) > .06 * boy
    if w.sum() < max(4, .004 * len(C)): return None
    m = a[:, w].mean(1); i = int(m.argmax()); j = i + int(m[i:].argmin()); return float(m[i]), float(max(0, m[j]) / m[i]), i, j, int(w.sum())

def daire(q):
    """Teker/jant gibi yuvarlak ve ince mi (yonunden bagimsiz). -> cap ya da 0. Egik duran cubuk ve kare daire sayilmaz."""
    if len(q) < 8: return 0
    c = q - q.mean(0); _, S, V = np.linalg.svd(c, full_matrices=False)
    if S[0] <= 1e-9 or S[1] / S[0] < .9: return 0
    r = np.linalg.norm(c @ V[:2].T, axis=1); cap = 2 * float(r.max()); return cap if r.max() / math.sqrt((r * r).mean()) < 1.55 and np.ptp(c @ V[2]) < .6 * cap else 0

def yorunge_olc(Y, L):
    """L: her noktanin parca numarasi. Es iki yuvarlak parca, aralarindaki sabit bir nokta cevresinde birbirini dolaniyor mu. -> [(aci, a, b, kare)]"""
    Q = hizala(Y); R = []; T = []
    for l in np.unique(L):
        g = daire(Q[0][L == l])
        if g: T.append((l, Q[:, L == l].mean(1), g))
    for i, (a, A, ca) in enumerate(T):
        for b, B, cb in T[i + 1:]:
            d = B - A; u = np.linalg.norm(d, axis=1); o = (A + B) / 2
            if any(cc > 1.8 * ca and np.linalg.norm(C[0] - o[0]) < .6 * cc and cc > .8 * u[0] for _, C, cc in T): continue   # bijon: daha buyuk bir tekerin ustunde
            if abs(ca / cb - 1) > .1 or u[0] < .95 * ca or u[0] > 3 * ca or np.ptp(u) > .15 * u[0] or np.linalg.norm(o - o[0], axis=1).max() > .35 * u[0]: continue
            f = np.degrees(np.arccos(np.clip((d @ d[0]) / (u * u[0]), -1, 1)))
            if f.max() > 25: R.append((float(f.max()), a, b, int((f > 25).argmax())))
    return sorted(R, key=lambda r: -r[0])

def teker_bozuk(Y, L, ilk=None):
    """Bastan yuvarlak ve ince olan parca (teker, jant) seklini koruyor mu: yarisi donup yarisi durursa yirtilir. -> [(sapma orani, parca, kare)]
    ilk: noktalarin dinlenme hali; verilirse daha ilk karede bozuk olan da yakalanir"""
    R = []; e = 0 if ilk is None else 1
    if e: Y = np.concatenate([np.asarray(ilk)[None], Y])
    for l in np.unique(L):
        w = np.nonzero(L == l)[0]; q = Y[:, w]; g = daire(q[0]) if len(w) >= 12 else 0
        if not g: continue
        q = hizala(q); a = np.linalg.norm(q - q[0] + q[0].mean(0), axis=2).max(1) / g
        if a.max() > .3: R.append((float(a.max()), l, max(0, int((a > .3).argmax()) - e)))
    return sorted(R, key=lambda r: -r[0])

def bicim_tara(s, o, f0, f1, adim):
    """Iskeletsiz ama bicim degistiren (benzetim, sekil anahtari, onbellek) nesne: kendi kendine duzelen kirik, birbirini dolanan tekerler."""
    F = list(range(f0, f1 + 1, max(1, adim, (f1 - f0) // 150))); m = o.data; n = len(m.vertices)
    if n < 20 or n > 400000 or len(F) < 5: return []
    l, _ = adalar(m); k = np.unique(np.concatenate([np.linspace(0, n - 1, min(n, 1500)).astype(int)] + [i[::max(1, len(i) // 40)] for i in (np.nonzero(l == a)[0] for a in np.unique(l)[:60])])); Y = []
    for f in F:
        s.frame_set(f); e = o.evaluated_get(bpy.context.evaluated_depsgraph_get()); g = e.to_mesh(); q = ag_nokta(g, e.matrix_world) if len(g.vertices) == n else None; e.to_mesh_clear()
        if q is None: return []
        Y.append(q[k])
    Y = np.array(Y); B = []; sb = ~donenler(Y, l[k]); r = yarik_olc(Y[:, sb]) if sb.sum() > 20 else None
    if r and r[1] < .5: B.append(Bulgu("IYILESME", o, F[r[3]], f"a {r[0] * 100:.0f} cm gap that opens at frame {F[r[2]]} closes by itself ({r[1] * 100:.0f}% left)"))
    y = yorunge_olc(Y, l[k]) if len(np.unique(l)) > 1 else []
    t = teker_bozuk(Y, l[k], ag_nokta(m, o.matrix_world)[k])
    if t: B.append(Bulgu("TEKER", o, F[t[0][2]], f"round part (wheel) loses its shape: half of it may turn while the rest stands still ({t[0][0] * 100:.0f}% off, {len(t)} parts)"))
    if y: B.append(Bulgu("YORUNGE", o, F[y[0][3]], f"two wheels orbit each other instead of turning on their own axles ({y[0][0]:.0f} degrees, {len(y)} pairs)"))
    return B

def sahne_tara(s):
    """Pisirilmemis benzetim, erken biten hareket, olceksiz iskelet."""
    B = []; son = None; fps = s.render.fps / s.render.fps_base
    for o in s.objects:
        for m in o.modifiers:
            pc = getattr(m, "point_cache", None) if m.type in {'CLOTH', 'SOFT_BODY'} else (m.particle_system.point_cache if m.type == 'PARTICLE_SYSTEM' and m.particle_system.settings.physics_type != 'NO' and m.particle_system.settings.type == 'EMITTER' else None)
            if pc and not pc.is_baked: B.append(Bulgu("ONBELLEK", o, s.frame_start, f"'{m.name}' simulation is not baked, the render may differ"))
        if o.type == 'ARMATURE' and max(o.scale) - min(o.scale) > 1e-3: B.append(Bulgu("BAG", o, s.frame_start, "armature scale differs per axis, it will stretch unevenly"))
        for k in (o, o.data):
            for c in egriler(k) if k and hasattr(k, "animation_data") else []:
                if len(c.keyframe_points) and not c.modifiers: son = max(son or -1e9, c.keyframe_points[-1].co.x)
    w = s.rigidbody_world
    if w and w.enabled and w.collection and len(w.collection.objects) and not w.point_cache.is_baked: B.append(Bulgu("ONBELLEK", None, s.frame_start, "rigid body simulation is not baked"))
    if son is not None and s.frame_end - son > .7 * fps: B.append(Bulgu("BITIS", None, int(son), f"motion ends at frame {int(son)}, the scene runs {(s.frame_end - son) / fps:.1f} s longer"))
    return B

def dongu_tara(s, f0, f1):
    """Dongu videosu: son kareden ilk kareye gecis dikissiz mi."""
    def al(f): s.frame_set(f); return {o.name: np.array(o.matrix_world) for o in s.objects if o.type in {'MESH', 'CAMERA', 'ARMATURE', 'LIGHT'}} | {(o.name, b.name): np.array(o.matrix_world @ b.matrix) for o in s.objects if o.type == 'ARMATURE' for b in o.pose.bones}
    a, b, c = al(f0), al(f1), al(f1 - 1); B = []
    for k in a:
        ad = abs(b[k] - c[k]).max(); g = abs(a[k] - b[k]).max()
        if g > max(.004, 2.5 * ad): B.append((g, k))
    B.sort(key=lambda x: -x[0]); return [Bulgu("DONGU", s.objects[k if isinstance(k, str) else k[0]], f1, f"visible loop seam: {k if isinstance(k, str) else k[1]} jumps {g:.3f}") for g, k in B[:3]]

def puan(B): return max(0, 100 - sum(12 if k[0] in AGIR else 4 for k in {(b.tur, b.nesne and b.nesne.name) for b in B}))

def rapor(s, B):
    ad = "Animation Report"; t = bpy.data.texts.get(ad) or bpy.data.texts.new(ad); t.clear(); t.write(f"ANIMATION REPORT  {time.strftime('%Y-%m-%d %H:%M')}\nScene: {s.name}  frames {s.frame_start}-{s.frame_end}\nScore: {puan(B)}/100, {len(B)} issues\n\n")
    for b in sorted(B, key=lambda b: (b.tur not in AGIR, b.kare)): t.write(f"[{'MAJOR' if b.tur in AGIR else 'minor'}] frame {b.kare:>5}  {TUR_AD.get(b.tur, b.tur):<22} {b.nesne.name if b.nesne else '-'}: {b.mesaj}{'  (fixable)' if b.onar else ''}\n")
    if bpy.data.filepath:
        try: open(os.path.splitext(bpy.data.filepath)[0] + "_animation_report.txt", "w", encoding="utf8").write(t.as_string())
        except OSError: pass
    return t


# ---------------------------------------------------------------- ana islev
SON = []
def tara(s, ayak=True, zemin=True, carpis=True, zemin_z=0., adim=2, kay=.01, desen=AYAK, secili=None, deri=True, kil=True, kamera=True, dongu=False, ilerle=None, govde=True, bicim=True):
    """secili: konu nesneleri (yere girme, ic ice gecme, kadraj). Digerleri butun sahnede."""
    global SON
    k0 = s.frame_current; f0, f1 = s.frame_start, s.frame_end; g = secili or []; mesh = [o for o in g if o.type == 'MESH']; I = []
    I.append(lambda: bag_tara(s) + sahne_tara(s) + veri_tara(s, f0, f1))
    for o in list(s.objects):
        if o.name.startswith(ONEK): continue
        I.append(lambda o=o: egri_tara(o, f0, f1) + titreme_tara(o, f0, f1))
        gorunur = not o.hide_render
        if o.type == 'ARMATURE':
            if ayak: I.append(lambda o=o: ile(s, lambda: ayak_tara(s, o, f0, f1, desen, kay), kemik=True))
            I.append(lambda o=o: ile(s, lambda: eklem_tara(s, o, f0, f1, desen), kemik=True))
        if deri and gorunur and o.type == 'MESH' and any(m.type == 'ARMATURE' and m.object for m in o.modifiers): I.append(lambda o=o: ile(s, lambda: deri_tara(s, o, f0, f1, adim)))
        if govde and gorunur and o.type == 'MESH' and any(m.type == 'ARMATURE' and m.object for m in o.modifiers): I.append(lambda o=o: ile(s, lambda: govde_tara(s, o, f0, f1, adim, desen)))
        if bicim and gorunur and o.type == 'MESH' and not any(m.type == 'ARMATURE' for m in o.modifiers) and ((o.data.shape_keys and egriler(o.data.shape_keys)) or any(m.type in {'MESH_CACHE', 'MESH_SEQUENCE_CACHE', 'SOFT_BODY', 'NODES', 'CLOTH'} for m in o.modifiers)): I.append(lambda o=o: ile(s, lambda: bicim_tara(s, o, f0, f1, adim), o))
        if kil and gorunur and o.type == 'CURVES': I.append(lambda o=o: ile(s, lambda: kil_tara(s, o, f0, f1, adim), o))
    if zemin: I += [lambda o=o: ile(s, lambda: zemin_tara(s, o, zemin_z, f0, f1, adim)) for o in mesh]
    if carpis and len(mesh) > 1: I.append(lambda: ile(s, lambda: carpis_tara(s, mesh, f0, f1, adim)))
    if kamera: I.append(lambda: ile(s, lambda: kamera_tara(s, f0, f1, mesh, adim)))
    if dongu: I.append(lambda: dongu_tara(s, f0, f1))
    B = []
    try:
        for i, q in enumerate(I):
            try: B += q()
            except re.error: raise
            except Exception as h: B.append(Bulgu("HATA", None, k0, f"a check failed: {type(h).__name__}: {h}"))   # sessizce atlama
            if ilerle: ilerle((i + 1) / len(I))
    finally: s.frame_set(k0)
    yok = set(s.get('ad_yoksay', '').split('\n')); B = [b for b in B if imza(b) not in yok]; gor = set(); SON = [b for b in B if not ((b.tur, b.nesne and b.nesne.name, b.kare, b.mesaj) in gor or gor.add((b.tur, b.nesne and b.nesne.name, b.kare, b.mesaj)))]; return SON

def onar(s, B, desen=AYAK, kay=.01, adim=2):
    """Sira: egriler, deri, kurk, zemin, en son ayaklar (oncekiler ayagi oynatir, o yuzden ayak yeniden olculur)."""
    k0 = s.frame_current; n = 0; f0, f1 = s.frame_start, s.frame_end; ozel = {"zemin", "ayak", "havada", "deri", "kil", "uzuv", "ayakz", "burul"} | ELLE; gor = set(); tek = len(B) == 1
    if tek and B[0].onar and B[0].onar[0] in ELLE:
        o, x = B[0].nesne, B[0].onar
        if x[0] == "yerinde": ilerlet(s, o, x[1], x[2])
        elif x[0] == "denge": n = ile(s, lambda: denge_onar(s, o, x[1], f0, f1)); s.frame_set(k0); return int(n)
        else: ile(s, lambda: ucus_onar(s, o, x[1], x[2]))
        s.frame_set(k0); return 1
    for b in B:
        if b.onar and b.onar[0] not in ozel: egri_onar(b.nesne, b.onar); n += 1
    for b in B:
        if b.onar and b.onar[0] == "uzuv": n += bool(ile(s, lambda: uzuv_onar(s, b.nesne, b.onar[1], b.onar[2], f0, f1)))
    for b in B:
        if b.onar and b.onar[0] == "burul": n += bool(ile(s, lambda: burulma_onar(s, b.nesne, b.onar[1], f0, f1), kemik=True))
    for tur in ("deri", "kil", "zemin", "havada"):
        for b in B:
            if not b.onar or b.onar[0] != tur or (tur, b.nesne) in gor: continue
            gor.add((tur, b.nesne))
            if tur == "deri": n += bool(ile(s, lambda: deri_onar(s, b.nesne, f0, f1, adim)))
            elif tur == "kil": kil_onar(s, b.nesne); n += 1
            elif tur == "zemin": ile(s, lambda: zemin_onar(s, b.nesne, b.onar[1], f0, f1)); n += 1
            else: t = delta_hazir(b.nesne); t.delta_location.z -= b.onar[1]; n += 1
    for b in B:   # gercek zemine oturtma
        if b.onar and b.onar[0] == "ayakz" and ("z", b.nesne, b.onar[1]) not in gor:
            gor.add(("z", b.nesne, b.onar[1])); o = b.nesne.find_armature()
            if not any(c.name.startswith(ONEK) for c in o.pose.bones[b.onar[1]].parent.constraints): ile(s, lambda: ayak_onar(s, o, b.onar[1], f0, f1, YUK.get((o.name, b.onar[1]), ())), kemik=True); n += 1
    if desen and (any(b.onar and b.onar[0] == "ayak" for b in B) or n and not tek):
        for o in [o for o in s.objects if o.type == 'ARMATURE']:
            for b in ile(s, lambda: ayak_tara(s, o, f0, f1, desen, kay), kemik=True):
                if b.onar and not any(c.name.startswith(ONEK) for c in o.pose.bones[b.onar[1]].parent.constraints): ile(s, lambda: ayak_onar(s, o, b.onar[1], f0, f1), kemik=True); n += 1
    s.frame_set(k0); return n


# ---------------------------------------------------------------- arayuz
class AD_Satir(bpy.types.PropertyGroup):
    tur: bpy.props.StringProperty(); nesne: bpy.props.StringProperty(); kare: bpy.props.IntProperty(); mesaj: bpy.props.StringProperty(); kemik: bpy.props.StringProperty(); onarilir: bpy.props.BoolProperty()

def git(self, c):
    s = c.scene
    if 0 <= s.ad_sec < len(s.ad_liste):
        r = s.ad_liste[s.ad_sec]; s.frame_set(r.kare); o = s.objects.get(r.nesne)
        if o and c.mode == 'OBJECT' and o.name in c.view_layer.objects:
            c.view_layer.objects.active = o

class AD_Ayar(bpy.types.PropertyGroup):
    ayak: bpy.props.BoolProperty(name="Foot sliding", default=True)
    sert: bpy.props.FloatProperty(name="Stiffness", default=.5, min=.05, max=1, description="Low: loose like hair or rope. High: stiff like a short tail")
    desen: bpy.props.StringProperty(name="Foot bone name", default=AYAK, description="Words found in the foot bone names")
    kay: bpy.props.FloatProperty(name="Sliding limit", default=.01, min=.001, unit='LENGTH')
    zemin: bpy.props.BoolProperty(name="Ground penetration (selected)", default=True)
    zemin_z: bpy.props.FloatProperty(name="Ground height", default=0., unit='LENGTH')
    carpis: bpy.props.BoolProperty(name="Overlapping objects (selected)", default=True)
    adim: bpy.props.IntProperty(name="Check every N frames", default=2, min=1, max=20)
    deri: bpy.props.BoolProperty(name="Skin tearing", default=True)
    kil: bpy.props.BoolProperty(name="Fur / hair detaching", default=True)
    kamera: bpy.props.BoolProperty(name="Camera and framing", default=True)
    dongu: bpy.props.BoolProperty(name="Loop seam", default=False, description="Is the jump from last to first frame seamless")
    puan: bpy.props.IntProperty(default=-1)
    govde: bpy.props.BoolProperty(name="Limbs, balance, real ground", default=True, description="Arms entering the body, feet sinking or floating, balance and jump physics")
    ref: bpy.props.StringProperty(name="Reference video", subtype='FILE_PATH', description="Shows the same frame side by side in the report. Needs ffmpeg")
    ref_kay: bpy.props.IntProperty(name="Reference offset (frames)", default=0)
    hata: bpy.props.FloatProperty(name="Allowed deviation", default=.002, min=.0001, unit='LENGTH')
    ilk: bpy.props.IntProperty(name="First", default=1); son: bpy.props.IntProperty(name="Last", default=20); gecis: bpy.props.IntProperty(name="Blend", default=4, min=1)

def doldur(c, B):
    s = c.scene; s.ad_liste.clear()
    for b in B: r = s.ad_liste.add(); r.tur, r.nesne, r.kare, r.mesaj, r.kemik, r.onarilir = b.tur, b.nesne.name if b.nesne else "", b.kare, b.mesaj, b.kemik or "", bool(b.onar)

def calistir(c):
    a = c.scene.ad_ayar; w = c.window_manager; w.progress_begin(0, 100)
    try: B = tara(c.scene, a.ayak, a.zemin, a.carpis, a.zemin_z, a.adim, a.kay, a.desen, list(c.selected_objects), a.deri, a.kil, a.kamera, a.dongu, lambda x: w.progress_update(int(100 * x)), a.govde)
    finally: w.progress_end()
    B.sort(key=lambda b: (b.tur not in AGIR, b.kare)); doldur(c, B); a.puan = puan(B); return B

class AD_OT_tara(bpy.types.Operator):
    bl_idname = "ad.tara"; bl_label = "Scan"; bl_description = "Scans the scene, changes nothing"
    def execute(self, c):
        try: B = calistir(c)
        except re.error: self.report({'ERROR'}, "Foot bone name is not valid"); return {'CANCELLED'}
        self.report({'INFO'}, f"{len(B)} issues, {sum(bool(b.onar) for b in B)} fixable"); return {'FINISHED'}

class AD_OT_onar(bpy.types.Operator):
    bl_idname = "ad.onar"; bl_label = "Fix all fixable"; bl_options = {'REGISTER', 'UNDO'}
    bl_description = "Scans again and fixes. Old actions are kept with the suffix _BACKUP"
    def invoke(self, c, e): return c.window_manager.invoke_confirm(self, e)
    def execute(self, c):
        a = c.scene.ad_ayar; K = calistir(c); ilk = a.puan; n = 0
        for _ in range(3):   # bir duzeltme yenisini ortaya cikarabilir: bitene ya da ilerleme durana kadar
            f = sum(bool(b.onar) and b.onar[0] not in ELLE for b in K)
            if not f: break
            m = onar(c.scene, K, a.desen if a.ayak else '', a.kay, a.adim); n += m; K = calistir(c)
            if not m or sum(bool(b.onar) and b.onar[0] not in ELLE for b in K) >= f: break
        self.report({'INFO'}, f"{n} fixes made, {len(K)} issues left, score {ilk} > {a.puan}"); return {'FINISHED'}

class AD_OT_geri(bpy.types.Operator):
    bl_idname = "ad.geri"; bl_label = "Undo all fixes"; bl_options = {'REGISTER', 'UNDO'}; bl_description = "Removes everything the add-on did and restores the old motion"
    def invoke(self, c, e): return c.window_manager.invoke_confirm(self, e)
    def execute(self, c): n = geri_al(c.scene); c.scene.ad_liste.clear(); c.scene.ad_ayar.puan = -1; self.report({'INFO'}, f"{n} fixes undone"); return {'FINISHED'}

class AD_OT_isaret(bpy.types.Operator):
    bl_idname = "ad.isaret"; bl_label = "Mark on timeline"; bl_options = {'REGISTER', 'UNDO'}; bl_description = "Adds markers on faulty frames; press again to remove them"
    def execute(self, c):
        s = c.scene; E = [m for m in s.timeline_markers if m.name.startswith("AD ")]
        if E: [s.timeline_markers.remove(m) for m in E]
        else: [s.timeline_markers.new(f"AD {TUR_AD.get(r.tur, r.tur)}", frame=r.kare) for r in s.ad_liste]
        return {'FINISHED'}

class AD_OT_rapor(bpy.types.Operator):
    bl_idname = "ad.rapor"; bl_label = "Write report"; bl_description = "Writes a report to the Text Editor and next to the file"
    def execute(self, c): t = rapor(c.scene, SON); self.report({'INFO'}, f"'{t.name}' written"); return {'FINISHED'}

class AD_OT_tek(bpy.types.Operator):
    bl_idname = "ad.tek"; bl_label = "Fix only this"; bl_options = {'REGISTER', 'UNDO'}
    def execute(self, c):
        s = c.scene; a = s.ad_ayar
        if len(SON) != len(s.ad_liste) or not 0 <= s.ad_sec < len(SON): self.report({'WARNING'}, "Scan again first"); return {'CANCELLED'}
        ilk = a.puan; n = onar(s, [SON[s.ad_sec]], a.desen, a.kay, a.adim); calistir(c); self.report({'INFO'}, f"{'Fixed' if n else 'Could not be fixed, original kept'}, score {ilk} > {a.puan}"); return {'FINISHED'}

class AD_OT_yoksay(bpy.types.Operator):
    bl_idname = "ad.yoksay"; bl_label = "Ignore"; bl_options = {'REGISTER', 'UNDO'}; bl_description = "Do not show this finding again in this scene"
    hepsi: bpy.props.BoolProperty()
    def execute(self, c):
        s = c.scene
        if self.hepsi: s["ad_yoksay"] = ""; calistir(c); return {'FINISHED'}
        if len(SON) != len(s.ad_liste) or not 0 <= s.ad_sec < len(SON): return {'CANCELLED'}
        s["ad_yoksay"] = (s.get("ad_yoksay", "") + "\n" + imza(SON[s.ad_sec])).strip(); calistir(c); return {'FINISHED'}

class AD_OT_resimli(bpy.types.Operator):
    bl_idname = "ad.resimli"; bl_label = "Visual report"; bl_description = "Writes and opens a web page with slow motion of the faulty frames. Press again later to compare with the previous one"
    def execute(self, c):
        import tempfile; a = c.scene.ad_ayar; B = calistir(c); f = bpy.data.filepath; k = (os.path.splitext(f)[0] + "_animation_report") if f else os.path.join(tempfile.gettempdir(), "animation_report"); y, g, h = resimli_rapor(c.scene, B, k, a.desen if a.ayak else "", bpy.path.abspath(a.ref) if a.ref else None, a.ref_kay)
        if not bpy.app.background: bpy.ops.wm.path_open(filepath=y)
        self.report({'WARNING' if h else 'INFO'}, h or f"Report: {y}"); return {'FINISHED'}

class AD_OT_azalt(bpy.types.Operator):
    bl_idname = "ad.azalt"; bl_label = "Reduce keys"; bl_options = {'REGISTER', 'UNDO'}; bl_description = "Removes needless keys without changing the motion (selected objects)"
    def execute(self, c):
        k = c.scene.frame_current; R = [azalt(c.scene, o, c.scene.ad_ayar.hata) for o in c.selected_objects]; c.scene.frame_set(k); a, b = sum(r[0] for r in R), sum(r[1] for r in R)
        self.report({'INFO'} if a else {'WARNING'}, f"{a} keys became {b}, largest deviation {max(r[2] for r in R) * 1000:.1f} mm" if a else "No keys to reduce"); return {'FINISHED'}

class AD_OT_kilit(bpy.types.Operator):
    bl_idname = "ad.kilit"; bl_label = "Pin bone"; bl_options = {'REGISTER', 'UNDO'}; bl_description = "Holds the active bone in place between these frames (hand, foot, any bone)"
    @classmethod
    def poll(k, c): return c.object and c.object.type == 'ARMATURE' and c.object.data.bones.active
    def execute(self, c):
        a = c.scene.ad_ayar
        if a.son <= a.ilk: self.report({'ERROR'}, "The last frame must be after the first"); return {'CANCELLED'}
        kilitle(c.scene, c.object, c.object.data.bones.active.name, a.ilk, a.son, a.gecis); return {'FINISHED'}

class AD_OT_salla(bpy.types.Operator):
    bl_idname = "ad.salla"; bl_label = "Delayed swing"; bl_options = {'REGISTER', 'UNDO'}; bl_description = "Makes the chain from the active bone to its tip (tail, ear, hair, belt) follow the body with a delay"
    poll = AD_OT_kilit.poll
    def execute(self, c):
        s = c.scene; k = s.frame_current; n = salla(s, c.object, c.object.data.bones.active.name, s.frame_start, s.frame_end, s.ad_ayar.sert); s.frame_set(k); self.report({'INFO'} if n else {'WARNING'}, f"{n} bones swing" if n else "These bones have constraints, left untouched"); return {'FINISHED'}

class AD_OT_inis(bpy.types.Operator):
    bl_idname = "ad.inis"; bl_label = "Add weight to jumps"; bl_options = {'REGISTER', 'UNDO'}; bl_description = "Adds a crouch before take-off and bent knees on landing; the feet stay in place"
    poll = AD_OT_kilit.poll
    def execute(self, c):
        s = c.scene; k = s.frame_current; n = inis_ekle(s, c.object, s.ad_ayar.desen, s.frame_start, s.frame_end); s.frame_set(k); self.report({'INFO'} if n else {'WARNING'}, f"weight added to {n} jump(s)" if n else "No jump found"); return {'FINISHED'}

class AD_UL_liste(bpy.types.UIList):
    def draw_item(self, c, l, d, r, simge, aktif, ozellik, sira=0, bayrak=0):
        s = l.split(factor=.55); s.label(text=f"{r.kare}  {TUR_AD.get(r.tur, r.tur)}", icon='TOOL_SETTINGS' if r.onarilir else 'ERROR' if r.tur in AGIR else 'INFO'); s.label(text=r.nesne or "scene")

class AD_PT_panel(bpy.types.Panel):
    bl_label = "Animation Doctor"; bl_idname = "AD_PT_panel"; bl_space_type = 'VIEW_3D'; bl_region_type = 'UI'; bl_category = "Anim Doctor"
    def draw(self, c):
        s = c.scene; a = s.ad_ayar; l = self.layout; k = l.column(align=True)
        k.prop(a, "ayak")
        if a.ayak: k.prop(a, "desen", text=""); k.prop(a, "kay")
        k.prop(a, "zemin")
        if a.zemin: k.prop(a, "zemin_z")
        k.prop(a, "carpis"); k.prop(a, "deri"); k.prop(a, "kil"); k.prop(a, "govde"); k.prop(a, "kamera"); k.prop(a, "dongu"); k.prop(a, "adim"); l.operator("ad.tara", icon='VIEWZOOM')
        if a.puan >= 0: l.label(text=f"Score: {a.puan}/100, {len(s.ad_liste)} issues", icon='CHECKMARK' if a.puan == 100 else 'ERROR')
        if s.ad_liste:
            l.template_list("AD_UL_liste", "", s, "ad_liste", s, "ad_sec", rows=8)
            if 0 <= s.ad_sec < len(s.ad_liste):
                r = s.ad_liste[s.ad_sec]; en = max(24, int(c.region.width / (7.2 * c.preferences.system.ui_scale))); k = l.box().column(align=True)
                for q in textwrap.wrap(r.mesaj, en): k.label(text=q)
                k.separator()
                for q in textwrap.wrap(TAVSIYE.get(r.tur, ""), en): k.label(text=q)
            k = l.row(align=True); q = k.row(align=True); q.enabled = 0 <= s.ad_sec < len(s.ad_liste) and s.ad_liste[s.ad_sec].onarilir; q.operator("ad.tek"); k.operator("ad.yoksay").hepsi = False
            l.operator("ad.onar", icon='TOOL_SETTINGS'); k = l.row(align=True); k.operator("ad.isaret", text="Mark"); k.operator("ad.rapor", text="Report"); k.operator("ad.resimli", text="Visual")
        if s.get("ad_yoksay"): l.operator("ad.yoksay", text="Show ignored again").hepsi = True
        l.operator("ad.geri", icon='LOOP_BACK')

class AD_PT_arac(bpy.types.Panel):
    bl_label = "Tools"; bl_idname = "AD_PT_arac"; bl_parent_id = "AD_PT_panel"; bl_space_type = 'VIEW_3D'; bl_region_type = 'UI'; bl_category = "Anim Doctor"; bl_options = {'DEFAULT_CLOSED'}
    def draw(self, c):
        a = c.scene.ad_ayar; l = self.layout; k = l.column(align=True); k.prop(a, "hata"); k.operator("ad.azalt", icon='KEYFRAME'); k = l.column(align=True); r = k.row(align=True); r.prop(a, "ilk"); r.prop(a, "son"); k.prop(a, "gecis"); k.operator("ad.kilit", icon='LOCKED'); k = l.column(align=True); k.prop(a, "sert"); k.operator("ad.salla", icon='FORCE_HARMONIC'); k.operator("ad.inis", icon='SORT_ASC'); k = l.column(align=True); k.prop(a, "ref"); k.prop(a, "ref_kay")

SINIF = (AD_Satir, AD_Ayar, AD_OT_tara, AD_OT_onar, AD_OT_geri, AD_OT_isaret, AD_OT_rapor, AD_OT_tek, AD_OT_yoksay, AD_OT_resimli, AD_OT_azalt, AD_OT_kilit, AD_OT_salla, AD_OT_inis, AD_UL_liste, AD_PT_panel, AD_PT_arac)
def register():
    for k in SINIF: bpy.utils.register_class(k)
    bpy.types.Scene.ad_liste = bpy.props.CollectionProperty(type=AD_Satir); bpy.types.Scene.ad_sec = bpy.props.IntProperty(update=git); bpy.types.Scene.ad_ayar = bpy.props.PointerProperty(type=AD_Ayar)
def unregister():
    for k in ("ad_liste", "ad_sec", "ad_ayar"): delattr(bpy.types.Scene, k)
    for k in reversed(SINIF): bpy.utils.unregister_class(k)
if __name__ == "__main__": register()

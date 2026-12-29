# Animation Doctor for Blender

Finds mistakes in your animation, tells you the exact frame, and fixes what it can. Your original motion is always kept, and one click brings it back.

![Animation Doctor finds two mistakes](images/before.png)

## Install

1. Download **[animation_doctor-4.1.0.zip](https://github.com/alidogankara377-wq/animation-doctor/raw/main/download/animation_doctor-4.1.0.zip)**. Do not unzip it.
2. In Blender open **Edit > Preferences > Get Extensions**, click the small arrow at the top right and choose **Install from Disk**.
3. Pick the zip file.

Made for Blender 5. Tested on Blender 5.3.1 on Windows. It needs nothing else to be installed.

## Use

1. In the 3D Viewport press **N** and open the **Anim Doctor** tab.
2. Select your main objects or character, then press **Scan**. Scanning changes nothing.
3. Click a line in the list to jump to that frame and read what is wrong.
4. Press **Fix only this** or **Fix all fixable**. **Undo all fixes** restores the original motion.

## What it finds

| Area | Checks |
|---|---|
| Motion | one-frame spikes, 360° rotation flips, jitter, robotic linear motion, teleporting, flicker |
| Characters | sliding, sinking or floating feet, limbs inside the body, twisted limbs, flipped joints, popping knees, balance, unreal jumps, frozen poses |
| Mesh and hair | skin tearing or overstretching, hair leaving the skin |
| Crashes and vehicles (new in 4.1) | cracks that close by themselves, wheels that only partly turn, twin-axle wheels orbiting each other |
| Scene | ground penetration, overlapping objects, loop seam, motion that ends too early, unbaked simulations, missing textures, empty targets |
| Camera | camera inside an object, subject out of frame or hidden, turns that are too fast, one-frame jumps |

Not everything can be fixed automatically. Lines with a tool icon can; for the rest you get advice.

## Also included

- **Visual report:** a web page with slow motion of every faulty frame. Run it again later to see what was fixed. It can show a reference video side by side (this one option needs [ffmpeg](https://ffmpeg.org)).
- **Tools:** reduce keys without changing the motion, pin a bone in place, delayed swing for tails, hair and belts, add weight to jumps.

## Good to know

- Foot checks look for bones with *foot*, *paw* or *hoof* in the name. If yours are named differently, change the name in the panel.
- It is a helper, not a judge. Slow motion, flying characters or deliberate cuts can be reported as mistakes; press **Ignore** for those.
- Install one language only, English or Turkish.

## Türkçe

Animasyondaki hataları bulur, hangi karede olduğunu gösterir ve düzeltebildiğini düzeltir. Eski hareket her zaman saklanır, tek tuşla geri gelir.

1. **[animasyon_doktoru-4.1.0.zip](https://github.com/alidogankara377-wq/animation-doctor/raw/main/download/animasyon_doktoru-4.1.0.zip)** dosyasını indir, zip'i açma.
2. Blender'da **Edit > Preferences > Get Extensions** sayfasını aç, sağ üstteki küçük oka basıp **Install from Disk** seç ve zip dosyasını göster.
3. 3D görünümde **N** tuşuna bas, **Anim Doktoru** sekmesini aç, **Tara**'ya bas.

Blender 5 için yapıldı, Windows'ta Blender 5.3.1 ile denendi. Başka bir şey kurmak gerekmez.

## License

[GPL-3.0-or-later](LICENSE). Made by KinetiGlass.

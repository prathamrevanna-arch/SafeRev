import { useEffect, useRef } from "react";

type P = { x: number; y: number; z: number; warm?: boolean; glyph?: string; coverage?: boolean; water?: boolean };

function assembly(): P[] {
  const points: P[] = [];
  const ring = (y: number, radius: number, sides = 40, warm = false) => {
    for (let i = 0; i < sides; i++) {
      const a = (i / sides) * Math.PI * 2;
      points.push({ x: Math.cos(a) * radius, y, z: Math.sin(a) * radius, warm });
    }
  };
  // Threaded inlet
  for (let y = -1.9; y <= -1.15; y += 0.11) ring(y, y < -1.65 ? 0.24 : 0.34, 36);
  for (let t = 0; t < 14; t++) {
    const y = -1.88 + t * 0.055;
    for (let i = 0; i < 28; i += 2) {
      const a = (i / 28) * Math.PI * 2;
      points.push({ x: Math.cos(a) * 0.25, y, z: Math.sin(a) * 0.25 });
    }
  }
  // Hexagonal boss rings and shoulders
  for (const y of [-1.14, -0.98, -0.8]) {
    for (let i = 0; i < 48; i++) {
      const a = (i / 48) * Math.PI * 2;
      const r = 0.46 / Math.cos((a % (Math.PI / 3)) - Math.PI / 6);
      points.push({ x: Math.cos(a) * r, y, z: Math.sin(a) * r });
    }
  }
  ring(-0.77, 0.25, 36);
  // Twin yoke arms as paired curved paths
  for (const sign of [-1, 1]) {
    for (let n = 0; n <= 44; n++) {
      const t = n / 44;
      const x = sign * (0.19 + 0.78 * Math.sin(t * Math.PI * 0.82));
      const y = -0.76 + t * 1.5;
      const z = 0.08 + 0.07 * Math.sin(t * Math.PI);
      points.push({ x, y, z });
      if (n % 2 === 0) points.push({ x, y, z: -z });
    }
  }
  // Thermal bulb — the accent core
  for (let i = 0; i < 170; i++) {
    const vertical = 1 - ((i + 0.5) / 170) * 2;
    const circle = Math.sqrt(1 - vertical * vertical);
    const angle = i * Math.PI * (3 - Math.sqrt(5));
    points.push({ x: 0.12 * circle * Math.cos(angle), y: -0.05 + 0.53 * vertical, z: 0.12 * circle * Math.sin(angle), warm: true });
  }
  // Serrated deflector: concentric rings and radial teeth
  for (const y of [0.82, 0.9, 0.98]) ring(y, 0.56, 52);
  for (let i = 0; i < 48; i++) {
    const a = (i / 48) * Math.PI * 2;
    for (let j = 0; j <= 5; j++) {
      const r = 0.55 + j * 0.055;
      const serration = j === 5 && i % 2 ? 0.045 : 0;
      points.push({ x: Math.cos(a) * (r + serration), y: 0.98 + (j % 2) * 0.035, z: Math.sin(a) * (r + serration) });
    }
  }
  // Light spray coverage rings, revealed on scroll
  for (const r of [0.9, 1.18, 1.46]) {
    for (let i = 0; i < 100; i++) {
      const a = (i / 100) * Math.PI * 2;
      points.push({ x: Math.cos(a) * r, y: 1.03 + 0.03 * Math.sin(a * 6), z: Math.sin(a) * r, warm: i % 5 === 0, coverage: true });
    }
  }
  // A deterministic ASCII water curtain expands from the deflector during the first scroll transition.
  const waterGlyphs = ["·", ":", ".", "'", "·"];
  for (let band = 1; band <= 10; band++) {
    const radius = (band / 10) * 1.85;
    for (let ray = 0; ray < 36; ray++) {
      const angle = (ray / 36) * Math.PI * 2;
      const ripple = Math.sin(angle * 5 + band * 0.45) * 0.025;
      points.push({
        x: Math.cos(angle) * (radius + ripple),
        y: 1.03 + (band / 15) * 1.12 + Math.sin(angle * 3 + band) * 0.025,
        z: Math.sin(angle) * (radius + ripple),
        water: true,
        warm: (ray + band) % 23 === 0,
        glyph: waterGlyphs[(ray + band) % waterGlyphs.length],
      });
    }
  }
  return points;
}

const POINTS = assembly();
const SHADES = ["·", ".", ":", "+", "*", "o"];

export default function SprinklerCanvas() {
  const ref = useRef<HTMLCanvasElement>(null);
  useEffect(() => {
    const canvas = ref.current;
    if (!canvas) return;
    const ctx = canvas.getContext("2d");
    if (!ctx) return;
    const reduced = window.matchMedia("(prefers-reduced-motion: reduce)");
    let frame = 0;
    let raf = 0;
    let scroll = window.scrollY;
    const pointer = { x: 0, y: 0, targetX: 0, targetY: 0 };
    let w = 0; let h = 0; let dpr = 1;
    const resize = () => {
      dpr = Math.min(window.devicePixelRatio || 1, 1.5);
      w = window.innerWidth; h = window.innerHeight;
      canvas.width = Math.floor(w * dpr); canvas.height = Math.floor(h * dpr);
      ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    };
    const onScroll = () => { scroll = window.scrollY; };
    const onPointerMove = (event: PointerEvent) => {
      pointer.targetX = (event.clientX / Math.max(w, 1) - 0.5) * 2;
      pointer.targetY = (event.clientY / Math.max(h, 1) - 0.5) * 2;
    };
    const onPointerLeave = () => { pointer.targetX = 0; pointer.targetY = 0; };
    const clamp = (value: number) => Math.max(0, Math.min(1, value));
    const smooth = (value: number) => { const t = clamp(value); return t * t * (3 - 2 * t); };
    const draw = () => {
      if (!ctx) return;
      ctx.clearRect(0, 0, w, h);
      frame += reduced.matches ? 0 : 0.004;
      const storyProgress = clamp(scroll / Math.max(1, h * 4.7));
      const fade = reduced.matches ? (storyProgress < 0.48 ? 0.92 : 0) : 0.92 * (1 - smooth((storyProgress - 0.39) / 0.18));
      const explode = reduced.matches
        ? (storyProgress > 0.1 && storyProgress < 0.43 ? 1 : 0)
        : smooth((storyProgress - 0.1) / 0.18) * (1 - smooth((storyProgress - 0.38) / 0.18));
      const waterFlow = reduced.matches
        ? (storyProgress >= 0.075 && storyProgress < 0.48 ? 1 : 0)
        : smooth((storyProgress - 0.075) / 0.12) * (1 - smooth((storyProgress - 0.43) / 0.11));
      pointer.x += (pointer.targetX - pointer.x) * 0.045;
      pointer.y += (pointer.targetY - pointer.y) * 0.045;
      const visualProgress = reduced.matches ? 0 : storyProgress;
      const pointerX = reduced.matches ? 0 : pointer.x;
      const pointerY = reduced.matches ? 0 : pointer.y;
      const scale = Math.min(w, h) * (0.23 + 0.045 * visualProgress);
      const cx = w * (0.52 + pointerX * 0.035);
      const cy = h * (0.35 + visualProgress * 0.16 + pointerY * 0.018);
      const angle = reduced.matches ? 0.4 : frame + storyProgress * 1.3 + pointerX * 0.48;
      ctx.textAlign = "center"; ctx.textBaseline = "middle";
      const projected = POINTS.map((p) => {
        let y = p.y;
        if (p.water) {
          y = 1.03 + (p.y - 1.03) * (0.08 + waterFlow * 1.1);
        } else if (explode > 0) {
          if (p.y < -0.75) y -= explode * 0.64;
          else if (p.y > 0.78) y += explode * 0.64;
          else if (Math.abs(p.x) > 0.6) y += Math.sign(p.x) * explode * 0.1;
        }
        const coverageScale = p.water
          ? (0.12 + waterFlow * 0.88) * Math.min(1, w / 1000) * 0.7
          : p.coverage ? 1 + explode * 0.5 : 1;
        const px = p.x * coverageScale;
        const pz = p.z * coverageScale;
        const x0 = px * Math.cos(angle) - pz * Math.sin(angle);
        const z0 = px * Math.sin(angle) + pz * Math.cos(angle) + pointer.y * 0.18;
        const perspective = 3.5 / (3.5 + z0 * 0.16);
        return { x: cx + x0 * scale * perspective, y: cy + y * scale * perspective, z: z0, p };
      }).sort((a, b) => a.z - b.z);
      projected.forEach(({ x, y, z, p }) => {
        if (p.coverage && explode < 0.08) return;
        if (p.water && waterFlow < 0.015) return;
        const shade = p.glyph ?? SHADES[Math.max(0, Math.min(SHADES.length - 1, Math.floor((z + 2.1) * 1.3)))];
        const coverageFade = p.coverage ? clamp(explode * 2) : 1;
        const depthAlpha = 0.3 + Math.min(0.62, 0.18 / (1 + Math.abs(z) * 0.24));
        ctx.globalAlpha = p.water ? Math.min(0.38, fade * waterFlow * 1.7 * depthAlpha) : fade * coverageFade * depthAlpha;
        ctx.fillStyle = p.warm ? "#ff3b00" : p.water ? "#f0f0f0" : `rgb(${145 + Math.floor((z + 2) * 20)},${145 + Math.floor((z + 2) * 20)},${145 + Math.floor((z + 2) * 20)})`;
        ctx.font = `${Math.max(p.water ? 7 : 6, scale * (p.water ? 0.04 : 0.037))}px monospace`;
        ctx.fillText(shade, x, y);
      });
      ctx.globalAlpha = 1;
      raf = window.requestAnimationFrame(draw);
    };
    resize(); onScroll(); draw();
    window.addEventListener("resize", resize); window.addEventListener("scroll", onScroll, { passive: true });
    window.addEventListener("pointermove", onPointerMove, { passive: true }); window.addEventListener("blur", onPointerLeave);
    return () => { cancelAnimationFrame(raf); window.removeEventListener("resize", resize); window.removeEventListener("scroll", onScroll); window.removeEventListener("pointermove", onPointerMove); window.removeEventListener("blur", onPointerLeave); };
  }, []);
  return <canvas className="sprinkler-canvas" ref={ref} aria-hidden="true" />;
}

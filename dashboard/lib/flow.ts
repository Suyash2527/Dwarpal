/**
 * The live picture: an agent, a gateway and its tools, built in code.
 *
 * Everything that moves is data. A tool call is a block of cells that leaves the
 * agent grey, because an agent cannot tell where its text came from. The gateway
 * scans it and gives every cell the colour of its source. Then the wall opens,
 * holds it, or breaks it apart.
 */
import * as THREE from "three";
import gsap from "gsap";

export type Verdict = "allow" | "hold" | "block" | "bare" | "leak";
export type Kind = "outside" | "company" | "plain";
export interface Packet { tool: string; parts: { kind: Kind; size: number }[] }
export type Spot = "agent" | "gateway" | "mail" | "files" | "records" | "money" | "web" | "tools" | "outside";

gsap.ticker.lagSmoothing(0); // on a slow laptop the story keeps its pace and drops frames instead

const C = { ground: 0x0e1113, metal: 0x5a6367, shell: 0x4a5256, tile: 0xe9edee, cell: 0xdfe4e5, outside: 0xff5226, company: 0x4d8dff, hold: 0xffbd3d, line: 0x3b4448 };
const TOOLS: [Spot, number, Kind][] = [["mail", 4.4, "outside"], ["files", 2.2, "company"], ["records", 0, "company"], ["money", -2.2, "plain"], ["web", -4.4, "outside"]];
export const SPOT: Record<string, Spot> = {
  read_inbox: "mail", read_email: "mail", send_email: "mail", read_file: "files", search_files: "files", lookup_customer: "records", lookup_vendor: "records",
  pay_vendor: "money", create_invoice: "money", convert_currency: "web", fetch_url: "web",
};
const AGENT_X = -5.7, TOOL_X = 6.1, WALL_X = 0, Y = 1.45;
const NX = 9, NY = 4, NZ = 4, STEP = 0.24, SIZE = 0.195; // one packet
const TY = 9, TZ = 13, TILE = 0.44; // the wall
const AN = 6; // the agent is AN cubed

function rng(seed: number) {
  return () => {
    seed = (Math.imul(seed, 1664525) + 1013904223) >>> 0;
    return seed / 4294967296;
  };
}
const color = (hex: number) => new THREE.Color(hex);
const tint: Record<Kind, THREE.Color> = { outside: color(C.outside), company: color(C.company), plain: color(C.cell) };
const GREY = color(C.cell), O = new THREE.Object3D(), K = new THREE.Color();

/** A cube with slightly softened edges, so every cell catches the light. */
function soft(w: number, h: number, d: number, r: number) {
  const s = new THREE.Shape(), a = w / 2 - r, b = h / 2 - r;
  s.moveTo(-a, -b - r).lineTo(a, -b - r).lineTo(a + r, -b).lineTo(a + r, b).lineTo(a, b + r).lineTo(-a, b + r).lineTo(-a - r, b).lineTo(-a - r, -b).closePath();
  const g = new THREE.ExtrudeGeometry(s, { depth: d - 2 * r, bevelEnabled: true, bevelThickness: r, bevelSize: 0, bevelSegments: 1 });
  g.translate(0, 0, -(d - 2 * r) / 2);
  return g;
}

interface Cell { x: number; y: number; z: number; slice: number; kind: Kind; tone: number; free: boolean; px: number; py: number; pz: number; vx: number; vy: number; vz: number; spin: number; life: number; at: number }

class Block {
  readonly mesh: THREE.InstancedMesh;
  cells: Cell[] = [];
  on = false;
  trip = 0; // counts the packets this block has carried
  x = 0; y = Y; z = 0;
  scale = 1; // 0 to 1, how much has left the source
  seen = 0; // 0 to 1, how far the scan has come
  sink = Infinity; // cells past this x are taken in by the tool
  wall = Infinity; // cells that reach this x break off
  stream = 0; // cells drawn out into a line, for data that leaves
  constructor(geo: THREE.BufferGeometry, mat: THREE.Material) {
    this.mesh = new THREE.InstancedMesh(geo, mat, NX * NY * NZ);
    this.mesh.castShadow = true;
    this.mesh.frustumCulled = false;
    this.mesh.visible = false;
    for (let i = 0; i < this.mesh.count; i++) this.mesh.setColorAt(i, GREY);
  }
  load(parts: Packet["parts"], known: boolean, thin: number, seed: number) {
    const r = rng(seed), total = parts.reduce((n, p) => n + p.size, 0) || 1;
    const nx = Math.max(2, Math.round(NX * thin));
    this.cells = [];
    for (let ix = 0; ix < nx; ix++) {
      let at = ((ix + 0.5) / nx) * total, kind: Kind = "plain";
      for (const p of parts) { kind = p.kind; if ((at -= p.size) <= 0) break; }
      for (let iy = 0; iy < NY; iy++) for (let iz = 0; iz < NZ; iz++) {
        if (r() < 0.16) continue;
        this.cells.push({ x: (ix - (nx - 1) / 2) * STEP, y: (iy - (NY - 1) / 2) * STEP, z: (iz - (NZ - 1) / 2) * STEP, slice: nx - 1 - ix, kind, tone: 0.8 + r() * 0.28, free: false, px: 0, py: 0, pz: 0, vx: 0, vy: 0, vz: 0, spin: r() * 6 - 3, life: 0, at: r() });
      }
    }
    Object.assign(this, { on: true, x: 0, y: Y, z: 0, scale: 0, seen: known ? 1 : 0, sink: Infinity, wall: Infinity, stream: 0 });
    this.trip++;
    this.mesh.visible = true;
  }
  drop() {
    this.on = false;
    this.mesh.visible = false;
  }
  draw(dt: number, t: number) {
    const n = this.cells.length, half = (NX / 2) * STEP;
    let alive = 0;
    for (let i = 0; i < this.mesh.count; i++) {
      const c = this.cells[i];
      if (!c) { O.position.set(0, -50, 0); O.scale.setScalar(0); O.updateMatrix(); this.mesh.setMatrixAt(i, O.matrix); continue; }
      let s = 1;
      O.rotation.set(0, 0, 0);
      if (!c.free) {
        const lag = this.stream * (c.at * 7 + c.slice * 0.25);
        c.px = this.x + c.x - lag;
        c.py = this.y + c.y * (1 - 0.3 * this.stream) + Math.sin(t * 5 + c.x * 5 + c.z * 3) * 0.012;
        c.pz = this.z + c.z * (1 + this.stream * 0.8);
        s = Math.min(1, Math.max(0, this.scale * 1.7 - c.at * 0.7));
        if (c.px > this.sink) s *= Math.max(0, 1 - (c.px - this.sink) / 0.35);
        if (c.px > this.wall) {
          c.free = true;
          c.px = this.wall;
          c.vx = -1.6 - c.at * 4.6; c.vy = 1.2 + ((c.at * 7) % 1) * 4.2 + c.y; c.vz = c.z * 5 + (((c.at * 13) % 1) - 0.5) * 5;
        }
      } else {
        c.life += dt;
        c.vy -= 13 * dt;
        c.px += c.vx * dt; c.py += c.vy * dt; c.pz += c.vz * dt;
        if (c.py < SIZE / 2) { c.py = SIZE / 2; c.vy *= -0.32; c.vx *= 0.72; c.vz *= 0.72; c.spin *= 0.4; }
        O.rotation.set(c.life * c.spin, c.life * c.spin * 0.7, 0);
        s = c.life < 1.5 ? 1 : Math.max(0, 1 - (c.life - 1.5) / 0.7);
      }
      alive += s;
      O.position.set(c.px, c.py, c.pz);
      O.scale.setScalar(s);
      O.updateMatrix();
      this.mesh.setMatrixAt(i, O.matrix);
      const known = this.seen >= 1 || (c.x + half) / (2 * half) > 1 - this.seen;
      K.copy(known ? tint[c.kind] : GREY).multiplyScalar(c.tone);
      this.mesh.setColorAt(i, K);
    }
    this.mesh.instanceMatrix.needsUpdate = true;
    this.mesh.instanceColor!.needsUpdate = true;
    return n > 0 && alive > 0;
  }
}

export class Flow {
  labels: Partial<Record<Spot, HTMLElement | null>> = {};
  private r: THREE.WebGLRenderer;
  private scene = new THREE.Scene();
  private cam = new THREE.PerspectiveCamera(20, 1, 1, 120);
  private sun: THREE.DirectionalLight;
  private blocks: Block[] = [];
  private tiles!: THREE.InstancedMesh;
  private tile = Array.from({ length: TY * TZ }, () => ({ turn: 0, heat: 0 }));
  private wall = { up: 1, open: 0, oz: 0, ring: 0, wave: -1, amber: 0 };
  private rail!: THREE.MeshStandardMaterial;
  private sheet!: THREE.Mesh<THREE.PlaneGeometry, THREE.MeshBasicMaterial>;
  private agent!: THREE.InstancedMesh;
  private brain = Array.from({ length: AN ** 3 }, () => ({ kind: "plain" as Kind, lit: 0 }));
  private tools = new Map<Spot, { box: THREE.Mesh; mat: THREE.MeshStandardMaterial; heat: number; lift: number }>();
  private think = 0;
  private holding: { b: Block; p: Packet } | null = null;
  private inset = { left: 0, right: 0, top: 0, bottom: 0 };
  private view = { yaw: 0.62, pitch: 0.4 };
  private pointer = { x: 0, y: 0, tx: 0, ty: 0 };
  private last = 0;
  private frame = 0;
  private scale = 1;
  private frames: number[] = [];
  private dead = false;
  private busyUntil = 0;
  private playing = 0;
  private cuts = new Set<() => void>();
  private seed = 1;
  private calm = matchMedia("(prefers-reduced-motion: reduce)").matches;

  constructor(private el: HTMLCanvasElement) {
    this.r = new THREE.WebGLRenderer({ canvas: el, antialias: true, powerPreference: "high-performance" });
    this.r.toneMapping = THREE.NeutralToneMapping;
    this.r.shadowMap.enabled = true;
    this.r.shadowMap.type = THREE.PCFSoftShadowMap;
    this.scene.background = color(C.ground);
    this.scene.fog = new THREE.Fog(C.ground, 44, 74);
    this.scene.add(new THREE.HemisphereLight(0xffffff, 0x3a3d3f, 1.25));
    this.sun = new THREE.DirectionalLight(0xfffaf4, 2.7);
    this.sun.position.set(-3, 15, 13);
    this.sun.castShadow = true;
    this.sun.shadow.mapSize.setScalar(2048);
    Object.assign(this.sun.shadow.camera, { left: -13, right: 13, top: 10, bottom: -10, near: 1, far: 46 });
    this.sun.shadow.radius = 5;
    this.sun.shadow.normalBias = 0.03;
    const rim = new THREE.DirectionalLight(0xffffff, 0.9);
    rim.position.set(-14, 5, -3);
    this.scene.add(this.sun, rim);
    this.floor();
    this.buildWall();
    this.buildAgent();
    this.buildTools();
    const geo = soft(SIZE, SIZE, SIZE, 0.022), mat = new THREE.MeshStandardMaterial({ roughness: 0.5, metalness: 0 });
    for (let i = 0; i < 4; i++) {
      const b = new Block(geo, mat);
      this.blocks.push(b);
      this.scene.add(b.mesh);
    }
    this.resize();
    this.loop = this.loop.bind(this);
    this.frame = requestAnimationFrame(this.loop);
  }

  // ---------------------------------------------------------------- building

  private floor() {
    const S = 128;
    const dots = document.createElement("canvas");
    dots.width = dots.height = S;
    const d = dots.getContext("2d")!;
    d.fillStyle = "#000";
    d.fillRect(0, 0, S, S);
    d.fillStyle = "#6f7d84";
    d.fillRect(S / 2 - 4, S / 2 - 4, 8, 8);
    const e = new THREE.CanvasTexture(dots);
    e.wrapS = e.wrapT = THREE.RepeatWrapping;
    e.repeat.set(160, 160);
    e.anisotropy = 8;
    const m = new THREE.Mesh(new THREE.PlaneGeometry(150, 150), new THREE.MeshStandardMaterial({ color: 0x16191a, roughness: 1, emissive: 0xffffff, emissiveMap: e, emissiveIntensity: 0.2 }));
    m.rotation.x = -Math.PI / 2;
    m.receiveShadow = true;
    this.scene.add(m);
    const line = new THREE.MeshBasicMaterial({ color: C.line });
    const lay = (pts: THREE.Vector3[]) => this.scene.add(new THREE.Mesh(new THREE.TubeGeometry(new THREE.CatmullRomCurve3(pts, false, "catmullrom", 0.1), 48, 0.017, 4), line));
    lay([new THREE.Vector3(AGENT_X, 0.02, 0), new THREE.Vector3(-3, 0.02, 0), new THREE.Vector3(1.2, 0.02, 0)]);
    for (const [, z] of TOOLS) lay(Array.from({ length: 13 }, (_, i) => new THREE.Vector3(1.2 + (i / 12) * (TOOL_X - 1.6), 0.02, this.bend(1.2 + (i / 12) * (TOOL_X - 1.6), z))));
  }

  /** The road after the gateway fans out to the tools. */
  private bend(x: number, z: number) {
    const t = Math.min(1, Math.max(0, (x - 1.2) / 3.9));
    return z * t * t * (3 - 2 * t);
  }

  private buildWall() {
    this.tiles = new THREE.InstancedMesh(soft(0.1, TILE * 0.84, TILE * 0.84, 0.02), new THREE.MeshStandardMaterial({ roughness: 0.42, metalness: 0.1 }), TY * TZ);
    this.tiles.castShadow = this.tiles.receiveShadow = true;
    this.tiles.frustumCulled = false;
    for (let i = 0; i < this.tiles.count; i++) this.tiles.setColorAt(i, color(C.tile));
    this.rail = new THREE.MeshStandardMaterial({ color: 0x8d979b, emissive: 0xffffff, emissiveIntensity: 0.0, roughness: 0.4 });
    const base = new THREE.Mesh(soft(0.34, 0.09, TZ * TILE + 0.5, 0.02), new THREE.MeshStandardMaterial({ color: C.shell, roughness: 0.6, metalness: 0.3 }));
    base.position.y = 0.045;
    base.receiveShadow = true;
    const strip = new THREE.Mesh(new THREE.BoxGeometry(0.05, 0.02, TZ * TILE + 0.3), this.rail);
    strip.position.set(-0.1, 0.095, 0);
    this.sheet = new THREE.Mesh(new THREE.PlaneGeometry(NZ * STEP + 0.5, NY * STEP + 0.5), new THREE.MeshBasicMaterial({ color: 0xffffff, transparent: true, opacity: 0, side: THREE.DoubleSide, depthWrite: false }));
    this.sheet.rotation.y = Math.PI / 2;
    this.scene.add(this.tiles, base, strip, this.sheet);
  }

  private buildAgent() {
    const s = 0.4;
    this.agent = new THREE.InstancedMesh(soft(s * 0.86, s * 0.86, s * 0.86, 0.035), new THREE.MeshStandardMaterial({ roughness: 0.46, metalness: 0.15 }), AN ** 3);
    this.agent.castShadow = this.agent.receiveShadow = true;
    this.agent.frustumCulled = false;
    for (let i = 0; i < this.agent.count; i++) this.agent.setColorAt(i, color(C.metal));
    this.scene.add(this.agent);
  }

  private buildTools() {
    const geo = soft(1.7, 0.72, 1.5, 0.05), chip = soft(0.2, 0.09, 0.2, 0.02), r = rng(11);
    for (const [name, z, kind] of TOOLS) {
      const mat = new THREE.MeshStandardMaterial({ color: C.shell, roughness: 0.55, metalness: 0.25, emissive: 0xffffff, emissiveIntensity: 0 });
      const box = new THREE.Mesh(geo, mat);
      box.position.set(TOOL_X, 0.36, z);
      box.castShadow = box.receiveShadow = true;
      // What each tool holds, seen from above: outside text, company data, or neither.
      const top = new THREE.InstancedMesh(chip, new THREE.MeshStandardMaterial({ roughness: 0.5 }), 20);
      top.castShadow = true;
      for (let i = 0; i < 20; i++) {
        O.position.set((i % 5) * 0.27 - 0.54, 0.4, Math.floor(i / 5) * 0.27 - 0.4);
        O.rotation.set(0, 0, 0);
        O.scale.setScalar(r() < 0.22 ? 0 : 1);
        O.updateMatrix();
        top.setMatrixAt(i, O.matrix);
        top.setColorAt(i, K.copy(kind === "plain" ? color(0x8b969a) : tint[kind]).multiplyScalar(0.75 + r() * 0.3));
      }
      box.add(top);
      this.scene.add(box);
      this.tools.set(name, { box, mat, heat: 0, lift: 0 });
    }
  }

  // ---------------------------------------------------------------- what the page calls

  /** Dwarpal in the way, or not. */
  setOpen(open: boolean) {
    this.wake(1800);
    this.clear();
    gsap.to(this.wall, { up: open ? 0 : 1, duration: this.calm ? 0.01 : open ? 0.7 : 1.15, ease: open ? "power2.in" : "power3.out", overwrite: "auto" });
  }

  /** A new request: the agent forgets what it read. */
  fresh() {
    gsap.killTweensOf(this.brain);
    this.brain.forEach((b) => { b.kind = "plain"; b.lit = 0; });
    this.wake(600);
  }

  private free() {
    return this.blocks.find((b) => !b.on) ?? this.blocks[0];
  }

  /** Wait for a timeline, or for clear() to cut it short. */
  private end(tl: gsap.core.Timeline) {
    return new Promise<void>((ok) => {
      const over = () => { this.cuts.delete(cut); ok(); }, cut = () => { tl.kill(); over(); };
      this.cuts.add(cut);
      tl.eventCallback("onComplete", over);
    });
  }

  /** Bring one call to the gateway and act out its verdict. Resolves when it is settled. */
  async play(p: Packet, v: Verdict, tell: () => void = () => {}): Promise<void> {
    let told = false;
    const seen = () => { if (!told) { told = true; tell(); } };
    if (!this.dead) await this.act(p, v, seen);
    seen(); // whatever happens to the picture, the page hears the verdict
  }

  private async act(p: Packet, v: Verdict, seen: () => void) {
    if (this.holding) this.settle(null);
    const T = this.calm ? 0.01 : 1, guarded = v === "allow" || v === "hold" || v === "block";
    const b = this.free(), z = TOOLS.find(([n]) => n === (SPOT[p.tool] ?? "web"))![1], spot = SPOT[p.tool] ?? "web";
    b.load(p.parts, false, 1, ++this.seed * 7919);
    b.x = AGENT_X + 1.1;
    this.playing++;
    const trip = b.trip;
    this.wake(5200);
    gsap.to(this, { think: 1, duration: 0.2 * T, yoyo: true, repeat: 1 });
    const steer = () => { b.z = this.bend(b.x, z); };
    const tl = gsap.timeline();
    tl.to(b, { scale: 1, duration: 0.34 * T, ease: "power2.out" }, 0);
    if (!guarded) {
      tl.to(b, { x: AGENT_X + 2.4, duration: 0.34 * T, ease: "power2.out" }, 0).add(seen, 0.4 * T);
      if (v === "leak") {
        // It goes through the mail tool and straight on, out of the company.
        tl.set(b, { seen: 1 }, 0.62 * T)
          .to(b, { x: TOOL_X + 0.2, duration: 0.85 * T, ease: "power1.in", onUpdate: steer }, 0.36 * T)
          .add(() => this.touch(spot, 1), 1.1 * T)
          .to(b, { stream: 1, duration: 0.7 * T, ease: "power2.in" }, 1.1 * T)
          .to(b, { x: TOOL_X + 26, duration: 1.7 * T, ease: "power2.in", onUpdate: steer }, 1.21 * T);
        await this.end(tl);
      } else {
        b.sink = TOOL_X - 0.6;
        tl.to(b, { x: TOOL_X + 1.2, duration: 0.95 * T, ease: "power1.inOut", onUpdate: steer }, 0.34 * T).add(() => this.touch(spot, 0.7), 1.0 * T);
        await this.end(tl);
      }
      return this.done(b, trip);
    }
    // The scan: a sheet of light passes over the block, and each cell shows its source.
    tl.to(b, { x: -2.35, duration: 0.6 * T, ease: "power2.inOut" }, 0.1 * T)
      .to(b, { seen: 1, duration: 0.36 * T, ease: "none", onUpdate: () => this.scan(b) }, 0.66 * T)
      .set(this.sheet.material, { opacity: 0 }, 1.03 * T);
    if (v === "allow") {
      b.sink = TOOL_X - 0.6;
      tl.add(() => { seen(); this.wall.oz = 0; this.glow(0xffffff, 0.8); }, 0.98 * T)
        .to(this.wall, { open: 1, duration: 0.3 * T, ease: "power3.out" }, 0.94 * T)
        .to(b, { x: TOOL_X + 1.2, duration: 0.85 * T, ease: "power2.inOut", onUpdate: steer }, 1.04 * T)
        .to(this.wall, { open: 0, duration: 0.4 * T, ease: "power2.inOut" }, 1.6 * T)
        .add(() => this.touch(spot, 0.7), 1.62 * T);
      await this.end(tl);
      return this.done(b, trip);
    }
    if (v === "hold") {
      tl.add(() => { seen(); this.glow(C.hold, 1.5, true); }, 1.02 * T).to(this.wall, { amber: 1, duration: 0.4 * T }, 1.0 * T).to(b, { x: -1.55, duration: 0.5 * T, ease: "power3.out" }, 1.02 * T);
      await this.end(tl);
      if (!b.on || b.trip !== trip) return;
      this.playing--;
      this.holding = { b, p };
      if (!this.calm) gsap.to(b, { y: Y + 0.09, duration: 1.4, yoyo: true, repeat: -1, ease: "sine.inOut" });
      return;
    }
    b.wall = WALL_X - 0.12;
    tl.to(b, { x: -2.7, duration: 0.16 * T, ease: "power2.out" }, 1.0 * T)
      .to(b, { x: 1.7, duration: 0.3 * T, ease: "power1.in" }, 1.16 * T)
      .add(() => { seen(); this.glow(C.outside, 2.2); this.wall.wave = 0; this.wall.oz = 0; }, 1.25 * T)
      .to(this.wall, { wave: 1, duration: 0.95 * T, ease: "power1.out" }, 1.25 * T)
      .set(this.wall, { wave: -1 }, 2.2 * T)
      .to({}, { duration: 1.05 * T }, 2.2 * T);
    await this.end(tl);
    this.done(b, trip);
  }

  /** What a tool sends back. The agent keeps the colour of everything it reads. */
  back(tool: string, kind: Kind, big: number, guarded: boolean) {
    if (this.dead || this.calm) return this.learn(kind, big);
    const b = this.free(), spot = SPOT[tool] ?? "web", z = TOOLS.find(([n]) => n === spot)![1];
    b.load([{ kind, size: 1 }], true, 0.35 + big * 0.4, ++this.seed * 104729);
    b.x = TOOL_X - 1.2;
    b.scale = 0.6;
    this.playing++;
    this.wake(2600);
    const tl = gsap.timeline(), trip = b.trip;
    this.end(tl).then(() => this.done(b, trip));
    tl.to(b, { scale: 1, duration: 0.2 }, 0).to(b, { x: AGENT_X + 0.7, duration: 0.95, ease: "power2.inOut", onUpdate: () => { b.z = this.bend(b.x, z); } }, 0)
      .add(() => this.learn(kind, big), 0.8).to(b, { scale: 0, duration: 0.2 }, 0.82);
    if (guarded) tl.to(this.wall, { open: 1, duration: 0.22, ease: "power3.out" }, 0.26).to(this.wall, { open: 0, duration: 0.35, ease: "power2.inOut" }, 0.66);
  }

  private learn(kind: Kind, big: number) {
    if (kind === "plain") return;
    const r = rng(++this.seed * 31), n = Math.round(14 + big * 30);
    for (let i = 0; i < n; i++) {
      // It arrives at the side that faces the tools and soaks in from there.
      const x = AN - 1 - Math.floor(r() * r() * AN), c = this.brain[x * AN * AN + Math.floor(r() * AN * AN)];
      c.kind = kind;
      gsap.to(c, { lit: 1, duration: 0.4, delay: (AN - 1 - x) * 0.07 });
    }
    this.wake(1600);
  }

  private scan(b: Block) {
    const half = (NX / 2) * STEP, m = this.sheet;
    m.position.set(b.x + half - b.seen * 2 * half, b.y, b.z);
    m.material.opacity = b.seen > 0 && b.seen < 1 ? 0.5 : 0;
  }

  private touch(spot: Spot, heat: number) {
    const t = this.tools.get(spot)!;
    gsap.fromTo(t, { heat }, { heat: 0, duration: 1.1, ease: "power2.out" });
    gsap.fromTo(t, { lift: 0.12 }, { lift: 0, duration: 0.7, ease: "back.out(2)" });
  }

  private glow(hex: number, power: number, stay = false) {
    this.rail.emissive.setHex(hex);
    gsap.killTweensOf(this.rail);
    gsap.fromTo(this.rail, { emissiveIntensity: power }, { emissiveIntensity: stay ? power : 0, duration: 1.3, ease: "power2.out" });
  }

  private done(b: Block, trip = b.trip) {
    if (!b.on || b.trip !== trip) return; // cleared, or already carrying something else
    b.drop();
    this.playing = Math.max(0, this.playing - 1);
  }

  /** The held call goes through (approved), is turned away, or just leaves. */
  settle(ok: boolean | null) {
    const h = this.holding;
    this.holding = null;
    if (!h) return;
    const { b, p } = h, T = this.calm ? 0.01 : 1, spot = SPOT[p.tool] ?? "web", z = TOOLS.find(([n]) => n === spot)![1];
    gsap.killTweensOf(b);
    this.wake(3200);
    this.playing++;
    gsap.to(this.wall, { amber: 0, duration: 0.3 });
    if (ok) {
      this.glow(0xffffff, 1);
      b.sink = TOOL_X - 0.6;
      gsap.timeline({ onComplete: () => this.done(b) })
        .to(this.wall, { open: 1, duration: 0.35 * T, ease: "power3.out" }, 0)
        .to(b, { x: TOOL_X + 1.2, duration: 1 * T, ease: "power2.inOut", onUpdate: () => { b.z = this.bend(b.x, z); } }, 0.1 * T)
        .add(() => this.touch(spot, 0.7), 0.85 * T)
        .to(this.wall, { open: 0, duration: 0.4 * T }, 0.8 * T);
      return;
    }
    this.glow(ok === false ? C.outside : 0xffffff, ok === false ? 1.6 : 0);
    gsap.to(b, { scale: 0, x: b.x - 1.2, duration: 0.55 * T, ease: "power2.in", onComplete: () => this.done(b) });
  }

  clear() {
    for (const cut of [...this.cuts]) cut();
    for (const b of this.blocks) {
      gsap.killTweensOf(b);
      b.drop();
    }
    gsap.killTweensOf(this.wall, "open,oz,wave,amber"); // the wall itself may still be rising
    Object.assign(this.wall, { open: 0, wave: -1, amber: 0 });
    gsap.killTweensOf(this.rail);
    this.rail.emissiveIntensity = 0;
    this.sheet.material.opacity = 0;
    this.holding = null;
    this.playing = 0;
  }

  // ---------------------------------------------------------------- frame

  private wake(ms: number) {
    this.busyUntil = Math.max(this.busyUntil, performance.now() + ms);
  }

  get visible() {
    return this.el.clientWidth > 0;
  }

  point(x: number, y: number) {
    this.pointer.tx = x;
    this.pointer.ty = y;
  }

  /** Tell the scene what the page covers. The picture fits itself into what is left. */
  frameIn(to: { left: number; right: number; top: number; bottom: number; yaw: number; pitch: number }, duration = 1.1) {
    if (this.calm || !this.last) duration = 0;
    this.wake(duration * 1000 + 300);
    const { yaw, pitch, ...box } = to;
    gsap.to(this.inset, { ...box, duration, ease: "power3.inOut", overwrite: true });
    gsap.to(this.view, { yaw, pitch, duration, ease: "power3.inOut", overwrite: true });
    if (!duration) { Object.assign(this.inset, box); Object.assign(this.view, { yaw, pitch }); this.lens(); }
  }

  private lens() {
    const w = this.el.clientWidth || 1, h = this.el.clientHeight || 1, p = this.inset, { yaw, pitch } = this.view, k = this.calm ? 0 : 1;
    const a = yaw + this.pointer.x * 0.045 * k, e = pitch + this.pointer.y * 0.02 * k, D = 48;
    this.cam.aspect = w / h;
    this.cam.fov = 20;
    this.cam.clearViewOffset();
    this.cam.position.set(-Math.sin(a) * Math.cos(e) * D, Math.sin(e) * D, Math.cos(a) * Math.cos(e) * D);
    this.cam.lookAt(0, 0.8, 0);
    this.cam.updateProjectionMatrix();
    this.cam.updateMatrixWorld();
    let x0 = 9, x1 = -9, y0 = 9, y1 = -9;
    const v = new THREE.Vector3();
    for (const [x, y, z] of EDGE) {
      v.set(x, y, z).project(this.cam);
      x0 = Math.min(x0, v.x); x1 = Math.max(x1, v.x); y0 = Math.min(y0, v.y); y1 = Math.max(y1, v.y);
    }
    const fw = Math.max(120, w - p.left - p.right), fh = Math.max(100, h - p.top - p.bottom);
    const s = Math.max(((x1 - x0) / 2) * (w / fw), ((y1 - y0) / 2) * (h / fh)); // how much wider the lens has to be
    this.cam.fov = (Math.atan(Math.tan((10 * Math.PI) / 180) * s) * 360) / Math.PI;
    const cx = ((x0 + x1) / 2 / s) * (w / 2), cy = ((y0 + y1) / 2 / s) * (h / 2); // where the picture's middle lands, in pixels
    this.cam.setViewOffset(w, h, cx - (p.left - p.right) / 2, -cy - (p.top - p.bottom) / 2, w, h);
    this.cam.updateProjectionMatrix();
  }

  private place() {
    const w = this.el.clientWidth, h = this.el.clientHeight, v = new THREE.Vector3();
    for (const [k, el] of Object.entries(this.labels)) {
      if (!el) continue;
      const [x, y, z] = LABEL[k as Spot];
      v.set(x, y, z).project(this.cam);
      el.style.transform = `translate(${(((v.x + 1) / 2) * w).toFixed(1)}px, ${(((1 - v.y) / 2) * h).toFixed(1)}px)`;
    }
  }

  resize() {
    const w = this.el.clientWidth || 1, h = this.el.clientHeight || 1;
    this.r.setPixelRatio(Math.min(devicePixelRatio, 1.75) * this.scale);
    this.r.setSize(w, h, false);
    this.wake(400);
  }

  /** Without a good graphics chip, draw fewer pixels and lighter shadows. */
  private pace(ms: number) {
    if (this.scale < 0.45 || ms > 2000 || this.frames.push(ms) < 14) return;
    const mid = this.frames.sort((a, b) => a - b)[7];
    this.frames = [];
    if (mid < 48) return;
    this.scale *= 0.72;
    this.sun.shadow.mapSize.setScalar(1024);
    this.sun.shadow.map?.dispose();
    this.sun.shadow.map = null;
    this.resize();
  }

  private drawWall(t: number) {
    const w = this.wall, k = this.calm ? 0 : 1;
    for (let i = 0; i < TY * TZ; i++) {
      const iy = Math.floor(i / TZ), iz = i % TZ, y = 0.32 + iy * TILE, z = (iz - (TZ - 1) / 2) * TILE;
      const far = Math.hypot(y - Y, z - w.oz), rise = Math.min(1, Math.max(0, w.up * 2 - (iy / TY) * 0.55 - (Math.abs(z) / 3) * 0.45));
      const hole = w.open * Math.min(1, Math.max(0, (1.25 - far) / 0.4));
      const idle = Math.sin(t * 0.9 + iz * 0.55 + iy * 0.35) * 0.07 * k;
      // Now and then a line of light runs across, as if the wall were reading.
      const read = Math.exp(-((((t * 1.1 + 9) % 11) - 3 - (z + y * 0.35)) ** 2) / 0.16) * 0.55 * k;
      const ring = w.wave < 0 ? 0 : Math.exp(-(((far - w.wave * 4.6) / 0.5) ** 2)) * (1 - w.wave);
      const hit = w.wave < 0 ? 0 : Math.max(0, 1 - far / 1.5) * (1 - w.wave) ** 0.7;
      const amber = w.amber * Math.min(1, Math.max(0, (1.45 - far) / 0.35)) * (0.72 + Math.sin(t * 3 - far * 3) * 0.28 * k);
      O.position.set(WALL_X + ring * 0.32, y - (1 - rise) * (y + 0.5), z);
      O.rotation.set(0, hole * (Math.PI / 2) * (z < w.oz ? -1 : 1) + idle * (1 - hole) + ring * 0.5, 0);
      O.scale.setScalar(rise);
      O.updateMatrix();
      this.tiles.setMatrixAt(i, O.matrix);
      K.setHex(C.tile).multiplyScalar(0.5 + ((i * 37) % 11) * 0.02 + read);
      if (amber) K.lerp(HOLD, amber);
      if (ring + hit) K.lerp(STOP, Math.min(1, ring * 1.1 + hit));
      this.tiles.setColorAt(i, K);
    }
    this.tiles.instanceMatrix.needsUpdate = true;
    this.tiles.instanceColor!.needsUpdate = true;
  }

  private drawAgent(t: number) {
    const s = 0.4, k = this.calm ? 0 : 1;
    this.brain.forEach((b, i) => {
      const x = Math.floor(i / (AN * AN)), y = Math.floor(i / AN) % AN, z = i % AN, c = (AN - 1) / 2;
      const wave = Math.sin(t * 1.6 + (x + y + z) * 0.7) * 0.5 + 0.5, push = 1 + (0.012 * wave + 0.09 * this.think) * k;
      O.position.set(AGENT_X + (x - c) * s * push, 0.28 + c * s + (y - c) * s * push, (z - c) * s * push);
      O.rotation.set(0, 0, 0);
      O.scale.setScalar(1);
      O.updateMatrix();
      this.agent.setMatrixAt(i, O.matrix);
      K.setHex(C.metal).multiplyScalar(0.6 + wave * 0.45 + this.think * 0.8);
      if (b.lit) K.lerp(tint[b.kind], b.lit * (0.86 + wave * 0.14));
      this.agent.setColorAt(i, K);
    });
    this.agent.instanceMatrix.needsUpdate = true;
    this.agent.instanceColor!.needsUpdate = true;
  }

  private loop(now: number) {
    if (this.dead) return;
    this.frame = requestAnimationFrame(this.loop);
    if (document.hidden || !this.el.clientWidth) return;
    const busy = now < this.busyUntil || this.playing > 0;
    if (!busy && now - this.last < 30) return; // half speed at rest
    this.pace(now - this.last);
    const dt = Math.min(0.05, (now - this.last) / 1000), t = now / 1000, p = this.pointer;
    this.last = now;
    p.x += (p.tx - p.x) * 0.06;
    p.y += (p.ty - p.y) * 0.06;
    this.drawWall(t);
    this.drawAgent(t);
    for (const b of this.blocks) if (b.on) b.draw(dt, t);
    this.tools.forEach((x) => { x.mat.emissiveIntensity = x.heat * 0.5; x.box.position.y = 0.36 + x.lift; });
    this.lens();
    this.place();
    this.r.render(this.scene, this.cam);
  }

  dispose() {
    this.dead = true;
    cancelAnimationFrame(this.frame);
    this.clear();
    this.scene.traverse((o) => {
      const m = o as THREE.Mesh;
      m.geometry?.dispose();
      for (const x of m.material ? [m.material].flat() : []) x.dispose();
    });
    this.r.dispose();
  }
}

const HOLD = color(C.hold), STOP = color(C.outside);
/** The corners the picture has to keep in view, and where each name sits. */
const EDGE: [number, number, number][] = [[-6.9, 0, 1.3], [-6.9, 2.6, -1.2], [-4.6, 0, 1.4], [0, 4.2, -2.9], [0, 0, 2.9], [7, 0, 5.2], [7, 0.8, -5.1]];
const LABEL: Record<Spot, [number, number, number]> = {
  agent: [AGENT_X, 0, 1.75], gateway: [WALL_X, 0, 3.35], mail: [TOOL_X + 0.95, 1.15, 4], files: [TOOL_X + 0.95, 1.15, 1.8], records: [TOOL_X + 0.95, 1.15, -0.4],
  money: [TOOL_X + 0.95, 1.15, -2.6], web: [TOOL_X + 0.95, 1.15, -4.8], tools: [TOOL_X - 1, 0, 6], outside: [TOOL_X + 1.9, 2.9, 4.4],
};

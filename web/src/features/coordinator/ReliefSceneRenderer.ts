export type SceneFocus = 'hub' | 'route' | 'site';
export type DeliveryPhase = 'idle' | 'loading' | 'travel' | 'delivered';

import {
  AmbientLight, BoxGeometry, Color, CylinderGeometry, DirectionalLight, Group, Mesh,
  MeshStandardMaterial, OrthographicCamera, PCFShadowMap, Raycaster, Scene, Vector2, WebGLRenderer,
} from 'three';

const colors = {
  stone: 0xe8e1cd,
  foundation: 0x719393,
  asphalt: 0x426167,
  paint: 0xf8dfac,
  mint: 0xb3d4c7,
  deepTeal: 0x295c65,
  steel: 0x203f48,
  teal: 0x38847d,
  cream: 0xfff2d3,
  amber: 0xe8ac58,
  terracotta: 0xba7551,
  carton: 0xcc9c72,
  glass: 0x9cc5cb,
  tire: 0x263338,
};

export function createReliefScene(canvas: HTMLCanvasElement, host: HTMLElement, context: WebGL2RenderingContext, callbacks: {
  onPhase: (phase: DeliveryPhase) => void;
  onSelect: (focus: SceneFocus) => void;
}) {
  const world = new Scene();
  const renderer = new WebGLRenderer({ canvas, context, alpha: true, antialias: true });
  renderer.setClearColor(0x173d47, 0);
  renderer.setPixelRatio(Math.min(devicePixelRatio, 1.5));
  renderer.shadowMap.enabled = true;
  renderer.shadowMap.type = PCFShadowMap;

  const camera = new OrthographicCamera(-8, 8, 5, -5, 0.1, 60);
  camera.position.set(14, 15, 19);
  camera.lookAt(0, 0.15, 0);

  const materials = new Map<number, MeshStandardMaterial>();
  const material = (color: number) => {
    let result = materials.get(color);
    if (!result) {
      result = new MeshStandardMaterial({ color, roughness: 0.83 });
      materials.set(color, result);
    }
    return result;
  };
  const cube = new BoxGeometry();
  const wheel = new CylinderGeometry(1, 1, 1, 12);
  const geometries = [cube, wheel];

  function box(parent: Group | Scene, width: number, height: number, depth: number,
    x: number, y: number, z: number, color: number, shadow = true) {
    const mesh = new Mesh(cube, material(color));
    mesh.scale.set(width, height, depth);
    mesh.position.set(x, y, z);
    mesh.castShadow = shadow;
    mesh.receiveShadow = true;
    parent.add(mesh);
    return mesh;
  }

  function building(x: number, z: number, width: number, depth: number, wall: number, roof: number, hub = false) {
    const structure = new Group();
    world.add(structure);
    structure.position.set(x, 0, z);
    const height = hub ? 1.57 : 0.92;
    box(structure, width + 0.38, 0.17, depth + 0.62, 0, 0.085, 0.14, colors.cream);
    box(structure, width, height, depth, 0, height / 2 + 0.17, 0, wall);
    const slope = 0.24;
    const panelWidth = (width / 2 + 0.2) / Math.cos(slope);
    for (const side of [-1, 1]) {
      const panel = box(structure, panelWidth, 0.14, depth + 0.45,
        side * (width / 4 + 0.08), height + 0.19 + Math.sin(slope) * panelWidth / 2, 0, roof);
      panel.rotation.z = -side * slope;
      for (let row = -1; row <= 1; row++) {
        const seam = box(structure, panelWidth, 0.03, 0.032, panel.position.x,
          panel.position.y + 0.08, row * depth * 0.37, colors.cream, false);
        seam.rotation.z = panel.rotation.z;
      }
    }
    const front = depth / 2;
    box(structure, width * 0.52, height * 0.71, 0.07, 0, height * 0.355 + 0.17, front, colors.steel);
    box(structure, width * 0.61, 0.08, 0.34, 0, height * 0.78 + 0.17, front + 0.13, colors.amber);
    if (hub) {
      for (const side of [-1, 1]) {
        box(structure, 0.41, 0.42, 0.06, side * width * 0.37, 1.13, front + 0.035, colors.glass);
        box(structure, 0.04, 0.42, 0.07, side * width * 0.37, 1.13, front + 0.05, colors.deepTeal, false);
      }
      for (let slat = 0; slat < 4; slat++) {
        box(structure, width * 0.48, 0.035, 0.04, 0, 0.38 + slat * 0.19, front + 0.046, colors.foundation, false);
      }
    }
    return structure;
  }

  box(world, 12.9, 0.49, 9.6, 0, -0.33, 0, colors.foundation);
  box(world, 12.65, 0.14, 9.38, 0, -0.07, 0, colors.stone);
  box(world, 11.77, 0.022, 1.68, 0.05, 0.011, 1.02, colors.asphalt, false);
  box(world, 1.67, 0.024, 3.16, 4.38, 0.012, -1.24, colors.asphalt, false);
  box(world, 1.68, 0.024, 1.91, -3.95, 0.012, -0.58, colors.asphalt, false);
  box(world, 1.67, 0.024, 1.06, 4.38, 0.012, 2.06, colors.asphalt, false);
  for (const x of [3.96, 4.15, 4.34, 4.53, 4.72]) {
    box(world, 0.092, 0.012, 0.34, x, 0.027, 2.3, colors.paint, false);
  }
  for (let x = -5.3; x < 5.6; x += 0.73) {
    if (Math.abs(x - 4.38) < 0.83 || Math.abs(x + 3.95) < 0.83) continue;
    box(world, 0.39, 0.013, 0.068, x, 0.027, 1.02, colors.paint, false);
  }
  for (let z = -2.55; z < 0.45; z += 0.7) {
    box(world, 0.068, 0.013, 0.34, 4.38, 0.027, z, colors.paint, false);
  }

  const hub = building(-3.95, -2.65, 3.55, 2.32, colors.cream, colors.teal, true);
  const destination = building(4.38, -3.43, 2.05, 1.52, colors.mint, colors.deepTeal);
  building(4.36, 3.45, 2.02, 1.37, colors.cream, colors.terracotta).rotation.y = Math.PI;
  for (const x of [3.32, 5.39]) {
    for (const z of [-2.31, 2.36]) {
      box(world, 0.11, 0.55, 0.11, x, 0.275, z, colors.terracotta);
    }
  }

  function pallet(x: number, z: number) {
    box(world, 1.1, 0.12, 0.87, x, 0.06, z, colors.terracotta);
    for (const offset of [-0.34, 0, 0.34]) {
      box(world, 0.28, 0.075, 0.93, x + offset, 0.14, z, colors.carton);
    }
  }

  pallet(-3.95, 2.93);
  pallet(-2.69, 2.93);
  for (const [x, levels] of ([[-3.95, 4], [-2.69, 3]] as const)) {
    for (let i = 0; i < levels; i++) {
      const y = 0.25 + i * 0.155;
      const fabric = i % 2 === 0 ? colors.teal : colors.mint;
      box(world, 0.96 - i * 0.035, 0.14, 0.76, x, y, 2.93, fabric).rotation.y = (i % 2 ? -1 : 1) * 0.06;
      box(world, 0.7, 0.025, 0.035, x, y + 0.02, 3.318, colors.cream, false);
    }
  }

  function carton(parent: Group | Scene, x: number, y: number, z: number) {
    box(parent, 0.62, 0.44, 0.59, x, y, z, colors.carton);
    box(parent, 0.09, 0.451, 0.602, x, y, z, colors.cream, false);
  }
  pallet(-1.33, 3.08);
  carton(world, -1.62, 0.4, 3.2);
  carton(world, -1.02, 0.4, 3.03);
  carton(world, -1.29, 0.84, 3.09);
  carton(world, 3.32, 0.25, -2.57);

  const vehicle = new Group();
  world.add(vehicle);
  box(vehicle, 1.91, 0.19, 0.85, 0, 0.36, 0, colors.steel);
  box(vehicle, 0.68, 0.65, 0.79, 0.61, 0.67, 0, colors.teal);
  box(vehicle, 0.07, 0.24, 0.65, 0.96, 0.78, 0, colors.glass);
  box(vehicle, 0.36, 0.24, 0.025, 0.63, 0.78, 0.406, colors.glass);
  box(vehicle, 1.19, 0.105, 0.84, -0.38, 0.47, 0, colors.cream);
  for (const side of [-1, 1]) {
    box(vehicle, 1.15, 0.27, 0.08, -0.38, 0.63, side * 0.39, colors.cream);
    box(vehicle, 1.15, 0.055, 0.09, -0.38, 0.59, side * 0.39, colors.amber, false);
  }
  for (const x of [-0.67, 0.65]) {
    for (const z of [-0.415, 0.415]) {
      for (const [radius, depth, color] of ([[0.22, 0.16, colors.tire], [0.1, 0.18, colors.foundation]] as const)) {
        const ring = new Mesh(wheel, material(color));
        ring.scale.set(radius, depth, radius);
        ring.rotation.x = Math.PI / 2;
        ring.position.set(x, 0.22, z);
        ring.castShadow = true;
        vehicle.add(ring);
      }
    }
  }

  const light = new DirectionalLight(new Color(0xffecd1), 2.4);
  light.position.set(-6, 11, 6);
  light.castShadow = true;
  light.shadow.mapSize.set(1024, 1024);
  Object.assign(light.shadow.camera, { left: -10, right: 10, top: 10, bottom: -10, far: 28 });
  light.shadow.normalBias = 0.025;
  world.add(light, new AmbientLight(0xcbe7e7, 1.25));

  const shipment = new Group();
  carton(shipment, 0, 0, 0);
  world.add(shipment);
  const highlights = {
    hub: box(world, 3.97, 0.028, 2.98, -3.95, 0.022, -2.53, colors.amber, false),
    route: box(world, 2.3, 0.016, 0.065, 0.65, 0.035, 0.28, colors.amber, false),
    site: box(world, 2.49, 0.028, 2.25, 4.38, 0.022, -3.43, colors.amber, false),
  };
  const motion = matchMedia('(prefers-reduced-motion: reduce)');
  const raycaster = new Raycaster();
  let focus: SceneFocus = 'hub';
  let visible = false;
  let playing = false;
  let frame = 0;
  let lastDraw = 0;
  let elapsed = 0;
  let previous = 0;
  let phase: DeliveryPhase = 'idle';
  let cursorX = 0;
  const duration = 8600;
  const lerp = (a: number, b: number, progress: number) => a + (b - a) * progress;
  const smooth = (progress: number) => progress * progress * (3 - 2 * progress);

  function draw() {
    let x = -3.48, z = 0.94, yaw = 0;
    const seconds = elapsed / 1000;
    const next: DeliveryPhase = seconds === 0 ? 'idle' : seconds < 2.2 ? 'loading' : elapsed < duration ? 'travel' : 'delivered';
    if (seconds >= 2.2 && seconds < 5.2) x = lerp(-3.48, 3.94, smooth((seconds - 2.2) / 3));
    else if (seconds >= 5.2) {
      const turn = Math.min(1, (seconds - 5.2) / 0.8) * Math.PI / 2;
      x = 3.94 + 0.44 * Math.sin(turn);
      z = 0.5 + 0.44 * Math.cos(turn);
      yaw = turn;
      if (seconds >= 6) z = lerp(0.5, -2.05, smooth(Math.min(1, (seconds - 6) / 1.35)));
    }
    vehicle.position.set(x, 0.02, z);
    vehicle.rotation.y = yaw;
    shipment.rotation.y = yaw;
    if (seconds < 2.2) {
      const progress = smooth(seconds / 2.2);
      shipment.position.set(lerp(-4.42, x - 0.53, progress),
        lerp(0.28, 0.74, progress) + 0.14 * Math.sin(progress * Math.PI),
        lerp(-0.79, z, progress));
      shipment.visible = true;
    } else if (seconds < 7.35) {
      shipment.position.set(x - 0.53 * Math.cos(yaw), 0.74, z + 0.53 * Math.sin(yaw));
    } else {
      const progress = smooth((seconds - 7.35) / 1.25);
      shipment.position.set(lerp(x, 3.46, progress),
        lerp(0.74, 0.27, progress) + 0.12 * Math.sin(progress * Math.PI),
        lerp(z + 0.53, -2.65, progress));
      shipment.visible = true;
    }
    for (const [key, marker] of Object.entries(highlights)) marker.visible = key === focus;
    const bias = focus === 'hub' ? -0.45 : focus === 'site' ? 0.65 : 0;
    camera.position.set(14 + bias + cursorX * 0.8, 15, 19);
    camera.lookAt(bias * 0.35, 0.15, 0);
    if (next !== phase) {
      phase = next;
      callbacks.onPhase(phase);
    }
    renderer.render(world, camera);
  }

  function animate(now: number) {
    if (now - lastDraw >= 1000 / 24) {
      elapsed = Math.min(duration, elapsed + (previous ? Math.min(now - previous, 85) : 16));
      previous = now;
      lastDraw = now;
      draw();
    }
    if (elapsed < duration) frame = requestAnimationFrame(animate);
    else playing = false;
  }

  function syncAnimation() {
    cancelAnimationFrame(frame);
    previous = 0;
    if (visible && playing && !document.hidden && !motion.matches) frame = requestAnimationFrame(animate);
    else if (visible) draw();
  }

  function look(event: PointerEvent) {
    if (motion.matches || event.pointerType !== 'mouse') return;
    const bounds = canvas.getBoundingClientRect();
    cursorX = Math.max(-1, Math.min(1, (event.clientX - bounds.left) / bounds.width * 2 - 1));
    if (!playing && visible && !document.hidden) draw();
  }

  function pick(event: MouseEvent) {
    const bounds = canvas.getBoundingClientRect();
    raycaster.setFromCamera(new Vector2((event.clientX - bounds.left) / bounds.width * 2 - 1,
      1 - (event.clientY - bounds.top) / bounds.height * 2), camera);
    const hit = raycaster.intersectObjects([hub, destination, vehicle], true)[0]?.object;
    if (hit) callbacks.onSelect(hit.parent === hub ? 'hub' : hit.parent === destination ? 'site' : 'route');
  }

  function resize() {
    const { clientWidth: width, clientHeight: height } = host;
    if (!width || !height) return;
    const aspect = width / height;
    const halfWidth = Math.max(8.45, 5.7 * aspect);
    camera.left = -halfWidth;
    camera.right = halfWidth;
    camera.top = halfWidth / aspect;
    camera.bottom = -halfWidth / aspect;
    camera.updateProjectionMatrix();
    renderer.setSize(width, height, false);
    draw();
  }

  const observer = new ResizeObserver(resize);
  observer.observe(host);
  motion.addEventListener('change', syncAnimation);
  document.addEventListener('visibilitychange', syncAnimation);
  canvas.addEventListener('pointermove', look);
  canvas.addEventListener('click', pick);
  resize();
  return {
    setFocus(next: SceneFocus) {
      focus = next;
      if (visible) draw();
    },
    play() {
      if (elapsed >= duration) elapsed = 0;
      if (motion.matches) {
        elapsed = duration;
        draw();
        return;
      }
      playing = true;
      syncAnimation();
    },
    pause() {
      playing = false;
      syncAnimation();
    },
    setVisible(next: boolean) {
      visible = next;
      syncAnimation();
    },
    dispose() {
      cancelAnimationFrame(frame);
      observer.disconnect();
      canvas.removeEventListener('pointermove', look);
      canvas.removeEventListener('click', pick);
      motion.removeEventListener('change', syncAnimation);
      document.removeEventListener('visibilitychange', syncAnimation);
      for (const geometry of geometries) geometry.dispose();
      for (const surface of materials.values()) surface.dispose();
      light.shadow.dispose();
      renderer.dispose();
    },
  };
}
